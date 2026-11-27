"""Tune on 2024, then refit and evaluate once on 2025 (original data.zip)."""
import argparse
from itertools import product
from pathlib import Path
from zipfile import ZipFile

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, root_mean_squared_error

from heat_features import CATEGORIES, NUMBERS, prepare, table


TARGET = "branch_attributed_gcal"
HISTORY = ["past_intensity", "past_heat_estimate"]
WEATHER = ["cold_share", "month_cos", "month_sin"]


def make_split(archive, year, *, through_year=None):
    """Freeze history at the start of year, optionally scoring several years."""
    cutoff = f"{year}-01-01"
    last_year = year if through_year is None else through_year
    intervals = table(archive, "heat_intervals")
    donors = intervals[intervals.end_date.le(cutoff) & intervals.is_individual_comparable
                       & intervals.meter_scope.eq("heating_only")]
    f = prepare(archive, donors.branch_id.unique()).dropna(subset=["heated_area_used"])
    f = f.sort_values(["branch_id", "start_date"]).copy()
    # Use previous cold intervals; freeze history at the start of the scoring year.
    history = (f[TARGET] / f.area_hdd.replace(0, np.nan)).where(
        f.end_date.le(cutoff) & f.hdd_per_day.ge(18) & f[TARGET].gt(0))
    f["past_intensity"] = history.groupby(f.branch_id).transform(
        lambda x: x.expanding(min_periods=2).median().shift())
    f["past_heat_estimate"] = f.past_intensity * f.area_hdd
    w = table(archive, "weather_daily").sort_values(["location_id", "date"])
    w["cold"] = w.t_mean_c.le(8).astype(int)
    w["end"] = (pd.to_datetime(w.date) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    cumulative = w.assign(count=w.groupby("location_id").cold.cumsum()).set_index(
        ["location_id", "end"])["count"]
    def counts(column):
        index = pd.MultiIndex.from_frame(f[["location_id", column]])
        return cumulative.reindex(index, fill_value=0).to_numpy()
    f["cold_share"] = (counts("end_date") - counts("start_date")) / f.duration_days
    angle = 2 * np.pi * pd.to_datetime(f.start_date).dt.month / 12
    f["month_cos"], f["month_sin"] = np.cos(angle), np.sin(angle)
    train = f[f.end_date.le(cutoff)].copy()
    test = f[f.start_date.ge(cutoff) & f.end_date.le(f"{last_year+1}-01-01")].copy()
    for col in CATEGORIES:
        dtype = pd.CategoricalDtype(categories=sorted(train[col].unique()))
        train[col], test[col] = train[col].astype(dtype), test[col].astype(dtype)
    return train, test


def columns(mode):
    return NUMBERS + CATEGORIES + ([] if mode == "base" else WEATHER) + (
        HISTORY if mode == "history" else [])


def fit(train, valid, mode, leaves, minimum, rate, rounds, tune):
    cols = columns(mode)
    model = lgb.LGBMRegressor(num_leaves=int(leaves), min_child_samples=int(minimum),
                              learning_rate=rate, n_estimators=int(rounds), verbosity=-1,
                              random_state=42, n_jobs=3, deterministic=True, force_col_wise=True)
    kwargs = {}
    if tune:
        kwargs = dict(eval_set=[(valid[cols], valid[TARGET])], eval_metric="l1",
                      callbacks=[lgb.early_stopping(45, first_metric_only=True, verbose=False)])
    model.fit(train[cols], train[TARGET], **kwargs)
    return model, np.maximum(0, model.predict(valid[cols]))


def run(archive, out):
    out.mkdir(parents=True, exist_ok=True)
    train, valid = make_split(archive, 2024)
    trials = []
    for mode, leaves, minimum, rate in product(
            ["base", "weather", "history"], [15, 31], [15, 60], [.035, .09]):
        model, pred = fit(train, valid, mode, leaves, minimum, rate, 900, True)
        trials.append(dict(mode=mode, leaves=leaves, minimum=minimum, rate=rate,
                           rounds=model.best_iteration_, mae=mean_absolute_error(valid[TARGET], pred),
                           rmse=root_mean_squared_error(valid[TARGET], pred)))
    grid = pd.DataFrame(trials).sort_values(["mae", "rmse"])
    grid.to_csv(out / "search.csv", index=False)
    print(grid.groupby("mode", sort=False).head(1).to_string(index=False))
    winner = grid.iloc[0]
    train, test = make_split(archive, 2025)
    model, pred = fit(train, test, winner["mode"], winner.leaves, winner.minimum,
                      winner.rate, winner.rounds, False)
    model.booster_.save_model(str(out / "model.txt"))
    result = test[["interval_id", "branch_id", "start_date", "end_date", TARGET]].copy()
    result["expected_gcal"] = pred
    result["excess_gcal"] = result[TARGET] - pred
    result.to_csv(out / "predictions_2025.csv", index=False)
    print("2025", len(test), "MAE", mean_absolute_error(test[TARGET], pred),
          "RMSE", root_mean_squared_error(test[TARGET], pred))
    print(result[result.interval_id.eq("INT-036389")].to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, default=Path("heat_results/lightgbm"))
    args = parser.parse_args()
    with ZipFile(args.archive) as archive:
        run(archive, args.output)
