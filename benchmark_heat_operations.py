"""Select peer rules on development 2024, then test the locked rules on a fresh 2025 network."""

import argparse
from dataclasses import asdict
import hashlib
from itertools import product
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from evaluate_heat_alerts import read_scenarios, tariff_records
from export_heat_cards import build_cards
from export_heat_operations import EVALUATION, peer_inputs, quality_data, service_notices
from heat_investment import add_local_context
from heat_leaderboard import score_branches
from heat_norm import periods, score_bundle
from heat_peers import PeerRules, apply_rules, route_reviews


VISITS_PER_MONTH = 15
LOCAL = ["inspect_building", "check_operations", "city_and_branch"]
MONTHS = [f"{m:02}" for m in range(1, 13)]


def labels(archive, year):
    fixture = json.loads(archive.read(EVALUATION + "heat_operations_truth.json"))
    events = pd.DataFrame(fixture["heating_events"])
    positives = events[events.event.eq("chronic_overheat") & events.month.str.startswith(str(year))]
    # Existing designed transient is also a valid visit in 2025.
    local = set(zip(positives.branch_id, positives.month))
    if year == 2025:
        truth = read_scenarios(archive)
        local.add((truth["scenario_2_thaw_overheating"]["branch_id"], "2025-03"))
    return fixture, local


def shortlist(rows, budget):
    options = rows[rows.review_scope.isin(LOCAL)].copy()
    options["priority"] = options.review_scope.map(dict(zip(LOCAL, range(len(LOCAL)))))
    return options.sort_values(["priority", "excess_heat_gcal", "branch_id"],
        ascending=[True, False, True]).groupby("month", sort=False).head(budget)


def visit_metrics(visits, targets, chronic):
    chosen = set(zip(visits.branch_id, visits.month))
    hit = chosen & targets
    found = {b for b, _ in hit} & set(chronic)
    return dict(visits=len(chosen), valid_visits=len(hit), other_visits=len(chosen) - len(hit),
                event_recall=len(hit) / len(targets), visit_precision=len(hit) / len(chosen) if chosen else 0.,
                chronic_found=len(found), chronic_total=len(chronic), chronic_recall=len(found) / len(chronic))


def coverage(rows):
    return {name: dict(intervals=int(mask.sum()), comparable=int((mask & rows.reason.isna()).sum()))
            for name, mask in [("all", rows.actual_gcal.notna()),
                ("cold", rows.actual_gcal.notna() & rows.cold_share.ge(.5)),
                ("transition", rows.actual_gcal.notna() & rows.cold_share.lt(.5))]}


def historical_comparison(raw, registry, previous, earlier):
    snapshots = {}
    base = pd.concat([earlier, previous]).merge(registry[["branch_id", "climate_profile"]], on="branch_id")
    for month in ("2024-02", "2024-10"):
        historic = score_branches(registry[["branch_id", "climate_profile"]], base, month, observed_only=True)
        current = raw[raw.month.eq(month) & raw.reason.isna()]
        combined = current.merge(historic[historic.reason.isna()][["branch_id", "expected_gcal"]],
                                 on="branch_id", suffixes=("_current", "_historical"), validate="one_to_one")
        snapshots[month] = dict(common=len(combined), comparable_current=len(current),
            comparable_historical=int(historic.reason.isna().sum()),
            median_error_current_gcal=float((combined.actual_gcal-combined.expected_gcal_current).abs().median()),
            median_error_historical_gcal=float((combined.actual_gcal-combined.expected_gcal_historical).abs().median()))
    return snapshots


def select(path, output):
    with ZipFile(path) as archive:
        earlier, previous, _ = periods(archive)
        fixture, target = labels(archive, 2024)
        registry, _, raw = peer_inputs(archive, [f"2024-{m}" for m in MONTHS], previous)
    experiments = []
    quality = pd.DataFrame()
    for count, spread, excess in product((5, 7), (.55, .80), (.25, .40)):
        rules = PeerRules(count, spread, excess)
        rows, _ = route_reviews(apply_rules(raw, rules), quality)
        metrics = visit_metrics(shortlist(rows, VISITS_PER_MONTH), target, fixture["chronic"])
        experiments.append((rules, metrics, coverage(rows)))
    rules, selected, _ = max(experiments, key=lambda x: (x[1]["chronic_found"], x[1]["valid_visits"],
                                x[1]["visit_precision"], x[2]["all"]["comparable"]))
    output.mkdir(parents=True, exist_ok=True)
    (output / "peer_rules.json").write_text(json.dumps(asdict(rules), indent=2) + "\n", encoding="utf-8")
    report = dict(is_synthetic=True, seed=fixture["seed"], selection_year=2024,
        archive_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), monthly_visit_limit=VISITS_PER_MONTH,
        selected=selected, rules=asdict(rules),
        comparison=historical_comparison(apply_rules(raw, rules), registry, previous, earlier),
        experiments=[dict(rules=asdict(r), metrics=m, coverage=c) for r, m, c in experiments])
    (output / "selection.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report


def evaluate(path, output):
    selection = json.loads((output / "selection.json").read_text(encoding="utf-8"))
    rules = PeerRules(**selection["rules"])
    with ZipFile(path) as archive:
        fixture, target = labels(archive, 2025)
        if fixture["seed"] == selection["seed"]:
            raise ValueError("Use an evaluation seed distinct from the development seed")
        _, previous, demo = periods(archive)
        registry, _, raw = peer_inputs(archive, [f"2025-{m}" for m in MONTHS], demo)
        quality, _ = quality_data(archive, "2026-01-01T00:00:00Z")
        rows, cities = route_reviews(apply_rules(raw, rules), quality,
                                     service_notices(archive, "2026-01-01T00:00:00Z"))
        old = add_local_context(build_cards(score_bundle(demo), previous, tariff_records(archive),
            registry[["branch_id", "location_id", "settlement_name", "region_code", "region_name"]]))
    old = old[old.assessment.eq("check_heating") & old.review_scope.isin(["branch", "too_few_neighbours"])]
    old = old.rename(columns={"report_month": "month"})
    trial = shortlist(rows, len(rows))
    pools = pd.concat([old.groupby("month").size().rename("previous"),
                       trial.groupby("month").size().rename("new")], axis=1).fillna(0)
    budget = pools.min(axis=1).clip(upper=VISITS_PER_MONTH)
    def within_budget(options):
        return options[options.groupby("month").cumcount() < options.month.map(budget)]
    old = old.sort_values(["excess_rub", "excess_gcal", "branch_id"], ascending=[False, False, True])
    expected = fixture["claim_rub"]
    claims = quality[quality.claim_rub.gt(0)].groupby("branch_id").claim_rub.sum().to_dict()
    quality_status = quality.groupby("branch_id").status.first().to_dict()
    cold = rows.loc[rows.branch_id.eq(fixture["cold_snap"]) & rows.month.eq("2025-02")]
    closure = rows.loc[rows.branch_id.eq(fixture["temporary_closure"]) & rows.month.eq("2025-02"), "reason"]
    scripted_city = cities[cities.location_id.eq(fixture["shared_city"]) & cities.month.eq(fixture["shared_month"])]
    control_alerts = trial.loc[trial.branch_id.isin(fixture["controls"]), "branch_id"].nunique()
    report = dict(is_synthetic=True, seed=fixture["seed"], rules=asdict(rules), coverage=coverage(rows),
        previous=visit_metrics(within_budget(old), target, fixture["chronic"]),
        peers=visit_metrics(within_budget(trial), target, fixture["chronic"]),
        city_case_found=not scripted_city.empty, city_case_basis=scripted_city.review_basis.tolist(),
        city_external_signal=bool(scripted_city.external_signal.any()),
        city_checks=len(cities), controls=len(fixture["controls"]), controls_flagged=control_alerts,
        cold_snap=dict(comparable=bool(cold.reason.isna().any()), peer_alert=bool(cold.peer_alert.any())),
        closure_unranked=bool(closure.eq("modified_operations").any()),
        quality={kind: quality_status.get(branch) for branch, kind in fixture["quality"].items()},
        quality_claims=dict(expected=len(expected), produced=len(claims),
            unsupported=len(set(claims) - set(expected)), missed=len(set(expected) - set(claims)),
            mean_absolute_error_rub=float(np.mean([abs(claims.get(branch, 0) - value)
                                                    for branch, value in expected.items()]))))
    (output / "holdout.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["select", "evaluate"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = (select if args.step == "select" else evaluate)(args.archive, args.output)
    print(json.dumps(report, indent=2, allow_nan=False))
