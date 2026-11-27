"""Build a heat feature table and benchmark models. Input: original data.zip."""
import argparse
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.neighbors import NearestNeighbors
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


CATEGORIES = ["placement_type", "wall_material", "insulation_level", "window_type"]
NUMBERS = ["heated_area_used", "duration_days", "hdd_18", "area_hdd", "hdd_per_day"]


def table(archive, name):
    with archive.open(f"data/synthetic/energy_v1/public/{name}.csv") as stream:
        return pd.read_csv(stream)


def prepare(archive, donor_ids):
    branches = table(archive, "branches")
    for column in CATEGORIES + ["object_type"]:
        branches[column] = branches[column].fillna("unknown")
    area = branches.heated_area_m2.copy()
    source = pd.Series(np.where(area.notna(), "observed", "unavailable"), index=area.index)
    donors = branches[branches.branch_id.isin(donor_ids) & area.notna()
                      & branches.total_area_m2.gt(0)]
    for placement, pool in donors.groupby("placement_type"):
        if placement == "unknown" or len(pool) < 5:
            continue
        targets = branches[(branches.placement_type == placement) & area.isna()
                           & branches.total_area_m2.gt(0)]
        if targets.empty:
            continue
        transform = ColumnTransformer([
            ("area", StandardScaler(), ["total_area_m2"]),
            ("type", OneHotEncoder(handle_unknown="ignore"), ["object_type"]),
        ])
        search = NearestNeighbors(n_neighbors=5).fit(transform.fit_transform(pool))
        indices = search.kneighbors(transform.transform(targets), return_distance=False)
        ratios = (pool.heated_area_m2 / pool.total_area_m2).to_numpy()
        area.loc[targets.index] = targets.total_area_m2 * np.median(ratios[indices], axis=1)
        source.loc[targets.index] = "knn"
    branches["heated_area_used"] = area
    branches["area_source"] = source
    intervals = table(archive, "heat_intervals")
    selected = intervals[intervals.is_individual_comparable & intervals.meter_scope.eq("heating_only")]
    frame = selected.merge(branches[["branch_id", "heated_area_used", "area_source", *CATEGORIES]],
                           on="branch_id", validate="many_to_one")
    frame["area_hdd"] = frame.heated_area_used * frame.hdd_18
    frame["hdd_per_day"] = frame.hdd_18 / frame.duration_days
    return frame


def benchmark(archive, cutoff, end, output):
    intervals = table(archive, "heat_intervals")
    previous = intervals[intervals.end_date.le(cutoff) & intervals.is_individual_comparable
                         & intervals.meter_scope.eq("heating_only")]
    frame = prepare(archive, previous.branch_id.unique())
    train = frame[frame.end_date.le(cutoff) & frame.heated_area_used.notna()]
    test = frame[frame.start_date.ge(cutoff) & frame.end_date.le(end)
                 & frame.heated_area_used.notna()].copy()
    target = "branch_attributed_gcal"
    # Median heat intensity for each placement, estimated during heating periods.
    active = train[train.hdd_per_day.ge(8) & train[target].gt(0)].copy()
    active["intensity"] = active[target] / active.area_hdd
    rates = active.groupby("placement_type").intensity.median()
    test["peer_median"] = test.area_hdd * test.placement_type.map(rates).fillna(active.intensity.median())
    preprocess = ColumnTransformer([
        ("numeric", StandardScaler(), NUMBERS),
        ("categories", OneHotEncoder(handle_unknown="ignore"), CATEGORIES),
    ])
    ridge = make_pipeline(preprocess, Ridge(alpha=1, solver="lsqr"))
    ridge.fit(train[NUMBERS + CATEGORIES], train[target])
    test["ridge"] = ridge.predict(test[NUMBERS + CATEGORIES]).clip(min=0)
    year = cutoff[:4]
    test[["interval_id", "branch_id", "start_date", "end_date", "area_source",
          target, "peer_median", "ridge"]].to_csv(output / f"predictions_{year}.csv", index=False)
    if year == "2025":
        frame[["interval_id", "branch_id", "start_date", "end_date", "area_source",
               *NUMBERS, *CATEGORIES, target]].to_csv(output / "features.csv", index=False)
    for name in ["peer_median", "ridge"]:
        print(year, name, "train", len(train), "test", len(test),
              "MAE", round(mean_absolute_error(test[target], test[name]), 3),
              "RMSE", round(root_mean_squared_error(test[target], test[name]), 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, default=Path("heat_results"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.archive) as dataset:
        benchmark(dataset, "2024-01-01", "2025-01-01", args.output)
        benchmark(dataset, "2025-01-01", "2026-01-01", args.output)
