"""Calibrate heat alert bounds on 2024 and compare them on synthetic 2025."""

import argparse
import hashlib
import json
import math
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from importlib.metadata import version
from pathlib import Path
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd

from tune_heat import TARGET, columns, fit, make_split, table


ROOT = Path(__file__).resolve().parent
PREVIOUS = ROOT / "heat_results" / "lightgbm"
MEMBER_ROOT = "data/synthetic/energy_v1/"
METHODS = {
    "q95_raw": ("raw_q95_gcal", None),
    "point_cal95": ("expected_gcal", 0.95),
    "q95_cal95": ("raw_q95_gcal", 0.95),
    "point_cal99": ("expected_gcal", 0.99),
    "q95_cal99": ("raw_q95_gcal", 0.99),
}
COHORTS = ("one_month_cold", "one_month_other", "long")
STRESS_LEVELS = (15, 30, 50)
SCENARIO_IDS = {
    "cold_snap": ("scenario_1_cold_snap", "event_interval_id"),
    "overheat": ("scenario_2_thaw_overheating", "march_2025_interval_id"),
    "tariff_hike": ("scenario_3_tariff_hike", "nov_2025_interval_id"),
    "missing_reading": ("scenario_4_missed_reading", "combined_interval_id"),
}


def fit_point(train, frame, settings):
    return fit(train, frame, "history", settings.leaves, settings.minimum,
               settings.rate, settings.rounds, False)


def verify_reproduction(archive, settings):
    train, test = make_split(archive, 2025)
    _, refit = fit_point(train, test, settings)
    saved = lgb.Booster(model_str=(PREVIOUS / "model.txt").read_text(encoding="utf-8"))
    loaded = saved.predict(test[columns("history")], num_threads=3).clip(min=0)
    reference = pd.read_csv(PREVIOUS / "predictions_2025.csv").set_index(
        "interval_id", verify_integrity=True)
    inputs = test.set_index("interval_id", verify_integrity=True)
    if set(reference.index) != set(inputs.index):
        raise ValueError("The input archive and saved predictions cover different interval IDs")
    reference = reference.loc[inputs.index]
    for column in ("branch_id", "start_date", "end_date", TARGET):
        if not np.array_equal(reference[column], inputs[column]):
            raise ValueError(f"Saved prediction rows disagree with the archive on {column}")
    refit_delta = float(np.max(np.abs(refit - reference.expected_gcal)))
    loaded_delta = float(np.max(np.abs(loaded - reference.expected_gcal)))
    if loaded_delta > 1e-9:
        raise ValueError("The saved model does not reproduce the saved predictions")
    return {
        "training_intervals": len(train), "scored_intervals": len(test),
        "mae_gcal": float(np.mean(np.abs(refit - test[TARGET]))),
        "rmse_gcal": float(np.sqrt(np.mean((refit - test[TARGET]) ** 2))),
        "refit_max_delta_gcal": refit_delta,
        "loaded_model_max_delta_gcal": loaded_delta,
    }


def score(point, quantile, frame):
    features = frame[columns("history")]
    scored = frame.copy()
    scored["expected_gcal"] = point.predict(features).clip(min=0)
    scored["raw_q95_gcal"] = quantile.predict(features).clip(min=0)
    scored["cohort"] = np.select(
        [scored.duration_days.gt(31), scored.cold_share.ge(0.5)],
        ["long", "one_month_cold"], default="one_month_other")
    return scored.set_index("interval_id", verify_integrity=True)


def upper_order_statistic(values, level):
    n = len(values)
    rank = math.ceil((n + 1) * level)
    if rank > n:
        raise ValueError(f"Too few calibration rows ({n}) for coverage {level}")
    return float(np.partition(np.asarray(values), rank - 1)[rank - 1])


def calibrate(frame):
    scale = frame.expected_gcal.clip(lower=1)
    sizes = frame.groupby("cohort").size().to_dict()
    corrections = {}
    for name, (base, level) in METHODS.items():
        if level is None:
            continue
        scores = (frame[TARGET] - frame[base]) / scale
        corrections[name] = {
            cohort: upper_order_statistic(
                scores[frame.cohort.eq(cohort)] if sizes.get(cohort, 0) >= 100 else scores,
                level)
            for cohort in COHORTS
        }
    return corrections, {cohort: int(sizes.get(cohort, 0)) for cohort in COHORTS}


def apply_bounds(frame, corrections):
    frame = frame.copy()
    scale = frame.expected_gcal.clip(lower=1)
    for name, (base, level) in METHODS.items():
        bound = frame[base]
        if level is not None:
            bound = bound + scale * frame.cohort.map(corrections[name])
        frame[name] = np.maximum(frame.expected_gcal, bound)
    return frame


def fit_alert_models(train, calibration, settings):
    point, _ = fit_point(train, calibration, settings)
    quantile = lgb.LGBMRegressor(**point.get_params()).set_params(objective="quantile", alpha=0.95)
    feature_columns = columns("history")
    quantile.fit(train[feature_columns], train[TARGET])
    calibrated = score(point, quantile, calibration)
    corrections, sizes = calibrate(calibrated)
    return point, quantile, calibrated, corrections, sizes


def alert_rates(frame):
    return {name: {
        "alerts": int(frame[TARGET].gt(frame[name]).sum()),
        "per_100": float(100 * frame[TARGET].gt(frame[name]).mean()) if len(frame) else None,
    } for name in METHODS}


def describe_normals(frame):
    slices = {"all": frame, "positive_heat": frame[frame[TARGET].gt(0)]}
    slices.update({cohort: frame[frame.cohort.eq(cohort)] for cohort in COHORTS})
    return {name: {"intervals": len(subset), "rates": alert_rates(subset)}
            for name, subset in slices.items()}


def read_scenarios(archive):
    return json.loads(archive.read(MEMBER_ROOT + "evaluation/scenarios_truth.json"))


def tariff_records(archive):
    return {cid: group.to_dict("records") for cid, group in
            table(archive, "tariffs").groupby("contract_id")}


def tariff_for_interval(row, tariffs):
    periods = [period for period in tariffs.get(row.contract_id, ())
               if period["valid_from"] < row.end_date and period["valid_to"] > row.start_date]
    if len(periods) != 1:
        return None
    period = periods[0]
    if period["valid_from"] <= row.start_date and row.end_date <= period["valid_to"]:
        return period
    return None


def per_gcal_rate(row, tariffs):
    if row.cost_status != "exact" or row.payment_scheme not in {"gcal_metered", "two_part_gcal"}:
        return None
    period = tariff_for_interval(row, tariffs)
    if period is None:
        return None
    try:
        rate = Decimal(str(period["variable_tariff_rub_per_gcal"]))
    except (InvalidOperation, KeyError):
        return None
    return rate if rate.is_finite() and rate >= 0 else None


def money(energy, rate):
    return float((Decimal(str(energy)) * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def describe_scenarios(frame, truth, tariffs):
    results = {}
    for scenario, (section, id_field) in SCENARIO_IDS.items():
        label = truth[section]
        interval_id = label[id_field]
        if interval_id not in frame.index:
            results[scenario] = {"interval_id": interval_id, "scored": False}
            continue
        row = frame.loc[interval_id]
        results[scenario] = {
            "interval_id": interval_id, "branch_id": row.branch_id, "scored": True,
            "start": row.start_date, "end_exclusive": row.end_date,
            "duration_days": int(row.duration_days), "actual_gcal": float(row[TARGET]),
            "expected_gcal": float(row.expected_gcal),
            "bounds_gcal": {name: float(row[name]) for name in METHODS},
            "alerts": {name: bool(row[TARGET] > row[name]) for name in METHODS},
        }
        if scenario == "overheat":
            estimated = max(0, row[TARGET] - row.expected_gcal)
            rate = per_gcal_rate(row, tariffs)
            results[scenario].update(
                true_excess_gcal=float(label["excess_gcal"]),
                estimated_excess_gcal=float(estimated),
                true_excess_rub=float(label["excess_cost_rub"]),
                estimated_excess_rub=money(estimated, rate) if rate is not None else None)
        elif scenario == "tariff_hike":
            results[scenario].update(
                prior_bill_rub=float(label["nov_2024_cost_rub"]),
                current_bill_rub=float(label["nov_2025_cost_rub"]))
        elif scenario == "cold_snap":
            peer_ids = [row.branch_id, *label["comparable_peer_branch_ids"]]
            peers = frame[frame.branch_id.isin(peer_ids) & frame.start_date.eq(row.start_date)
                          & frame.end_date.eq(row.end_date)]
            results[scenario].update(peer_group_size=len(peers), peer_group_rates=alert_rates(peers))
    return results


def sample_for_stress(frame):
    candidates = frame[frame[TARGET].gt(0)].sort_index().sample(frac=1, random_state=4243)
    long = candidates[candidates.cohort.eq("long")].drop_duplicates("branch_id").head(60)
    short = candidates[candidates.cohort.ne("long") & ~candidates.branch_id.isin(long.branch_id)]
    return pd.concat([long, short.drop_duplicates("branch_id").head(200)])


def stress_test(frame, tariffs):
    sample = sample_for_stress(frame)
    rates = pd.Series(
        [per_gcal_rate(row, tariffs) for row in sample.itertuples()],
        index=sample.index, dtype=object)
    output = {"sample_seed": 4243, "branches": len(sample),
              "long_intervals": int(sample.cohort.eq("long").sum()),
              "normal_alerts": alert_rates(sample), "levels": {}}
    for percent in STRESS_LEVELS:
        added = (sample[TARGET] * (percent / 100)).round(3)
        after = (sample[TARGET] + added).round(3)
        estimate = (after - sample.expected_gcal).clip(lower=0)
        long = sample.cohort.eq("long")
        groups = {"all": sample.index, "one_month": sample.index[~long], "long": sample.index[long]}
        priced = rates.dropna()
        ruble_errors = [
            abs(money(estimate.loc[key], rate) - money(added.loc[key], rate))
            for key, rate in priced.items()
        ]
        output["levels"][str(percent)] = {
            "median_added_gcal": float(added.median()),
            "mae_excess_gcal": float(np.mean(np.abs(estimate - added))),
            "priced_intervals": len(priced),
            "mae_excess_rub": float(np.mean(ruble_errors)) if ruble_errors else None,
            "detection_by_duration": {
                group: {
                    "cases": len(ids),
                    "methods": {
                        name: describe_detection(sample.loc[ids], after.loc[ids], name)
                        for name in METHODS
                    },
                } for group, ids in groups.items()
            }
        }
    return output


def describe_detection(sample, after, method):
    detected = after.gt(sample[method])
    return {
        "detected": int(detected.sum()),
        "newly_detected": int((detected & sample[TARGET].le(sample[method])).sum()),
        "missed": int((~detected).sum()),
    }


def evaluate_archive(archive, frame, with_stress):
    truth = read_scenarios(archive)
    tariffs = tariff_records(archive)
    scenarios = describe_scenarios(frame, truth, tariffs)
    overheat_id = scenarios["overheat"]["interval_id"]
    normals = frame.drop(index=overheat_id, errors="ignore")
    results = {"normal_intervals": describe_normals(normals), "scenarios": scenarios}
    if with_stress:
        results["controlled_overheating"] = stress_test(normals, tariffs)
    return results


def run(original_path, holdout_path):
    settings = pd.read_csv(PREVIOUS / "search.csv").iloc[0]
    with ZipFile(original_path) as original, ZipFile(holdout_path) as holdout:
        metadata = {
            name: json.loads(archive.read(MEMBER_ROOT + "validation_report.json"))
            for name, archive in (("original", original), ("holdout", holdout))
        }
        if not all(report["passed"] for report in metadata.values()):
            raise ValueError("Both datasets must pass validation")
        if metadata["original"]["seed"] == metadata["holdout"]["seed"]:
            raise ValueError("The holdout must be generated with a different seed")
        interval_member = MEMBER_ROOT + "public/heat_intervals.csv"
        if original.getinfo(interval_member).CRC == holdout.getinfo(interval_member).CRC:
            raise ValueError("The holdout must contain different heat intervals")

        reproduction = verify_reproduction(original, settings)
        train, future = make_split(original, 2024, through_year=2025)
        calibration = future[future.end_date.le("2025-01-01")]
        demo = future[future.start_date.ge("2025-01-01")]
        point, quantile, calibrated, corrections, sizes = fit_alert_models(
            train, calibration, settings
        )
        demo = apply_bounds(score(point, quantile, demo), corrections)
        _, holdout_demo = make_split(holdout, 2024, through_year=2025)
        holdout_demo = holdout_demo[holdout_demo.start_date.ge("2025-01-01")]

        holdout_demo = apply_bounds(score(point, quantile, holdout_demo), corrections)
        return {
            "versions": {package: version(package) for package in ("lightgbm", "numpy", "pandas", "scikit-learn", "scipy")},
            "archive_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest()
                               for name, path in (("original", original_path), ("holdout", holdout_path))},
            "dataset_seeds": {name: info["seed"] for name, info in metadata.items()},
            "reproduction": reproduction,
            "alert_training_intervals": len(train),
            "calibration": {"cohort_sizes": sizes, "corrections": corrections,
                            "normal_intervals": describe_normals(apply_bounds(calibrated, corrections))},
            "original_2025": evaluate_archive(original, demo, with_stress=False),
            "holdout_2025": evaluate_archive(holdout, holdout_demo, with_stress=True),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path, help="Original seed 42 archive")
    parser.add_argument("holdout", type=Path, help="New population generated with another seed")
    parser.add_argument("--output", type=Path, default=ROOT / "heat_results" / "alert_evaluation.json")
    args = parser.parse_args()
    report = run(args.original, args.holdout)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("Wrote", args.output)


if __name__ == "__main__":
    main()
