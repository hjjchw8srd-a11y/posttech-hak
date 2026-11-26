"""Export synthetic 2025 heat cards and the review queue from one archive."""

import argparse
import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from evaluate_heat_alerts import money, per_gcal_rate, tariff_for_interval, tariff_records
from heat_investment import add_local_context, investment_screen
from heat_norm import BUNDLE, periods, score_bundle
from tune_heat import TARGET, table


RECOMMENDATIONS = {
    "verify_readings": "Сверить обе даты и показания счётчика. Проверить, почему не передано промежуточное показание.",
    "check_heating": "Проверить температуру внутри ОПС и настройки отопления. При подтверждении перетопа отрегулировать подачу тепла.",
    "review_tariff": "Сверить повышенную ставку с договором и счётом поставщика.",
    "colder_weather": "Сопоставить рост расхода с похолоданием за месяц.",
}
CENT = Decimal("0.01")
BILL_EFFECTS = ("bill_volume_effect_rub", "bill_variable_rate_effect_rub", "bill_fixed_charge_effect_rub")


def estimate_cost(row, tariffs):
    if row.payment_scheme == "fixed_rent_all_inclusive":
        return 0.0, 0.0, "fixed_rent"
    rate = per_gcal_rate(row, tariffs)
    if rate is None:
        return None, None, "rate_unavailable"
    return float(rate), money(row.excess_gcal, rate), "single_variable_rate"


def bill_terms(row, tariffs):
    """Return exact monthly billed terms, with a unique rate for the entire month."""
    if row.cost_status != "exact" or row.months_spanned != 1 or row.payment_scheme not in {
            "fixed_rent_all_inclusive", "gcal_metered", "two_part_gcal"}:
        return None
    start = pd.Timestamp(row.start_date)
    if start.day != 1 or start + pd.offsets.MonthBegin() != pd.Timestamp(row.end_date):
        return None
    period = tariff_for_interval(row, tariffs)
    if period is None:
        return None
    try:
        billed = Decimal(str(row.cost_rub))
        quantity = Decimal(str(getattr(row, TARGET)))
        fixed = Decimal(str(period["fixed_part_rub_per_month"]))
        rate = (Decimal(0) if row.payment_scheme == "fixed_rent_all_inclusive"
                else Decimal(str(period["variable_tariff_rub_per_gcal"])))
    except (InvalidOperation, KeyError):
        return None
    if not all(value.is_finite() and value >= 0 for value in (billed, quantity, fixed, rate)):
        return None
    if (quantity * rate + fixed).quantize(CENT, rounding=ROUND_HALF_UP) != billed:
        return None
    return quantity, rate, fixed, billed


def explain_bill(current, previous, *, has_prior, has_month):
    if not has_month or not has_prior or current is None or previous is None:
        reason = ("not_monthly" if not has_month else
                  "no_prior_month" if not has_prior else "insufficient_bill_data")
        return reason, None, None, None, None, None

    q1, p1, f1, bill1 = current
    q0, p0, f0, bill0 = previous
    effects = ((q1 - q0) * p0, q1 * (p1 - p0), f1 - f0)
    displayed = tuple(value.quantize(CENT, rounding=ROUND_HALF_UP) for value in effects)
    delta = bill1 - bill0
    rounding = delta - sum(displayed)
    if delta > 0:
        reason = max(zip(effects, ("volume_increase", "variable_rate_increase", "fixed_charge_increase")),
                     key=lambda item: item[0])[1]
    else:
        reason = "bill_decreased" if delta < 0 else "bill_unchanged"
    return reason, *(float(value) for value in (delta, *displayed, rounding))


def build_cards(scored, calibration, tariffs, registry):
    cards = scored.reset_index().merge(registry, on=["branch_id", "location_id"], validate="many_to_one", how="left")
    if cards.region_code.isna().any():
        raise ValueError("Scored intervals must reference the archive branch registry")
    cards["actual_gcal"] = cards[TARGET]
    cards["heat_history_source"] = np.where(cards.past_intensity.notna(), "branch", "training_median")
    cards["alert_threshold_gcal"] = cards.q95_cal95
    cards["above_threshold"] = cards.actual_gcal.gt(cards.alert_threshold_gcal)
    cards["excess_gcal"] = (cards.actual_gcal - cards.expected_gcal).clip(lower=0)
    cards[["variable_rate_rub_per_gcal", "excess_rub", "excess_price_status"]] = pd.DataFrame(
        [estimate_cost(row, tariffs) for row in cards.itertuples(index=False)],
        index=cards.index,
    )
    # A multi-month interval becomes visible when the closing reading arrives.
    cards["closing_reading_month"] = cards.end_date.str[:7]
    cards["report_month"] = cards.start_date.str[:7].where(cards.months_spanned.eq(1))
    cards["_bill_terms"] = [bill_terms(row, tariffs) for row in cards.itertuples(index=False)]
    prior = calibration[calibration.months_spanned.eq(1)].copy()
    prior["prior_rate"] = [
        float(rate) if (rate := per_gcal_rate(row, tariffs)) is not None else np.nan
        for row in prior.itertuples(index=False)
    ]
    prior["_prior_terms"] = [bill_terms(row, tariffs) for row in prior.itertuples(index=False)]
    prior["calendar_month"] = prior.start_date.str[5:7]
    prior = prior[["branch_id", "calendar_month", TARGET, "hdd_18", "cost_rub", "prior_rate", "_prior_terms"]].rename(
        columns={TARGET: "prior_gcal", "hdd_18": "prior_hdd", "cost_rub": "prior_bill_rub"}
    )
    cards["calendar_month"] = cards.report_month.str[5:7]
    cards = cards.merge(prior, on=["branch_id", "calendar_month"], validate="many_to_one",
                        how="left", indicator=True)
    bill_fields = ["bill_change_status", "bill_change_rub", *BILL_EFFECTS, "bill_rounding_rub"]
    cards[bill_fields] = pd.DataFrame(
        [explain_bill(current, previous if isinstance(previous, tuple) else None,
                      has_prior=match == "both", has_month=pd.notna(month))
         for current, previous, match, month in zip(
             cards["_bill_terms"], cards["_prior_terms"], cards["_merge"], cards.report_month)],
        columns=bill_fields, index=cards.index,
    )
    tariff_effect = cards.actual_gcal * (cards.variable_rate_rub_per_gcal - cards.prior_rate)
    heat_effect = (cards.actual_gcal - cards.prior_gcal) * cards.prior_rate
    tariff_dominates = (
        cards.cost_rub.gt(cards.prior_bill_rub) & tariff_effect.gt(0) & tariff_effect.gt(heat_effect)
    )
    colder_and_higher_heat = cards.hdd_18.gt(cards.prior_hdd) & cards.actual_gcal.gt(cards.prior_gcal)
    cards["heat_assessment"] = np.select(
        [cards.report_month.isna(), cards.above_threshold, colder_and_higher_heat],
        ["verify_readings", "check_heating", "colder_weather"], default="within_threshold",
    )
    cards["assessment"] = np.select(
        [cards.report_month.isna(), cards.above_threshold, tariff_dominates, colder_and_higher_heat],
        ["verify_readings", "check_heating", "review_tariff", "colder_weather"],
        default="within_threshold",
    )
    cards["recommendation_ru"] = cards.assessment.map(RECOMMENDATIONS)
    cards["is_synthetic"] = True
    return cards[[
        "interval_id", "branch_id", "location_id", "settlement_name", "region_code", "region_name",
        "report_month", "closing_reading_month", "start_date", "end_date", "duration_days",
        "start_reading_gcal", "end_reading_gcal", "actual_gcal", "expected_gcal",
        "alert_threshold_gcal", "above_threshold", "excess_gcal", "excess_rub", "excess_price_status",
        "variable_rate_rub_per_gcal", "payment_scheme", "cost_rub", "cost_status", "avg_temp_c", "hdd_18",
        "prior_gcal", "prior_hdd", "prior_bill_rub", "prior_rate", "area_source",
        "assessment", "recommendation_ru", "is_synthetic", "weather_reference_gcal",
        "model_adjustment_gcal", "heat_history_source", "heat_assessment", *bill_fields,
    ]].sort_values(["start_date", "branch_id", "interval_id"])


def export(archive_path, output, *, installation=40000., annual_service=1000., recoverable_share=.5):
    with ZipFile(archive_path) as archive:
        _, previous_year, demo = periods(archive)
        scored = score_bundle(demo)
        branches = table(archive, "branches")
        registry = branches[["branch_id", "location_id"]].merge(
            table(archive, "locations")[["location_id", "settlement_name", "region_code", "region_name"]],
            on="location_id", validate="many_to_one",
        )
        cards = add_local_context(build_cards(scored, previous_year, tariff_records(archive), registry))
        cards.loc[cards.review_scope.eq("location_and_branch"), "recommendation_ru"] = (
            "Сопоставить даты отопительного сезона и режим теплоснабжения в городе. "
            "Проверить температуру и настройки отделения.")
    measures = investment_screen(cards, branches, 2025, installation=installation,
                                 annual_service=annual_service, recoverable_share=recoverable_share)
    queue = cards[cards.assessment.isin(["check_heating", "verify_readings"])].sort_values(
        ["excess_rub", "excess_gcal", "interval_id"], ascending=[False, False, True]
    )
    shared = queue[queue.review_scope.eq("location_and_branch")]
    city_reviews = shared.groupby(["report_month", "location_id", "settlement_name", "region_name"],
                                  as_index=False).agg(
        flagged_branches=("branch_id", "nunique"), other_branches_scored=("other_branches_scored", "first"))
    city_reviews["assessed_branches"] = city_reviews.pop("other_branches_scored") + 1
    city_reviews["is_synthetic"] = True
    output.mkdir(parents=True, exist_ok=True)
    cards.to_csv(output / "cards.csv", index=False, lineterminator="\n")
    queue.to_csv(output / "review_queue.csv", index=False, lineterminator="\n")
    city_reviews.to_csv(output / "location_reviews.csv", index=False, lineterminator="\n")
    measures.to_csv(output / "investment.csv", index=False, lineterminator="\n")
    model_spec = json.loads((BUNDLE / "model.json").read_text(encoding="utf-8"))["spec"]
    metadata = {
        "is_synthetic": True,
        "finance_schema_version": 2,
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        "training_year": 2023,
        "calibration_year": 2024,
        "report_year": 2025,
        "card_count": len(cards),
        "queue_count": len(queue),
        "location_reviews": len(city_reviews),
        "model": model_spec,
        "investment_scenario": {"installation_rub": installation, "yearly_service_rub": annual_service,
                                "recoverable_share": recoverable_share, "observed_year": 2025,
                                "branches": len(measures)},
    }
    (output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(cards)} cards and {len(queue)} reviews")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--installation-rub", type=float, default=40000.)
    parser.add_argument("--annual-service-rub", type=float, default=1000.)
    parser.add_argument("--recoverable-share", type=float, default=.5)
    args = parser.parse_args()
    export(args.archive, args.output, installation=args.installation_rub,
           annual_service=args.annual_service_rub, recoverable_share=args.recoverable_share)


if __name__ == "__main__":
    main()
