"""Train monthly resource forecasts from the published energy v2 archives."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd


KEY = ["branch_id", "month"]
TARGET = "target_consumption"
RESOURCES = ("heat", "electricity", "water", "gas")
SEED = 42
BRANCHES = "data/synthetic/energy_v2_network"
PUBLIC = f"{BRANCHES}/heat-operations-v2-network-public.zip"
TRAINING = f"{BRANCHES}_training/training_by_resource.zip"
HEAT_KWH = 1163.0
GAS_KWH_M3 = 9.5
PASSPORT_FIELDS = ["has_vestibule", "curtain_working", "balanced", "weather_control"]


def read_public(archive, table, columns):
    with archive.open(f"{BRANCHES}/public/{table}.csv") as stream:
        return pd.read_csv(stream, usecols=columns)


def read_resource(training, catalog, resource, target=TARGET):
    columns = catalog.loc[catalog.resource.eq(resource), "field"].tolist()
    features = pd.read_csv(training.open(f"{resource}/features.csv"))
    targets = pd.read_csv(training.open(f"{resource}/targets.csv"))
    frame = features[KEY + columns].merge(targets, on=KEY, how="outer", validate="1:1", indicator=True)
    if not frame.pop("_merge").eq("both").all():
        raise ValueError(f"{resource}: features and targets have different keys")
    if not (np.isfinite(frame[target]).all() and frame[target].ge(0).all()):
        raise ValueError(f"{resource}: invalid target")
    frame["month"] = pd.to_datetime(frame.month)
    return frame.sort_values(KEY, ignore_index=True), columns


def prior_average(frame, value, exposure):
    """Running weighted average using months completed before each row."""
    grouped = frame.branch_id
    total = value.groupby(grouped, sort=False).cumsum().groupby(grouped, sort=False).shift()
    weight = exposure.groupby(grouped, sort=False).cumsum().groupby(grouped, sort=False).shift()
    return total.div(weight.where(weight.gt(0)))


def add_passports(frame, branches, passports):
    frame = frame.merge(branches, on="branch_id", validate="m:1")
    frame = pd.merge_asof(
        frame.sort_values("month"), passports.sort_values("effective_from"),
        by="branch_id", left_on="month", right_on="effective_from", direction="backward",
    )
    if not frame.month.lt(frame.effective_to).all():
        raise ValueError("Missing passport effective at start of month")
    return frame.sort_values(KEY, ignore_index=True)


def heat_reference(frame):
    detached = frame.placement_type.eq("detached")
    floor_u = np.where(frame.floor_insulated, 0.36, 0.67)
    roof_u = np.select([frame.roof_insulated.eq("yes"), detached], [0.32, 0.84], default=0.06)
    degree_days = (frame.hdd_18 - (21.5 - frame.target_temperature_c) * frame.heating_days).clip(lower=0)
    envelope = (
        (frame.wall_area_m2 - frame.window_area_m2) / frame.wall_r_m2k_w
        + frame.window_u_w_m2k * frame.window_area_m2
        + frame.total_area_m2 * (floor_u + roof_u)
        + 0.29 * frame.heated_volume_m3
        + 3.6 * frame.exterior_door_area_m2
        + 2.7 * frame.loading_gate_area_m2
    )
    duty = frame.working_hours / (24 * frame.duration_days)
    reference = envelope * 24 * degree_days / (1000 * HEAT_KWH) * (1 + 0.21 * (duty - 0.25))
    seasonal_visits = 1 + 0.12 * np.cos((frame.month_of_year - 12) * np.pi / 6)
    door = 0.033 * frame.exterior_door_area_m2 * frame.planned_door_open_minutes_day
    door = door * seasonal_visits * degree_days / HEAT_KWH
    vestibule, curtain, balanced, control = (frame[field].astype(float) for field in PASSPORT_FIELDS)
    door_factor = 1 - 0.46 * vestibule - 0.24 * curtain + 0.18 * vestibule * curtain
    loss_factor = 1 + 0.13 * (1 - control) + 0.12 * (1 - balanced)
    return (reference * loss_factor + door * door_factor).where(frame.heating_days.gt(0), 0)


def prepare_frames(training, public):
    catalog = pd.read_csv(training.open("feature_catalog.csv"))
    datasets = {resource: read_resource(training, catalog, resource) for resource in RESOURCES}
    branches = read_public(public, "branches", ["branch_id", "total_area_m2"])
    passports = read_public(
        public, "passport_history", ["branch_id", "effective_from", "effective_to", *PASSPORT_FIELDS],
    )
    passports[["effective_from", "effective_to"]] = passports[["effective_from", "effective_to"]].apply(pd.to_datetime)

    for resource in ("heat", "gas"):
        frame, columns = datasets[resource]
        frame = add_passports(frame, branches, passports)
        reference = heat_reference(frame)
        if resource == "gas":
            reference = reference * HEAT_KWH / (GAS_KWH_M3 * frame.boiler_efficiency_pct / 100)
        frame["prior_load_factor"] = prior_average(frame, frame[TARGET], reference)
        frame["physics"] = reference
        frame["adjusted"] = reference * frame.prior_load_factor.fillna(1)
        datasets[resource] = frame, columns
    heat = datasets["heat"][0]

    electricity, columns = datasets["electricity"]
    heat_input = heat[KEY + ["adjusted", "heating_days", "curtain_working"]].rename(columns={"adjusted": "heat_load"})
    electricity = electricity.merge(heat_input, on=KEY, how="left", validate="1:1")
    equipment = electricity.installed_equipment_kw * electricity.working_hours
    visits = electricity.planned_visitors * (1 + 0.12 * np.cos((electricity.month_of_year - 12) * np.pi / 6))
    fixed = (
        electricity.lighting_kw * (0.88 * electricity.working_hours
                                    + 0.16 * (24 - electricity.daylight_hours) * electricity.duration_days)
        + 0.026 * visits
        + 0.198 * electricity.curtain_power_kw.fillna(0) * electricity.working_hours
        * electricity.curtain_working * electricity.heating_days.gt(0)
        + electricity.heat_load * HEAT_KWH * electricity.heating_type.eq("electric_only")
        + electricity.cooled_area_m2 * 0.04 * electricity.cdd_22
    )
    without_electric_heat = ~electricity.heating_type.eq("electric_only") | electricity.heating_days.eq(0)
    electricity["prior_load_factor"] = prior_average(
        electricity, (electricity[TARGET] - fixed).where(without_electric_heat, 0),
        equipment.where(without_electric_heat, 0),
    ).clip(0, 1)
    electricity["physics"] = fixed + equipment * 0.535
    electricity["adjusted"] = fixed + equipment * electricity.prior_load_factor.fillna(0.535)
    datasets["electricity"] = electricity, columns

    water, _ = datasets["water"]
    visits = water.planned_visitors * (1 + 0.12 * np.cos((water.month_of_year - 12) * np.pi / 6))
    fixed = (6.9 * visits + 27 * water.employees_per_shift * water.working_days) / 1000
    cleaning = water.daily_cleaned_area_m2 * water.working_days / 1000
    water["prior_load_factor"] = prior_average(water, water[TARGET] - fixed, cleaning).clip(0.1, 0.35)
    water["physics"] = fixed + cleaning * 0.225
    water["adjusted"] = fixed + cleaning * water.prior_load_factor.fillna(0.225)
    return datasets


def metrics(actual, prediction):
    error = np.asarray(actual) - prediction
    total = actual.sum()
    variance = ((actual - actual.mean()) ** 2).sum()
    return {
        "n": len(actual),
        "mae": float(np.abs(error).mean()),
        "wape_pct": float(100 * np.abs(error).sum() / total) if total else None,
        "r2": float(1 - np.square(error).sum() / variance) if variance else None,
        "bias": float(-error.mean()),
    }


def design_matrix(frame, columns):
    matrix = frame[columns].copy()
    for column in matrix.select_dtypes(include=["object", "string"]):
        matrix[column] = matrix[column].astype("category")
    return matrix


def fit_model(matrix, target, train, validation, weight=None, parameters=None):
    params = dict(
        objective="regression_l1", n_estimators=650, learning_rate=0.04, num_leaves=31,
        min_child_samples=40, random_state=SEED, deterministic=True, force_col_wise=True,
        verbosity=-1, n_jobs=4,
    )
    if parameters:
        params.update(parameters)
    model = lgb.LGBMRegressor(**params)
    model.fit(
        matrix.loc[train], target.loc[train], eval_set=[(matrix.loc[validation], target.loc[validation])],
        sample_weight=None if weight is None else weight.loc[train],
        eval_sample_weight=None if weight is None else [weight.loc[validation]],
        callbacks=[lgb.early_stopping(50, verbose=False)],
    )
    return model


def predict_resource(booster, frame, resource, model_kind, scale_floor):
    """Predict prepared rows using the saved model and its metadata."""
    matrix = design_matrix(frame, booster.feature_name())
    prediction = booster.predict(matrix, num_threads=4)
    if model_kind == "lightgbm_residual":
        prediction = frame.adjusted.to_numpy() + frame.adjusted.clip(lower=scale_floor).to_numpy() * prediction
    elif model_kind != "lightgbm_direct":
        raise ValueError(f"Unknown model kind: {model_kind}")
    if resource in ("heat", "gas"):
        prediction = np.where(frame.physics.eq(0), 0, prediction)
    return np.maximum(0, prediction)


def train_resource(resource, frame, columns, output):
    train, validation, test = (frame.split.eq(split) for split in ("train", "validation", "test"))
    target = frame[TARGET]
    raw = design_matrix(frame, columns)
    direct = fit_model(raw, target, train, validation)
    adjusted = design_matrix(frame, columns + ["physics", "adjusted", "prior_load_factor"])
    floor = float(frame.loc[train & target.gt(0), TARGET].median() * 0.05)
    scale = frame.adjusted.clip(lower=floor)
    residual = fit_model(adjusted, (target - frame.adjusted) / scale, train, validation, scale)
    formulas = {
        "physics": frame.physics.to_numpy(),
        "physics_with_history": frame.adjusted.to_numpy(),
        "lightgbm_direct": predict_resource(direct.booster_, frame, resource, "lightgbm_direct", floor),
        "lightgbm_residual": predict_resource(residual.booster_, frame, resource, "lightgbm_residual", floor),
    }
    results = {
        name: {split: metrics(target[mask], values[mask]) for split, mask in
               (("validation", validation), ("test", test))}
        for name, values in formulas.items()
    }
    selected = min(("lightgbm_direct", "lightgbm_residual"), key=lambda name: results[name]["validation"]["mae"])
    best_formula = min(("physics", "physics_with_history"), key=lambda name: results[name]["validation"]["mae"])
    model = direct if selected == "lightgbm_direct" else residual
    model_path = output / f"{resource}.txt"
    model.booster_.save_model(model_path)
    reloaded = lgb.Booster(model_file=str(model_path))
    replay = predict_resource(reloaded, frame.loc[test], resource, selected, floor)
    np.testing.assert_allclose(replay, formulas[selected][test])
    forecast = frame.loc[test, KEY + ["unit", TARGET]].rename(columns={TARGET: "actual"})
    forecast["forecast"] = formulas[selected][test]
    forecast["formula_forecast"] = formulas[best_formula][test]
    forecast.to_csv(output / f"{resource}_test.csv", index=False)
    return {
        "unit": str(frame.unit.iloc[0]), "selected_lightgbm": selected, "best_formula": best_formula,
        "features": model.feature_name_, "scale_floor": floor, "best_iteration": model.best_iteration_,
        "model_file": model_path.name, "metrics": results, "reload_verified": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--ref", default="origin/denis")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    ref = subprocess.check_output(
        ["git", "-C", str(args.repo), "rev-parse", "--verify", f"{args.ref}^{{commit}}"], text=True,
    ).strip()
    training_bytes, public_bytes = (
        subprocess.check_output(["git", "-C", str(args.repo), "show", f"{ref}:{path}"])
        for path in (TRAINING, PUBLIC)
    )
    with ZipFile(BytesIO(training_bytes)) as training, ZipFile(BytesIO(public_bytes)) as public:
        source = json.loads(training.read("manifest.json"))
        if source["public_source_sha256"] != sha256(public_bytes).hexdigest():
            raise ValueError("Training and public archives have different provenance")
        data = prepare_frames(training, public)
        dataset_seed = json.loads(public.read("manifest.json"))["seed"]
    args.output.mkdir(parents=True, exist_ok=True)
    report = {
        "git_commit": ref, "training_sha256": sha256(training_bytes).hexdigest(),
        "public_sha256": source["public_source_sha256"], "source_schema": source["source_schema"],
        "dataset_seed": dataset_seed, "model_seed": SEED, "synthetic": True,
        "python_packages": {"numpy": np.__version__, "pandas": pd.__version__, "lightgbm": lgb.__version__},
        "weather": "realized synthetic weather for target month",
        "history": "rolling one-month forecast with preceding months closed",
        "last_train_month": source["last_train_month"],
        "last_validation_month": source["last_validation_month"],
        "resources": {},
    }
    for resource, (frame, columns) in data.items():
        result = train_resource(resource, frame, columns, args.output)
        report["resources"][resource] = result
        selected = result["selected_lightgbm"]
        print(resource, selected, result["metrics"][selected]["test"], flush=True)
    (args.output / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
