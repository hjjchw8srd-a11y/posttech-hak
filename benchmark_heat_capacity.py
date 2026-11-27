"""Time a closed-month batch at network scale using replicated, valid public profiles."""

import argparse
import json
import os
import platform
import time
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from heat_features import table
from heat_norm import BUNDLE, PASSPORT, WEATHER, enrich, periods, score_bundle


def measure(archive_path, count):
    if count < 1:
        raise ValueError("The branch count must be positive")
    with ZipFile(archive_path) as archive:
        _, _, future = periods(archive)
        weather = table(archive, "weather_daily")
    originals = future[future.start_date.eq("2025-12-01") & future.end_date.eq("2026-01-01")].copy()
    expected = score_bundle(originals)[["expected_gcal", "q95_cal95"]].to_numpy()
    take = np.arange(count) % len(originals)
    sample = originals.iloc[take].reset_index(drop=True)
    sample["branch_id"] = [f"BENCH-{i}" for i in range(count)]
    sample["interval_id"] = sample.branch_id + "-2025-12"
    passports = sample[["branch_id", *PASSPORT]]
    intervals = sample.drop(columns=WEATHER + PASSPORT)
    timings = []
    for _ in range(3):
        start = time.perf_counter()
        prepared = enrich(intervals, weather, passports)
        midpoint = time.perf_counter()
        values = score_bundle(prepared)[["expected_gcal", "q95_cal95"]].to_numpy()
        end = time.perf_counter()
        # Different batching can introduce tiny differences in floating point reductions.
        np.testing.assert_allclose(values, expected[take], rtol=0, atol=1e-9)
        timings.append(dict(weather_s=midpoint-start, load_and_score_s=end-midpoint, total_s=end-start))
    return dict(is_synthetic=True, branch_rows=count, seed_profiles=len(originals), month="2025-12",
        python=platform.python_version(), os=platform.system(), cpu=platform.processor(),
        logical_cpus=os.cpu_count(), trials=timings, median_total_s=float(np.median([r["total_s"] for r in timings])),
        scope="Replicated measured profiles with precomputed history. Weather join, model loading, "
              "point and calibrated bound. Excludes import, history construction, site and I/O export.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--branches", type=int, default=30000)
    parser.add_argument("--output", type=Path, default=BUNDLE / "capacity.json")
    args = parser.parse_args()
    report = measure(args.archive, args.branches)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["median_total_s"])
