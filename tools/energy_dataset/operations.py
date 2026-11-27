"""Optional synthetic profile for testing heat operations and contract checks."""

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
import json
import random

from tools.energy_dataset.physics import quantize_decimal


def add_operations(seed, passports, plan, actual, weather, contracts, output, write_csv):
    rng = random.Random(f"heat-operations-v1/{seed}")
    eligible = [p for p in passports if p.branch_id in actual and p.meter_scope == "heating_only"
                and p.accounting_boundary == "branch_individual" and p.branch_id not in plan.protected_branch_ids]
    locations = Counter(p.location_id for p in eligible)
    protected_locations = {p.location_id for p in passports if p.branch_id in plan.protected_branch_ids}
    city = rng.choice(sorted(loc for loc, n in locations.items() if n >= 12 and loc not in protected_locations))
    outside = [p for p in eligible if p.location_id != city]
    february = date(2025, 2, 1)
    fixed = [p for p in outside if p.payment_scheme == "fixed_rent_all_inclusive"
             and weather[p.location_id, february + timedelta(days=11)].t_mean_c <= 0]
    supplier_cases = dict(zip(("shortfall", "complaint", "building", "compliant"), rng.sample(fixed, 4)))
    reserved = {p.branch_id for p in supplier_cases.values()}
    candidate = [p for p in outside if p.branch_id not in reserved
                 and p.payment_scheme in ("gcal_metered", "two_part_gcal")]
    rng.shuffle(candidate)
    distinct = {}
    for p in candidate:
        distinct.setdefault(p.location_id, p)
    chronic = list(distinct.values())[:36]
    reserved.update(p.branch_id for p in chronic)
    closed = next(p for p in candidate if p.branch_id not in reserved)
    reserved.add(closed.branch_id)
    controls = rng.sample([p for p in outside if p.branch_id not in reserved], 64)

    history = []
    def change(branch, month, multiplier, event):
        baseline = actual[branch.branch_id][month]
        if baseline <= 0:
            return
        value = quantize_decimal(baseline * multiplier, 3)
        if value == baseline:
            return
        actual[branch.branch_id][month] = value
        history.append(dict(branch_id=branch.branch_id, month=month.isoformat()[:7], event=event,
                            baseline_gcal=str(baseline), event_gcal=str(value)))

    for p in chronic:
        factor = Decimal(rng.choice(["1.35", "1.5", "1.65", "1.8"]))
        for month in actual[p.branch_id]:
            change(p, month, factor, "chronic_overheat")
    for p in eligible:
        if p.location_id == city:
            change(p, february, Decimal("1.85"), "shared_heat_regime")
    for kind in ("shortfall", "complaint"):
        change(supplier_cases[kind], february, Decimal(".60"), "low_heat_delivery")
    change(closed, february, Decimal(".25"), "temporary_closure")
    public = output / "public"
    write_csv(public / "heat_operation_hours.csv", ["branch_id", "month", "operating_hours", "is_synthetic"],
              [[closed.branch_id, "2025-02", 0, True]])
    write_csv(public / "heat_service_notices.csv",
              ["location_id", "month", "published_at", "notice", "is_synthetic"],
              [[city, "2025-02", "2025-02-24T09:00:00Z",
                "Диспетчерская сообщила об изменении графика подачи тепла в феврале.", True]])

    contract_by_branch = {contract.branch_id: contract for contract in contracts}
    agreements, observations, complaints = [], [], []
    for kind, p in supplier_cases.items():
        contract = contract_by_branch[p.branch_id]
        agreement = dict(contract_id=contract.contract_id, branch_id=p.branch_id,
            customer="Синтетическое ОПС", counterparty="АО «ДемоТепло», учебный контрагент",
            valid_from="2025-02-01T00:00:00Z", valid_to="2025-03-01T00:00:00Z",
            point="building_supply", parameter="supply_temperature", unit="C",
            curve=[[-45, 92], [-20, 80], [-8, 70], [0, 61], [8, 48]],
            tolerance_c=2, minimum_hours=2, rate_rub_per_hour=300, episode_cap_rub=6000,
            accepted_source="verified_interval_logger", direct_claim_allowed=True, is_synthetic=True)
        agreements.append(agreement)
        if kind != "compliant":
            complaints.append([p.branch_id, contract.contract_id, "2025-02-12T09:00:00Z", "cold_inside", True])
        outdoor = float(weather[p.location_id, date(2025, 2, 12)].t_mean_c)
        if kind == "complaint":
            # A complaint and point readings leave the duration unknown.
            spans = [(9, 9), (15, 15)]
        else:
            spans = [(9, 12), (12, 15)]
        for i, (start, end) in enumerate(spans):
            # The sample is on Wednesday. A short rural shift ends at 14:00.
            during_work = p.weekly_schedule != "rural_3d_week" or end <= 14
            observations.append([f"{contract.contract_id}-{i}", p.branch_id, contract.contract_id,
                f"2025-02-12T{start:02}:00:00Z", f"2025-02-12T{end:02}:00:00Z", "building_supply",
                "supply_temperature", 46 if kind in ("shortfall", "complaint") else 90, "C", outdoor,
                "verified_interval_logger", during_work, True])
    public.mkdir(parents=True, exist_ok=True)
    (public / "heat_quality_terms.json").write_text(json.dumps(agreements, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")
    write_csv(public / "heat_quality_observations.csv",
              ["observation_id", "branch_id", "contract_id", "start", "end", "point", "parameter",
               "measured_c", "unit", "outdoor_c", "source", "during_work", "is_synthetic"], observations)
    write_csv(public / "heat_quality_complaints.csv",
              ["branch_id", "contract_id", "observed_at", "issue", "is_synthetic"], complaints)
    truth = dict(seed=seed, is_synthetic=True, shared_city=city, shared_month="2025-02",
        chronic=[p.branch_id for p in chronic], controls=[p.branch_id for p in controls],
        temporary_closure=closed.branch_id, cold_snap=plan.cold_snap_branch_id,
        quality={p.branch_id: kind for kind, p in supplier_cases.items()},
        claim_rub={supplier_cases["shortfall"].branch_id: 1800},
        heating_events=history)
    evaluation = output / "evaluation"
    evaluation.mkdir(parents=True, exist_ok=True)
    (evaluation / "heat_operations_truth.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
