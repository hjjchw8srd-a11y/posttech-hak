import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from heat_features_v2 import build_features
from heat_norm_v2 import HeatModelV2
from heat_peers_v2 import assess_peers
from tools.energy_dataset_v2.raw_import import digest_frame, read_table


def metrics(frame: pd.DataFrame, predicted: np.ndarray) -> dict:
    if frame.empty:
        return {"status": "empty_slice", "n": 0, "mae": None}
    errors = np.abs(frame.actual.to_numpy() - predicted)
    actual_sum = float(frame.actual.sum())
    return {"status": "ok", "n": len(frame), "coverage": float(np.isfinite(predicted).mean()),
            "mae": float(errors.mean()), "rmse": float(np.sqrt(np.mean(errors ** 2))),
            "wape": float(errors.sum() / actual_sum * 100) if actual_sum else None}


def bootstrap(frame: pd.DataFrame, predicted: np.ndarray, reference: np.ndarray, repeats: int = 2000) -> dict:
    groups = pd.DataFrame({"branch_id": frame.branch_id, "n": 1, "e1": np.abs(frame.actual - predicted), "e0": np.abs(frame.actual - reference)}).groupby("branch_id").sum()
    if groups.empty:
        return {"status": "empty_slice", "ci": None}
    rng = np.random.default_rng(20260405)
    values = []
    for _ in range(repeats):
        sample = groups.to_numpy()[rng.integers(0, len(groups), len(groups))].sum(axis=0)
        if sample[2] == 0:
            return {"status": "zero_baseline_mae", "ci": None}
        values.append(100 * (sample[1] - sample[2]) / sample[2])
    return {"status": "ok", "ci": np.quantile(values, [0.025, 0.975]).tolist(), "low_cluster_count": len(groups) < 20}


def run(dataset: Path, cleaned: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    for path in (dataset / "public").glob("*.csv"):
        assert digest_frame(read_table(path), path.stem) == digest_frame(read_table(cleaned / "C_native" / path.name), path.stem)
    frames = {}
    for case, directory in [("B_clean", dataset / "public"), ("C", cleaned / "C_native"), ("D_knn", cleaned / "D_knn"), ("D_group", cleaned / "D_group"), ("D_native", cleaned / "D_native")]:
        frames[case] = build_features(directory)
        print("features", case, len(frames[case]), flush=True)
    frames["A_clean"] = frames["B_clean"]
    frames["A_masked"] = frames["D_group"]
    valid = frames["B_clean"].is_admissible & ~frames["B_clean"].is_holdout & frames["B_clean"].start_date.ge("2024-01-01") & frames["B_clean"].end_date.le("2025-01-01")
    test = frames["B_clean"].is_admissible & frames["B_clean"].start_date.ge("2025-01-01") & frames["B_clean"].end_date.le("2026-01-01")
    trials = []
    models = {}
    for case in ["A_clean", "A_masked"]:
        candidates = []
        for rounds, leaves in [(200, 15), (400, 31)]:
            model = HeatModelV2("A", rounds, leaves).fit(frames[case])
            score = metrics(frames[case][valid], model.predict(frames[case][valid]))["mae"]
            candidates.append((score, model))
            trials.append({"case": case, "family": "A", "rounds": rounds, "leaves": leaves, "validation_mae": score})
        models[case] = min(candidates, key=lambda pair: pair[0])[1]
    robust = []
    for family in ["core", "core_residual", "full"]:
        for rounds, leaves in [(200, 15), (400, 31)]:
            model_set = {}
            scores = {}
            for case in ["B_clean", "D_knn", "D_group", "D_native"]:
                model = HeatModelV2(family, rounds, leaves).fit(frames[case])
                score = metrics(frames[case][valid], model.predict(frames[case][valid]))["mae"]
                model_set[case] = model
                scores[case] = score
            best_d = min(["D_knn", "D_group", "D_native"], key=lambda key: scores[key])
            robust.append({"family": family, "rounds": rounds, "leaves": leaves, "scores": scores,
                           "best_d": best_d, "nondegrading_validation": scores[best_d] <= scores["B_clean"] + 1e-12,
                           "models": model_set})
            print("validation", family, rounds, scores, flush=True)
    eligible = [trial for trial in robust if trial["nondegrading_validation"]]
    selected = min(eligible or robust, key=lambda trial: trial["scores"][trial["best_d"]])
    models.update(selected["models"])
    models["C"] = models["B_clean"]
    chosen = selected["best_d"]
    predictions = {}
    results = {}
    for case, model in models.items():
        frame = frames[case][test]
        predicted = model.predict(frame)
        predictions[case] = predicted
        results[case] = metrics(frame, predicted)
        results[case]["slices"] = {}
        slices = {
            "warehouse": frame.object_type.eq("warehouse"), "embedded": frame.placement_type.eq("embedded"),
            "detached": frame.placement_type.eq("detached"), "unseen_branches": frame.is_holdout,
            "new_branches": frame.active_from.gt("2023-01-01"),
        }
        slices.update({str(climate): frame.climate_profile.eq(climate) for climate in frame.climate_profile.unique()})
        for name, mask in slices.items():
            results[case]["slices"][name] = metrics(frame[mask], predicted[mask.to_numpy()])
    clean_difference = float(np.max(np.abs(predictions["C"] - predictions["B_clean"])))
    assert clean_difference <= 1e-6
    final_model = models[chosen]
    final_model.save(output / "bundle")
    models["A_clean"].save(output / "baseline_A")
    final_frame = frames[chosen][test]
    cold = final_model.predict(final_frame, force_cold=True)
    results["forced_cold_start"] = metrics(final_frame, cold)
    intervals = {}
    for reference in ["A_clean", "B_clean"]:
        intervals[reference] = bootstrap(final_frame, predictions[chosen], predictions[reference])
    unchanged = final_frame.copy()
    unchanged["actual"] = unchanged.actual + 100
    unchanged["actual_work_temp_c"] = -50
    assert np.array_equal(final_model.predict(unchanged), predictions[chosen])
    calibration = frames[chosen][valid]
    calibration_prediction = final_model.predict(calibration)
    residual = calibration.actual.to_numpy() - calibration_prediction
    upper_margin = max(0.0, float(np.quantile(residual, 0.95)))
    (output / "bundle" / "calibration.json").write_text(json.dumps({"upper_margin_gcal": upper_margin, "validation_end": "2025-01-01", "strategy": chosen}), encoding="utf-8")
    export = final_frame[["branch_id", "interval_id", "start_date", "end_date", "actual", "is_holdout", "object_type"]].copy()
    export["expected_gcal"] = predictions[chosen]
    export["upper_gcal"] = predictions[chosen] + upper_margin
    export["method_used"] = np.where(final_frame.past_intensity.notna(), "history_norm", "passport_weather_cold_start")
    export["fallback_reason"] = np.where(final_frame.past_intensity.notna(), "none", "no_branch_history")
    export.to_csv(output / "predictions_2025.csv", index=False)
    cross = frames[chosen].is_admissible & frames[chosen].start_date.lt("2025-01-01") & frames[chosen].end_date.gt("2025-01-01")
    results["cross_boundary_eval"] = metrics(frames[chosen][cross], final_model.predict(frames[chosen][cross]))
    all_predictions = final_model.predict(frames[chosen])
    peer_rows = assess_peers(frames[chosen], "2025-02", all_predictions)
    peer_rows.to_csv(output / "peers_2025_02.csv", index=False)
    results["peers"] = {"n": len(peer_rows), "methods": peer_rows.method_used.value_counts().to_dict()}
    truth = json.loads((dataset / "evaluation/scenarios_truth.json").read_text(encoding="utf-8"))
    over_branch = truth["scenario_2_thaw_overheating"]["branch_id"]
    over = final_frame.branch_id.eq(over_branch) & final_frame.start_date.eq("2025-03-01")
    flag = final_frame.actual.to_numpy() > export.upper_gcal.to_numpy()
    normal = ~over.to_numpy()
    results["alerts"] = {"controlled_overheat_count": int(over.sum()), "controlled_overheat_detected": int(flag[over.to_numpy()].sum()),
                         "other_interval_alert_rate": float(flag[normal].mean()),
                         "note": "Other intervals are not completely labelled; this rate is not a measured false-positive rate."}
    report = {
        "metrics": results, "comparisons": intervals, "selection": {key: value for key, value in selected.items() if key != "models"},
        "validation_trials": trials + [{key: value for key, value in trial.items() if key != "models"} for trial in robust],
        "selected_strategy": chosen, "c_max_prediction_difference": clean_difference,
        "acceptance_threshold_percent": 0.0,
        "acceptance_passed": all(item["ci"] is not None and item["ci"][1] <= 0.0 for item in intervals.values()),
        "selection_protocol": "Before test: best validation candidate with D validation MAE <= B validation MAE; compare mandatory-only and full feature sets, then freeze.",
    }
    (output / "benchmark.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"selection": report["selection"], "test": {key: results[key]["mae"] for key in models}, "comparisons": intervals, "passed": report["acceptance_passed"]}, ensure_ascii=False), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=Path("data/synthetic/energy_v2"))
    parser.add_argument("--cleaned", type=Path, default=Path("heat_results/v2_cleaning"))
    parser.add_argument("--output", type=Path, default=Path("heat_results/v2_benchmark"))
    args = parser.parse_args()
    run(args.dataset, args.cleaned, args.output)
