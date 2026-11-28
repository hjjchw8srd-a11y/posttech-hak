"""Monthly ML forecasts. Run with python -m tools.energy_dataset.train_ml."""
import argparse
import json
import subprocess
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd

from .train_resources_v2 import KEY, TARGET, RESOURCES, TRAINING, design_matrix, fit_model, metrics, read_resource


def history_features(frame, resource):
    """Online ridge regression per branch. Predict each month before updating."""
    frame = frame.sort_values(KEY).reset_index(drop=True).copy()
    cols = {
        "heat": ["hdd_18", "heating_days", "working_hours"],
        "gas": ["hdd_18", "heating_days", "working_hours"],
        "electricity": ["working_hours", "hdd_18", "heating_days", "cdd_22", "daylight_hours"],
        "water": ["working_days", "planned_visitors", "season"],
    }[resource]
    frame["season"] = np.cos(2 * np.pi * frame.month_of_year / 12)
    scale = {"hdd_18": 500, "heating_days": 30, "working_hours": 200, "working_days": 25,
             "cdd_22": 50, "daylight_hours": 12, "planned_visitors": 3000, "season": 1}
    x = np.column_stack([np.ones(len(frame)), frame[cols].to_numpy() / [scale[c] for c in cols]])
    if "heating_days" in cols:
        active = frame.heating_days.gt(0).to_numpy()
        x = np.column_stack([x, active, active * frame.hdd_18 / 500])
        if resource in ("heat", "gas"):
            x = np.column_stack([np.ones(len(frame)), active * frame.hdd_18 / 500, frame.heating_days / 30])
    size = x.shape[1]
    y = frame[TARGET].to_numpy()
    forecast = np.full(len(frame), np.nan)
    for indices in frame.groupby("branch_id", sort=False).indices.values():
        inverse = np.eye(size) * 1000
        weights = np.zeros(size)
        count = 0
        for i in indices:
            row = x[i]
            estimate = row @ weights
            if count >= size:
                forecast[i] = estimate
            if np.isfinite(y[i]):
                projected = inverse @ row
                gain = projected / (1 + row @ projected)
                weights += gain * (y[i] - estimate)
                inverse -= np.outer(gain, projected)
                count += 1
    frame["local_ml"] = forecast
    prior = frame[KEY + [TARGET]].copy()
    prior["month"] += pd.DateOffset(years=1)
    return frame.merge(prior.rename(columns={TARGET: "year_ago"}), on=KEY, how="left", validate="1:1")


def predict_saved(frame, resource, directory):
    """Frame contains dated catalog inputs, closed targets and NaN for forecast months."""
    frame = history_features(frame, resource)
    info = json.loads((directory / "metrics.json").read_text())["resources"][resource]
    booster = lgb.Booster(model_file=str(directory / f"{resource}.txt"))
    values = booster.predict(design_matrix(frame, booster.feature_name()), num_threads=4)
    if info["add_local_ml_prediction"]:
        values += frame.local_ml.fillna(0).clip(lower=0).to_numpy()
    return frame[KEY].assign(forecast=values.clip(min=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--ref", default="ac7a1e7")
    parser.add_argument("--output", type=Path, default=Path("data/synthetic/energy_v2_network_training/forecast_ml"))
    args = parser.parse_args()
    data = subprocess.check_output(["git", "-C", str(args.repo), "show", f"{args.ref}:{TRAINING}"])
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"ref": args.ref, "seed": 42, "synthetic": True, "weather": "realized synthetic monthly weather",
              "mode": "one month ahead with closed previous months", "resources": {}}
    with ZipFile(BytesIO(data)) as archive:
        catalog = pd.read_csv(archive.open("feature_catalog.csv"))
        for resource in RESOURCES:
            frame, columns = read_resource(archive, catalog, resource)
            if resource == "electricity":
                weather = pd.read_csv(archive.open("heat/features.csv"), usecols=KEY + ["heating_days"], parse_dates=["month"])
                frame = frame.merge(weather, on=KEY, validate="1:1")
                columns.append("heating_days")
            frame = history_features(frame, resource)
            train, val, test = (frame.split.eq(s) for s in ("train", "validation", "test"))
            matrix = design_matrix(frame, columns + ["season", "year_ago", "local_ml"])
            model = fit_model(matrix, frame[TARGET], train, val)
            base = frame.local_ml.fillna(0).clip(lower=0)
            correction = fit_model(matrix, frame[TARGET] - base, train, val)
            direct_val = model.predict(matrix.loc[val]).clip(min=0)
            corrected_val = (base[val] + correction.predict(matrix.loc[val])).clip(lower=0)
            use_base = metrics(frame.loc[val, TARGET], corrected_val)["mae"] < metrics(frame.loc[val, TARGET], direct_val)["mae"]
            if use_base:
                model = correction
            else:
                base = base * 0
            path = args.output / f"{resource}.txt"
            model.booster_.save_model(path)
            booster = lgb.Booster(model_file=str(path))
            predictions = (base.to_numpy() + booster.predict(matrix, num_threads=4)).clip(min=0)
            np.testing.assert_allclose(predictions[test], (base[test] + model.predict(matrix.loc[test])).clip(lower=0))
            results = {key: metrics(frame.loc[mask, TARGET], predictions[mask])
                       for key, mask in (("validation", val), ("test", test))}
            results["add_local_ml_prediction"] = bool(use_base)
            output = frame.loc[test, KEY + [TARGET, "unit"]].copy()
            output["forecast"] = predictions[test]
            output.to_csv(args.output / f"{resource}_test.csv", index=False)
            report["resources"][resource] = results
            print(resource, results["test"], flush=True)
    (args.output / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
