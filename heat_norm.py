"""Weather-adjusted heat consumption for closed meter intervals."""

import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from evaluate_heat_alerts import apply_bounds, calibrate
from heat_features import CATEGORIES, table
from tune_heat import TARGET, columns, make_split


BUNDLE = Path(__file__).resolve().parent / "heat_results" / "heat_norm"
WEATHER = ["cold_hdd", "smooth_cold_hdd", "degree_days_12", "degree_days_15"]
PASSPORT = ["avg_ceiling_height_m", "build_year", "building_floors"]


def enrich(frame, weather, passport):
    """Sum daily weather over [start, end), rejecting missing dates at joins."""
    daily = weather.sort_values(["location_id", "date"]).copy()
    daily["day"] = pd.to_datetime(daily.date)
    gaps = daily.groupby("location_id").day.diff().dropna()
    if not gaps.eq(pd.Timedelta(days=1)).all() or daily.t_mean_c.isna().any():
        raise ValueError("Weather must contain consecutive daily temperatures")
    smooth = daily.groupby("location_id").t_mean_c.transform(
        lambda temps: temps.rolling(5, min_periods=1).mean())
    hdd = (18 - daily.t_mean_c).clip(lower=0)
    daily["cold_hdd"] = hdd.where(daily.t_mean_c.le(8), 0)
    daily["smooth_cold_hdd"] = hdd.where(smooth.le(8), 0)
    daily["degree_days_12"] = (12 - daily.t_mean_c).clip(lower=0)
    daily["degree_days_15"] = (15 - daily.t_mean_c).clip(lower=0)
    totals = daily.groupby("location_id")[WEATHER].cumsum()
    totals.index = pd.MultiIndex.from_arrays([daily.location_id, daily.day + pd.Timedelta(days=1)])
    first = daily.drop_duplicates("location_id")
    zeros = pd.DataFrame(0., index=pd.MultiIndex.from_arrays([first.location_id, first.day]), columns=WEATHER)
    totals = pd.concat([zeros, totals])
    def boundary(field):
        keys = pd.MultiIndex.from_arrays([frame.location_id, pd.to_datetime(frame[field])])
        result = totals.reindex(keys)
        if result.isna().any().any():
            raise ValueError(f"Missing weather at an interval boundary: {field}")
        return result.to_numpy()
    enriched = frame.copy()
    enriched[WEATHER] = boundary("end_date") - boundary("start_date")
    return enriched.join(passport.set_index("branch_id")[PASSPORT], on="branch_id", validate="many_to_one")


def periods(archive):
    train, future = make_split(archive, 2024, through_year=2025)
    all_rows = enrich(pd.concat([train, future]), table(archive, "weather_daily"), table(archive, "branches"))
    return (all_rows[all_rows.end_date.le("2024-01-01")].copy(),
            all_rows[all_rows.start_date.ge("2024-01-01") & all_rows.end_date.le("2025-01-01")].copy(),
            all_rows[all_rows.start_date.ge("2025-01-01")].copy())


def tuning_locations(frame):
    # Use a stable partition by town, with a full seasonal cycle in both sets.
    return frame.location_id.str.extract(r"(\d+)$", expand=False).astype(int).mod(2).eq(0)


def fit_reference(train):
    cold = train.hdd_per_day.ge(18) & train[TARGET].gt(0) & train.area_hdd.gt(0)
    value = (train.loc[cold, TARGET] / train.loc[cold, "area_hdd"]).median()
    if not np.isfinite(value) or value <= 0:
        raise ValueError("No positive cold-weather reference in the training history")
    return float(value)


def inputs(frame, spec, reference):
    mode = spec["mode"]
    if mode == "original":
        return frame[columns("history")], 0., 1.
    x = frame[columns("history") + WEATHER + PASSPORT].copy()
    base = frame.past_intensity.fillna(reference) * frame.heated_area_used * frame.cold_hdd
    x["weather_reference_gcal"] = base
    if mode == "raw":
        return x, 0., 1.
    scale = frame.heated_area_used * frame.duration_days / 3000 if mode == "specific" else 1.
    return x, base, scale


def cat_input(x):
    x = x.copy()
    for field in CATEGORIES:
        x[field] = x[field].astype("string").fillna("unknown").astype(str)
    return x


def fit_model(train, spec, reference, *, quantile=False):
    family = spec["family"]
    if family == "formula":
        return None
    x, base, scale = inputs(train, spec, reference)
    y = (train[TARGET] - base) / scale
    if family == "cat":
        from catboost import CatBoostRegressor
        model = CatBoostRegressor(depth=spec["depth"], learning_rate=spec["rate"],
            iterations=spec["rounds"], loss_function="Quantile:alpha=0.95" if quantile else "RMSE",
            verbose=False, allow_writing_files=False, thread_count=3, random_seed=42)
        return model.fit(cat_input(x), y, cat_features=CATEGORIES)
    model = lgb.LGBMRegressor(num_leaves=spec["leaves"], min_child_samples=spec["minimum"],
        learning_rate=spec["rate"], n_estimators=spec["rounds"], random_state=42, n_jobs=3,
        verbosity=-1, deterministic=True, force_col_wise=True,
        **({"objective": "quantile", "alpha": .95} if quantile else {}))
    return model.fit(x, y)


def predict(model, frame, spec, reference):
    x, base, scale = inputs(frame, spec, reference)
    if model is None:
        return base.to_numpy().clip(min=0)
    if spec["family"] == "cat":
        values = model.predict(cat_input(x), thread_count=3)
    else:
        values = model.predict(x, num_threads=3)
    return np.maximum(0, base + scale * values)


def scored(frame, point, upper, spec, reference):
    result = frame.set_index("interval_id").copy()
    if not result.index.is_unique:
        raise ValueError("Heat predictions require unique interval IDs")
    result["expected_gcal"] = np.asarray(predict(point, frame, spec, reference))
    result["weather_reference_gcal"] = np.asarray(
        frame.past_intensity.fillna(reference) * frame.heated_area_used * frame.cold_hdd)
    result["model_adjustment_gcal"] = result.expected_gcal - result.weather_reference_gcal
    result["raw_q95_gcal"] = np.asarray(predict(upper, frame, spec, reference))
    result["cohort"] = np.select([result.duration_days.gt(31), result.cold_share.ge(.5)],
                                 ["long", "one_month_cold"], default="one_month_other")
    return result


def fit_pair(train, calibration, spec, reference):
    point = fit_model(train, spec, reference)
    upper = fit_model(train, spec, reference, quantile=True)
    corrections, sizes = calibrate(scored(calibration, point, upper, spec, reference))
    return point, upper, corrections, sizes


def save_bundle(directory, spec, reference, point, upper, corrections, sizes):
    directory.mkdir(parents=True, exist_ok=True)
    family = spec["family"]
    for name, model in [("point", point), ("upper", upper)]:
        if family == "cat":
            model.save_model(str(directory / (name + ".cbm")))
        elif family == "lgb":
            (directory / (name + ".txt")).write_text(model.booster_.model_to_string(), encoding="utf-8")
    metadata = dict(version=1, spec=spec, reference=reference, corrections=corrections, calibration_sizes=sizes)
    (directory / "model.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def score_bundle(frame, directory=BUNDLE):
    meta = json.loads((directory / "model.json").read_text(encoding="utf-8"))
    if meta["version"] != 1:
        raise ValueError("Unsupported heat model version")
    spec = meta["spec"]
    def load(name):
        if spec["family"] == "cat":
            from catboost import CatBoostRegressor
            return CatBoostRegressor().load_model(str(directory / (name + ".cbm")))
        if spec["family"] == "lgb":
            return lgb.Booster(model_str=(directory / (name + ".txt")).read_text(encoding="utf-8"))
        return None
    return apply_bounds(scored(frame, load("point"), load("upper"), spec, meta["reference"]), meta["corrections"])
