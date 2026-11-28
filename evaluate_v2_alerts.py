import json
from pathlib import Path

import pandas as pd

from heat_comfort_v2 import monthly_comfort


def confusion(expected, predicted) -> dict:
    true_positive = int((expected & predicted).sum())
    false_positive = int((~expected & predicted).sum())
    false_negative = int((expected & ~predicted).sum())
    true_negative = int((~expected & ~predicted).sum())
    return {
        "tp": true_positive, "fp": false_positive, "fn": false_negative, "tn": true_negative,
        "fpr": false_positive / (false_positive + true_negative) if false_positive + true_negative else None,
        "fnr": false_negative / (false_negative + true_positive) if false_negative + true_positive else None,
    }


def evaluate(dataset: Path, benchmark: Path) -> dict:
    predictions = pd.read_csv(benchmark / "predictions_2025.csv")
    predictions["month"] = predictions.start_date.str[:7]
    predictions = predictions[predictions.start_date.str.endswith("-01") & predictions.end_date.str.endswith("-01")]
    predictions = predictions[(pd.to_datetime(predictions.end_date) - pd.to_datetime(predictions.start_date)).dt.days.le(31)]
    truth = pd.read_csv(dataset / "evaluation/monthly_heat_truth.csv")
    measured = monthly_comfort(dataset / "public")
    joined = predictions.merge(truth, on=["branch_id", "month"], validate="one_to_one").merge(measured, on=["branch_id", "month"], validate="one_to_one")
    report = {
        "n": len(joined),
        "label_definition": "Synthetic latent supply: overheat delivered > 1.20 * counterfactual; underheat delivered < 0.90 * counterfactual. These are engineering labels, not legal claim criteria.",
        "overheat": confusion(joined.overheat_label, joined.actual > joined.upper_gcal),
        "underheat": confusion(joined.underheat_label, joined.comfort_status.eq("below_target")),
        "comfort_threshold_c": 1.5,
    }
    (benchmark / "alerts.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return report


if __name__ == "__main__":
    evaluate(Path("data/synthetic/energy_v2"), Path("heat_results/v2_benchmark"))
