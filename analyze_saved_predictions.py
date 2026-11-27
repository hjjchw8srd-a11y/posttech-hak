"""Recheck published 2025 predictions and explore alert volumes offline.

This diagnostic uses only saved predictions. It cannot measure false alarms or
recall because the full event labels are absent from this repository.
"""

import csv
import json
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parent
LIGHTGBM = ROOT / "heat_results/lightgbm/predictions_2025.csv"
RIDGE = ROOT / "heat_results/predictions_2025.csv"
OUTPUT = ROOT / "heat_results/alert_diagnostics.json"
THRESHOLDS_GCAL = (0.5, 1.0, 1.5, 2.0, 2.5)
SHOWCASE_INTERVAL = "INT-036389"


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return {row["interval_id"]: row for row in csv.DictReader(stream)}


def metrics(actual, predicted):
    differences = [a - p for a, p in zip(actual, predicted)]
    return {
        "count": len(differences),
        "mae_gcal": sum(abs(x) for x in differences) / len(differences),
        "rmse_gcal": math.sqrt(sum(x * x for x in differences) / len(differences)),
    }


def main():
    lightgbm = read_csv(LIGHTGBM)
    ridge = read_csv(RIDGE)
    if set(lightgbm) != set(ridge):
        raise ValueError("Prediction files cover different interval IDs")

    ids = sorted(lightgbm)
    actual = [float(lightgbm[key]["branch_attributed_gcal"]) for key in ids]
    expected = [float(lightgbm[key]["expected_gcal"]) for key in ids]
    ridge_expected = [float(ridge[key]["ridge"]) for key in ids]
    if any(abs(value - float(ridge[key]["branch_attributed_gcal"])) > 1e-9
           for key, value in zip(ids, actual)):
        raise ValueError("Actual consumption differs across prediction files")

    residuals = [a - p for a, p in zip(actual, expected)]
    showcase = lightgbm[SHOWCASE_INTERVAL]
    showcase_excess = float(showcase["branch_attributed_gcal"]) - float(showcase["expected_gcal"])
    alerts = []
    for threshold in THRESHOLDS_GCAL:
        count = sum(value > threshold for value in residuals)
        alerts.append({"threshold_gcal": threshold, "flagged_intervals": count,
                       "flagged_per_100_intervals": 100 * count / len(ids),
                       "showcase_flagged": showcase_excess > threshold})

    report = {
        "source": "saved predictions from commit 1f50cf1, synthetic 2025",
        "lightgbm": metrics(actual, expected),
        "ridge_on_same_intervals": metrics(actual, ridge_expected),
        "showcase": {"interval_id": SHOWCASE_INTERVAL,
                     "branch_id": showcase["branch_id"],
                     "excess_gcal": showcase_excess,
                     "larger_positive_residuals": sum(value > showcase_excess for value in residuals)},
        "threshold_diagnostics": alerts,
        "limitation": "Counts are flagged intervals, not false positives. Full event labels and the training archive are absent.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
