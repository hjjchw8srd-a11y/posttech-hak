import argparse
import json
from pathlib import Path

import joblib
import numpy as np

from benchmark_v2 import bootstrap, metrics
from heat_features_v2 import build_features
from tools.energy_dataset_v2.cleaning import clean
from tools.energy_dataset_v2.raw_import import generate_raw


def evaluate(dataset: Path, benchmark: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    generate_raw(dataset, seed=20260408)
    clean(dataset / "raw_import/D", output / "D_knn", "knn")
    clean_frame = build_features(dataset / "public")
    masked_frame = build_features(output / "D_knn")
    test = clean_frame.is_admissible & clean_frame.start_date.ge("2025-01-01") & clean_frame.end_date.le("2026-01-01")
    sample = clean_frame[test]
    model = joblib.load(benchmark / "bundle/model.joblib")
    baseline = joblib.load(benchmark / "baseline_A/model.joblib")
    expected_clean = model.predict(sample)
    expected_masked = model.predict(masked_frame[test])
    reference = baseline.predict(sample)
    comparison = bootstrap(sample, expected_masked, reference)
    masked_comparison = bootstrap(sample, expected_masked, expected_clean)
    report = {
        "seed": json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))["seed"],
        "protocol": "Frozen model and hyperparameters from seed 20260405; history and imputation use only this dataset's 2023 records, excluding holdout branches.",
        "A_clean": metrics(sample, reference), "B_clean": metrics(sample, expected_clean),
        "D_knn": metrics(sample, expected_masked), "comparison_A": comparison,
        "comparison_B": masked_comparison,
        "max_masked_difference": float(np.abs(expected_clean - expected_masked).max()),
        "acceptance_passed": comparison["ci"][1] <= 0 and masked_comparison["ci"][1] <= 0,
    }
    (output / "independent.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=Path("data/synthetic/energy_v2_independent"))
    parser.add_argument("--benchmark", type=Path, default=Path("heat_results/v2_benchmark"))
    parser.add_argument("--output", type=Path, default=Path("heat_results/v2_independent"))
    args = parser.parse_args()
    evaluate(args.dataset, args.benchmark, args.output)
