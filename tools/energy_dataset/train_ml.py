"""Monthly ML forecasts. Run with python -m tools.energy_dataset.train_ml."""
import argparse
import json
import subprocess
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd

from .train_resources_v2 import KEY, TARGET, RESOURCES, TRAINING, design_matrix, fit_model, metrics, read_resource
from tools.energy_dataset_v2.gas_personnel import PERSONNEL_TARGET, ROLES
from tools.energy_dataset_v2.split_training import COMMON, EXTRA, HISTORY, STATIC, WEATHER


def planned_payroll(frame):
    salaries = []
    for role in ROLES:
        hours = frame[f'planned_paid_hours_{role}']
        fallback = frame[f'planned_headcount_{role}'] * frame.working_days * 5
        salaries.append(hours.fillna(fallback) * frame[f'planned_rate_rub_per_hour_{role}'])
    return sum(salaries)


def history_features(frame, resource, alpha=.001, target=TARGET):
    """Online ridge regression per branch. Predict each month before updating."""
    frame = frame.sort_values(KEY).reset_index(drop=True).copy()
    cols = {
        "heat": ["hdd_18", "heating_days", "working_hours"],
        "gas": ["hdd_18", "heating_days", "working_hours"],
        "electricity": ["working_hours", "hdd_18", "heating_days", "cdd_22", "daylight_hours"],
        "water": ["working_days", "planned_visitors", "season"],
        "personnel": ["planned_payroll", "working_days", "season"],
    }[resource]
    frame["season"] = np.cos(2 * np.pi * frame.month_of_year / 12)
    scale = {"hdd_18": 500, "heating_days": 30, "working_hours": 200, "working_days": 25,
             "cdd_22": 50, "daylight_hours": 12, "planned_visitors": 3000, "season": 1,
             "planned_payroll": 300_000}
    if resource == "personnel":
        frame["planned_payroll"] = planned_payroll(frame)
    x = np.column_stack([np.ones(len(frame)), frame[cols].to_numpy() / [scale[c] for c in cols]])
    if "heating_days" in cols:
        active = frame.heating_days.gt(0).to_numpy()
        x = np.column_stack([x, active, active * frame.hdd_18 / 500])
        if resource in ("heat", "gas"):
            x = np.column_stack([np.ones(len(frame)), active * frame.hdd_18 / 500, frame.heating_days / 30])
    size = x.shape[1]
    y = frame[target].to_numpy(dtype=float)
    forecast = np.full(len(frame), np.nan)
    for indices in frame.groupby("branch_id", sort=False).indices.values():
        inverse = np.eye(size) / alpha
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
    prior = frame[KEY + [target]].copy()
    prior["month"] += pd.DateOffset(years=1)
    return frame.merge(prior.rename(columns={target: "year_ago"}), on=KEY, how="left", validate="1:1")


def ridge_forecast(frame, resource):
    fallback = (frame.planned_payroll if resource == "personnel"
                else frame.previous_month_consumption.fillna(frame.prior_consumption_mean).fillna(0))
    return frame.local_ml.fillna(fallback).clip(lower=0)


def predict_saved(frame, resource, directory):
    """Frame contains dated catalog inputs, closed targets and NaN for forecast months."""
    info = json.loads((directory / "metrics.json").read_text())["resources"][resource]
    frame = history_features(frame, resource, info.get("ridge_alpha", .001), info.get("target", TARGET))
    if "selected" in info:
        model = info["selected"]
        if model == "ridge":
            return frame[KEY].assign(forecast=ridge_forecast(frame, resource))
        if model == "hist_gradient_boosting":
            import joblib
            pipeline = joblib.load(directory / f"{resource}.joblib")
            prediction = pipeline.predict(frame[info["model_columns"]])
            return frame[KEY].assign(forecast=prediction.clip(min=0))
        if model in ("previous_month", "seasonal_naive", "planned_payroll"):
            return frame[KEY].assign(forecast=baselines(frame, resource)[model])
    booster = lgb.Booster(model_str=(directory / f"{resource}.txt").read_text(encoding="utf-8"))
    values = booster.predict(design_matrix(frame, booster.feature_name()), num_threads=4)
    if info["add_local_ml_prediction"]:
        base = ridge_forecast(frame, resource) if "selected" in info else frame.local_ml.fillna(0).clip(lower=0)
        values += base.to_numpy()
    return frame[KEY].assign(forecast=values.clip(min=0))


def baselines(frame, resource):
    fallback = (frame.planned_payroll if resource == "personnel" else frame.prior_consumption_mean.fillna(0))
    previous = frame.previous_month_consumption.fillna(fallback)
    forecasts = {"previous_month": previous, "seasonal_naive": frame.year_ago.fillna(previous)}
    if resource == "personnel":
        forecasts["planned_payroll"] = frame.planned_payroll
    return forecasts


def validation_scores(frame, forecasts, target, mask):
    return {name: metrics(frame.loc[mask, target], np.asarray(values)[mask])
            for name, values in forecasts.items()}


def metric_key(result):
    return result["wape_pct"] if result["wape_pct"] is not None else float("inf"), result["mae"]


def model_candidates(frame, resource, columns, target, train, validation, parameters=None):
    matrix = design_matrix(frame, columns)
    for field in matrix.select_dtypes(include="category"):
        matrix[field] = matrix[field].cat.set_categories(matrix.loc[train, field].cat.remove_unused_categories().cat.categories)
    ridge = ridge_forecast(frame, resource)
    direct = fit_model(matrix, frame[target], train, validation, parameters=parameters)
    correction = fit_model(matrix, frame[target] - ridge, train, validation, parameters=parameters)
    return ({"lightgbm": direct, "ridge_lightgbm": correction},
            {**baselines(frame, resource), "ridge": ridge,
             "lightgbm": direct.predict(matrix).clip(min=0),
             "ridge_lightgbm": (ridge + correction.predict(matrix)).clip(lower=0)})


def train_extended(frame, resource, columns, target, archive, output):
    train, val, test = (frame.split.eq(split) for split in ("train", "validation", "test"))
    alpha = .001
    prepared = history_features(frame, resource, alpha, target)
    extra = ["season", "year_ago", "local_ml"] + (["planned_payroll"] if resource == "personnel" else [])
    model_columns = columns + extra
    models, forecasts = model_candidates(prepared, resource, model_columns, target, train, val)
    default_forecasts = forecasts.copy()
    scores = validation_scores(prepared, forecasts, target, val)
    baseline_names = list(baselines(prepared, resource))
    experiments = [{"ridge_alpha": alpha, "lightgbm_parameters": {}, "validation": scores}]
    selected = min(scores, key=lambda name: metric_key(scores[name]))
    threshold = 8 if resource == "gas" else 10
    if selected in baseline_names or metric_key(scores[selected])[0] > threshold:
        alphas = [.01, .1, 1., 10.]
        early_val = val & frame.month.lt("2024-10-01")
        late_val = val & ~early_val
        ridge_runs = [history_features(frame, resource, setting, target) for setting in alphas]
        ridge_scores = [metrics(run.loc[val, target], ridge_forecast(run, resource)[val]) for run in ridge_runs]
        experiments.extend({"ridge_alpha": setting, "validation": {"ridge": score}}
                           for setting, score in zip(alphas, ridge_scores, strict=True))
        best_alpha = min(range(len(alphas)), key=lambda i: metric_key(ridge_scores[i]))
        config_frame = ridge_runs[best_alpha]
        for parameters in ({}, {"num_leaves": 12, "min_child_samples": 90, "reg_lambda": 2.0},
                           {"num_leaves": 48, "min_child_samples": 50, "learning_rate": .025, "reg_lambda": 1.0},
                           {"num_leaves": 23, "min_child_samples": 220, "learning_rate": .06, "reg_lambda": 4.0}):
            _, first = model_candidates(config_frame, resource, model_columns, target, train, early_val, parameters)
            _, second = model_candidates(config_frame, resource, model_columns, target, train | early_val, late_val, parameters)
            rolling = {name: np.where(early_val, first[name], second[name]) for name in first}
            rolling_scores = validation_scores(config_frame, rolling, target, val)
            candidates, predictions = model_candidates(config_frame, resource, model_columns, target, train, val, parameters)
            candidate_scores = validation_scores(config_frame, predictions, target, val)
            experiments.append({"ridge_alpha": alphas[best_alpha], "lightgbm_parameters": parameters,
                                "validation": candidate_scores, "expanding_window_validation": rolling_scores})
            winner = min(candidate_scores, key=lambda name: metric_key(candidate_scores[name]))
            if metric_key(candidate_scores[winner]) < metric_key(scores[selected]):
                selected, models, forecasts, scores = winner, candidates, predictions, candidate_scores
                alpha, prepared = alphas[best_alpha], config_frame
    histogram = None
    if selected in baseline_names or metric_key(scores[selected])[0] > threshold:
        from sklearn.compose import ColumnTransformer
        from sklearn.ensemble import HistGradientBoostingRegressor
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import OrdinalEncoder
        design = design_matrix(prepared, model_columns)
        categories = design.select_dtypes(include="category").columns.tolist()
        preprocess = ColumnTransformer([("categorical", OrdinalEncoder(handle_unknown="use_encoded_value",
                                                                     unknown_value=np.nan), categories)],
                                       remainder="passthrough")
        histogram = make_pipeline(preprocess, HistGradientBoostingRegressor(
            loss="absolute_error", max_iter=180, max_leaf_nodes=23, random_state=42, early_stopping=False))
        histogram.fit(prepared.loc[train, model_columns], prepared.loc[train, target])
        prediction = histogram.predict(prepared[model_columns]).clip(min=0)
        score = metrics(prepared.loc[val, target], prediction[val])
        experiments.append({"alternative": "hist_gradient_boosting", "validation": score})
        forecasts["hist_gradient_boosting"] = prediction
        scores["hist_gradient_boosting"] = score
        if metric_key(score) < metric_key(scores[selected]):
            selected = "hist_gradient_boosting"

    ablation = {}
    if resource == "gas":
        weather = pd.read_csv(archive.open("diagnostics/gas_realized_weather.csv"), parse_dates=["month"])
        realized = frame.drop(columns=WEATHER["gas"]).merge(weather, on=KEY, validate="1:1")
        realized = history_features(realized, resource, .001, target)
        original = history_features(frame, resource, .001, target)
        base_columns = COMMON + STATIC["gas"].split() + WEATHER["gas"] + EXTRA["gas"] + HISTORY + extra
        for mode, data, fields in (("available_weather_old_features", original, base_columns),
                                   ("realized_weather_old_features", realized, base_columns),
                                   ("realized_weather_expanded_features", realized, model_columns)):
            _, predictions = model_candidates(data, resource, fields, target, train, val)
            ablation[mode] = {"validation": validation_scores(data, predictions, target, val),
                              "test": validation_scores(data, predictions, target, test)}
        ablation["available_weather_expanded_features"] = {
            "validation": validation_scores(original, default_forecasts, target, val),
            "test": validation_scores(original, default_forecasts, target, test)}

    if selected in models:
        models[selected].booster_.save_model(output / f"{resource}.txt")
    if selected == "hist_gradient_boosting":
        import joblib
        joblib.dump(histogram, output / f"{resource}.joblib")
    prediction = np.asarray(forecasts[selected])
    values = prepared.loc[test, KEY + [target, "unit"]].assign(forecast=prediction[test])
    values.to_csv(output / f"{resource}_test.csv", index=False)
    slices = {"cold_start": prepared.history_observation_count.eq(0)}
    if resource == "gas":
        slices.update(heating_month=prepared.heating_days.gt(0), zero_actual=prepared[target].eq(0))
    else:
        slices.update(small_ops=prepared.planned_headcount.le(5), larger_ops=prepared.planned_headcount.gt(5),
                      seasonal_hiring=prepared.seasonal_headcount.gt(0))
    slice_metrics = {
        name: metrics(prepared.loc[test & mask, target], prediction[test & mask])
        for name, mask in slices.items() if (test & mask).any()
    }
    return {"target": target, "ridge_alpha": alpha, "selected": selected, "model_columns": model_columns,
            "add_local_ml_prediction": selected == "ridge_lightgbm", "validation": scores[selected],
            "test": metrics(prepared.loc[test, target], prediction[test]), "test_slices": slice_metrics,
            "test_all": validation_scores(prepared, forecasts, target, test),
            "validation_all": scores, "experiments": experiments, "ablation": ablation}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path("."))
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--ref", default="ac7a1e7")
    source.add_argument("--training-zip", type=Path)
    parser.add_argument("--resources", nargs="+", choices=(*RESOURCES, "personnel"))
    parser.add_argument("--output", type=Path, default=Path("data/synthetic/energy_v2_network_training/forecast_ml"))
    args = parser.parse_args()
    data = (args.training_zip.read_bytes() if args.training_zip else
            subprocess.check_output(["git", "-C", str(args.repo), "show", f"{args.ref}:{TRAINING}"]))
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"ref": None if args.training_zip else args.ref, "training_sha256": sha256(data).hexdigest(),
              "seed": 42, "synthetic": True, "weather": "realized synthetic monthly weather",
              "mode": "one month ahead with closed previous months", "resources": {}}
    with ZipFile(BytesIO(data)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        extended = manifest["schema_version"] == "resource-training-2"
        resources = args.resources or list(manifest["resources"])
        if set(resources) - set(manifest["resources"]):
            parser.error("Requested resource is absent from the training archive")
        if extended:
            report["weather"] = "gas: climate normals and previous month-end observation; diagnostics: realized weather"
        report["public_sha256"] = manifest["public_source_sha256"]
        catalog = pd.read_csv(archive.open("feature_catalog.csv"))
        for resource in resources:
            target = manifest["resources"][resource].get("target", TARGET)
            frame, columns = read_resource(archive, catalog, resource, target)
            if extended and resource in ("gas", "personnel"):
                results = train_extended(frame, resource, columns, target, archive, args.output)
                report["resources"][resource] = results
                print(resource, results["selected"], results["test"], flush=True)
                continue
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
