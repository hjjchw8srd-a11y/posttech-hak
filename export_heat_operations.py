"""Export peer rankings, heat reviews and contract quality claims from the same data."""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from evaluate_heat_alerts import tariff_records
from export_heat_cards import build_cards
from heat_features import table
from heat_investment import investment_screen
from heat_leaderboard import month_bounds, rank, score_territories, validate_intervals
from heat_norm import periods, score_bundle
from heat_peers import PeerRules, apply_rules, operating_months, route_reviews, score_month
from heat_quality import assess_quality
from tune_heat import TARGET


PUBLIC = "data/synthetic/energy_v1/public/"
EVALUATION = "data/synthetic/energy_v1/evaluation/"
QUALITY_COLUMNS = ["contract_id", "branch_id", "episode_id", "counterparty", "period_start", "period_end",
                   "confirmed_hours", "status", "claim_rub", "received_rub", "observation_count", "is_synthetic"]
RULES = Path(__file__).resolve().parent / "heat_results" / "operations" / "peer_rules.json"
PEER_GUIDANCE = {
    "inspect_building": "Проверить утепление, окна, режим отопления и сопоставимость учёта.",
    "check_operations": "Сверить режим работы, показания и настройки отопления.",
    "city_and_branch": "Проверить местное отклонение вместе с общей проверкой теплоснабжения.",
    "city": "Проверить режим теплоснабжения города по внешнему ориентиру.",
    "check_low_use": "Уточнить часы работы и комфорт в помещении.",
    "verify_readings": "Сверить замыкающее показание и пропуск на границе месяца.",
}


def optional_table(archive, name, columns):
    return table(archive, name) if PUBLIC + name + ".csv" in archive.namelist() else pd.DataFrame(columns=columns)


def peer_inputs(archive, months, interval_features):
    branches = table(archive, "branches")
    towns = table(archive, "locations")
    meters = table(archive, "meters")
    registry = branches.rename(columns={"heated_area_m2": "heated_area_used"}).merge(
        towns[["location_id", "settlement_name", "region_code", "region_name", "climate_profile"]],
        on="location_id", validate="many_to_one")
    registry = registry.merge(meters[["branch_id", "accounting_boundary", "meter_scope"]],
                              on="branch_id", how="left", validate="one_to_one")
    logs = optional_table(archive, "heat_operation_hours", ["branch_id", "month", "operating_hours"])
    if not logs.branch_id.isin(registry.branch_id).all():
        raise ValueError("Operating hours reference an unknown branch")
    operations = operating_months(registry, months, logs)
    validate_intervals(interval_features)
    intervals = interval_features.rename(columns={TARGET: "actual_gcal"})
    return registry, towns, pd.concat([score_month(registry, intervals, operations, month) for month in months],
                                      ignore_index=True)


def quality_data(archive, cutoff, workflow=()):
    terms_file = PUBLIC + "heat_quality_terms.json"
    if terms_file not in archive.namelist():
        return pd.DataFrame(columns=QUALITY_COLUMNS), []
    agreements = json.loads(archive.read(terms_file))
    contracts = table(archive, "contracts").set_index("contract_id")
    if not contracts.index.is_unique:
        raise ValueError("Expected unique heat contract identifiers")
    for agreement in agreements:
        contract = contracts.loc[agreement["contract_id"]]
        start = pd.Timestamp(agreement["valid_from"]).date().isoformat()
        end = pd.Timestamp(agreement["valid_to"]).date().isoformat()
        if contract.branch_id != agreement["branch_id"] or not contract.contract_start_date <= start < end <= contract.contract_end_date:
            raise ValueError("Heat quality terms must be within the branch's agreement")
    observations = table(archive, "heat_quality_observations").to_dict("records")
    complaints = table(archive, "heat_quality_complaints").to_dict("records")
    rows, drafts = assess_quality(agreements, observations, complaints, cutoff, workflow)
    return pd.DataFrame(rows, columns=QUALITY_COLUMNS), drafts


def service_notices(archive, cutoff):
    fields = ["location_id", "month", "published_at", "notice"]
    notices = optional_table(archive, "heat_service_notices", fields)
    published = pd.to_datetime(notices.published_at, utc=True, errors="raise")
    closed_at = pd.to_datetime(notices.month + "-01", utc=True, errors="raise") + pd.offsets.MonthBegin()
    known = published.lt(pd.Timestamp(cutoff)) & published.lt(closed_at)
    return notices[known]


def add_analytics(archive, scored, previous, registry, peers):
    locations = registry[["branch_id", "location_id", "settlement_name", "region_code", "region_name"]]
    cards = build_cards(scored, previous, tariff_records(archive), locations)
    references = peers[["branch_id", "month", "expected_gcal", "threshold_gcal", "lower_gcal", "upper_gcal",
        "reason", "peer_count", "peer_ids", "peer_alert", "review_scope", "recent_alerts",
        "operating_hours", "hours_source", "city_review"]].rename(columns={
            "month": "report_month", "expected_gcal": "peer_expected_gcal", "threshold_gcal": "peer_threshold_gcal",
            "lower_gcal": "peer_lower_gcal", "upper_gcal": "peer_upper_gcal", "reason": "peer_reason"})
    cards = cards.merge(references, on=["branch_id", "report_month"], how="left", validate="many_to_one")
    cards.loc[cards.report_month.isna(), "review_scope"] = "verify_readings"
    cards["peer_recommendation_ru"] = cards.review_scope.map(PEER_GUIDANCE)
    excess = (cards.actual_gcal - cards.peer_expected_gcal).clip(lower=0)
    usable = cards.peer_reason.isna() & cards.peer_expected_gcal.notna()
    cards["peer_excess_gcal"] = excess.where(usable)
    cards["peer_excess_rub"] = (excess * cards.variable_rate_rub_per_gcal).where(usable).round(2)
    cards.loc[cards.excess_price_status.eq("fixed_rent"), "peer_excess_rub"] = 0.
    cards["history_alert"] = cards.above_threshold
    return cards


def export(archive_path, output, month, rules, workflow=()):
    year = int(month[:4])
    if year != 2025:
        raise ValueError("The saved heat model scores closed 2025 months")
    _, end = month_bounds(month)
    months = [f"{year}-{n:02}" for n in range(1, int(month[5:]) + 1)]
    with ZipFile(archive_path) as archive:
        _, previous, demo = periods(archive)
        demo = demo[demo.end_date.le(end)]
        cutoff = end + "T00:00:00Z"
        quality, drafts = quality_data(archive, cutoff, workflow)
        registry, towns, raw = peer_inputs(archive, months, demo)
        peers, cities = route_reviews(apply_rules(raw, rules), quality, service_notices(archive, cutoff))
        cards = add_analytics(archive, score_bundle(demo), previous, registry, peers)
    snapshot = rank(peers.loc[peers.month.eq(month)].copy(), "branch_id")
    regions = towns[["region_code", "region_name"]].drop_duplicates()
    monthly = cards.report_month.eq(month) | (cards.report_month.isna() & cards.closing_reading_month.eq(month))
    scopes = ["inspect_building", "check_operations", "city_and_branch", "verify_readings", "check_low_use"]
    queue = cards.loc[monthly & cards.review_scope.isin(scopes)].copy()
    order = {label: index for index, label in enumerate(scopes)}
    queue = queue.assign(priority=queue.review_scope.map(order)).sort_values(
        ["priority", "peer_excess_rub", "peer_excess_gcal", "interval_id"], ascending=[True, False, False, True])
    investment = investment_screen(cards, registry, year, peer_basis=True)
    quality["report_month"] = quality.period_start.str[:7]
    quality["variable_savings_rub"] = np.nan
    terms = cards.loc[cards.report_month.notna(), ["branch_id", "report_month", "excess_price_status"]]
    quality = quality.merge(terms, on=["branch_id", "report_month"], how="left", validate="many_to_one")
    quality.loc[quality.excess_price_status.eq("fixed_rent"), "variable_savings_rub"] = 0.
    tables = dict(cards=cards, review_queue=queue, branches=snapshot,
        locations=score_territories(snapshot, towns, "location_id", month),
        regions=score_territories(snapshot, regions, "region_code", month), investment=investment,
        location_reviews=cities[cities.month.eq(month)], heat_quality=quality)
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        rows.to_csv(output / (name + ".csv"), index=False, lineterminator="\n")
    (output / "claim_drafts.json").write_text(json.dumps(drafts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = dict(is_synthetic=True, report_month=month, peer_rules=asdict(rules),
                    archive_sha256=hashlib.sha256(archive_path.read_bytes()).hexdigest(),
                    rows={k: len(v) for k, v in tables.items()})
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--month", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--rules", type=Path, default=RULES)
    parser.add_argument("--workflow", type=Path, help="CSV of episode_id, status, received_rub and updated_at")
    args = parser.parse_args()
    rules = PeerRules(**json.loads(args.rules.read_text(encoding="utf-8")))
    workflow = pd.read_csv(args.workflow).to_dict("records") if args.workflow else ()
    print(json.dumps(export(args.archive, args.output, args.month, rules, workflow), indent=2))
