"""Export synthetic 2025 heat cards and the review queue from one archive."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from evaluate_heat_alerts import (
    PREVIOUS, apply_bounds, fit_alert_models, money, per_gcal_rate, score, tariff_records,
)
from tune_heat import TARGET, make_split, table


RECOMMENDATIONS = {
    "verify_readings": "Сверить обе даты и показания счётчика. Проверить, почему не передано промежуточное показание.",
    "check_heating": "Проверить температуру внутри ОПС и настройки отопления. При подтверждении перетопа отрегулировать подачу тепла.",
    "review_tariff": "Сверить повышенную ставку с договором и счётом поставщика.",
    "colder_weather": "Сопоставить рост расхода с похолоданием за месяц.",
}


def estimate_cost(row, tariffs):
    if row.payment_scheme == "fixed_rent_all_inclusive":
        return 0.0, 0.0, "fixed_rent"
    rate = per_gcal_rate(row, tariffs)
    if rate is None or not rate.is_finite() or rate < 0:
        return None, None, "rate_unavailable"
    return float(rate), money(row.excess_gcal, rate), "single_variable_rate"


def build_cards(scored, calibration, tariffs, registry):
    cards = scored.reset_index().merge(registry, on=["branch_id", "location_id"], validate="many_to_one", how="left")
    if cards.region_code.isna().any():
        raise ValueError("Scored intervals must reference the archive branch registry")
    cards["actual_gcal"] = cards[TARGET]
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
    prior = calibration[calibration.months_spanned.eq(1)].copy()
    prior["prior_rate"] = [
        float(rate) if (rate := per_gcal_rate(row, tariffs)) is not None else np.nan
        for row in prior.itertuples(index=False)
    ]
    prior["calendar_month"] = prior.start_date.str[5:7]
    prior = prior[["branch_id", "calendar_month", TARGET, "hdd_18", "cost_rub", "prior_rate"]].rename(
        columns={TARGET: "prior_gcal", "hdd_18": "prior_hdd", "cost_rub": "prior_bill_rub"}
    )
    cards["calendar_month"] = cards.report_month.str[5:7]
    cards = cards.merge(prior, on=["branch_id", "calendar_month"], validate="many_to_one", how="left")
    tariff_effect = cards.actual_gcal * (cards.variable_rate_rub_per_gcal - cards.prior_rate)
    heat_effect = (cards.actual_gcal - cards.prior_gcal) * cards.prior_rate
    tariff_dominates = (
        cards.cost_rub.gt(cards.prior_bill_rub) & tariff_effect.gt(0) & tariff_effect.gt(heat_effect)
    )
    colder_and_higher_heat = cards.hdd_18.gt(cards.prior_hdd) & cards.actual_gcal.gt(cards.prior_gcal)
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
        "assessment", "recommendation_ru", "is_synthetic",
    ]].sort_values(["start_date", "branch_id", "interval_id"])


def export(archive_path, output):
    settings = pd.read_csv(PREVIOUS / "search.csv").iloc[0]
    with ZipFile(archive_path) as archive:
        train, future = make_split(archive, 2024, through_year=2025)
        calibration = future[future.end_date.le("2025-01-01")]
        demo = future[future.start_date.ge("2025-01-01")]
        point, quantile, _, corrections, _ = fit_alert_models(train, calibration, settings)
        scored = apply_bounds(score(point, quantile, demo), corrections)
        registry = table(archive, "branches")[["branch_id", "location_id"]].merge(
            table(archive, "locations")[["location_id", "settlement_name", "region_code", "region_name"]],
            on="location_id", validate="many_to_one",
        )
        cards = build_cards(scored, calibration, tariff_records(archive), registry)
    queue = cards[cards.assessment.isin(["check_heating", "verify_readings"])].sort_values(
        ["excess_rub", "excess_gcal", "interval_id"], ascending=[False, False, True]
    )
    output.mkdir(parents=True, exist_ok=True)
    cards.to_csv(output / "cards.csv", index=False, lineterminator="\n")
    queue.to_csv(output / "review_queue.csv", index=False, lineterminator="\n")
    metadata = {
        "is_synthetic": True,
        "archive_sha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        "training_year": 2023,
        "calibration_year": 2024,
        "report_year": 2025,
        "card_count": len(cards),
        "queue_count": len(queue),
    }
    (output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"Exported {len(cards)} cards and {len(queue)} reviews")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    export(args.archive, args.output)


if __name__ == "__main__":
    main()
