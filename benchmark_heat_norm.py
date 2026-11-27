"""Select a heat norm on 2024 and compare the locked model on two 2025 populations."""

import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from evaluate_heat_alerts import MEMBER_ROOT, PREVIOUS, apply_bounds, evaluate_archive
from heat_norm import (BUNDLE, fit_model, fit_pair, fit_reference, periods, predict, save_bundle,
                       scored, tuning_locations)
from tune_heat import TARGET


def candidates():
    old = pd.read_csv(PREVIOUS / "search.csv").iloc[0]
    yield dict(family="lgb", mode="original", leaves=int(old.leaves), minimum=int(old.minimum),
               rate=float(old.rate), rounds=int(old.rounds))
    yield dict(family="formula", mode="residual")
    for mode in ("raw", "residual", "specific"):
        for leaves, minimum, rate, rounds in [(15, 35, .05, 350), (31, 15, .035, 490), (31, 45, .06, 300)]:
            yield dict(family="lgb", mode=mode, leaves=leaves, minimum=minimum, rate=rate, rounds=rounds)
    for mode in ("residual", "specific"):
        for depth, rate, rounds in [(4, .06, 350), (6, .05, 500)]:
            yield dict(family="cat", mode=mode, depth=depth, rate=rate, rounds=rounds)


def metrics(actual, predicted):
    error = np.asarray(predicted) - np.asarray(actual)
    return dict(n=len(error), mae_gcal=float(np.abs(error).mean()),
                rmse_gcal=float(np.sqrt((error ** 2).mean())), bias_gcal=float(error.mean()),
                wape_pct=float(100 * np.abs(error).sum() / actual.sum()) if actual.sum() else None)


def describe(frame, archive):
    result = evaluate_archive(archive, frame, with_stress=True)
    normals = result["normal_intervals"]
    stress = result["controlled_overheating"]
    summary = dict(overall=metrics(frame[TARGET], frame.expected_gcal), slices={},
        normal_alert_pct=normals["all"]["rates"]["q95_cal95"]["per_100"],
        stress={}, scenarios=result["scenarios"])
    for cohort, rows in frame.groupby("cohort"):
        summary["slices"][cohort] = dict(**metrics(rows[TARGET], rows.expected_gcal),
            normal_alert_pct=normals[cohort]["rates"]["q95_cal95"]["per_100"])
    for pct, info in stress["levels"].items():
        summary["stress"][pct] = dict(
            mae_rub=info["mae_excess_rub"], priced=info["priced_intervals"],
            groups={k: {"n": v["cases"], **v["methods"]["q95_cal95"]}
                    for k, v in info["detection_by_duration"].items()})
    return summary


def run(demo_path, holdout_path, output):
    with ZipFile(demo_path) as demo, ZipFile(holdout_path) as holdout:
        reports = [json.loads(a.read(MEMBER_ROOT + "validation_report.json")) for a in (demo, holdout)]
        crcs = [a.getinfo(MEMBER_ROOT + "public/heat_intervals.csv").CRC for a in (demo, holdout)]
        if (not all(r["passed"] for r in reports) or reports[0]["seed"] == reports[1]["seed"]
                or crcs[0] == crcs[1]):
            raise ValueError("Use validated archives with distinct seeds and heat measurements")
        train, year, test = periods(demo)
        tuning = tuning_locations(year)
        valid, calibration = year[tuning], year[~tuning]
        reference = fit_reference(train)
        grid = list(candidates())
        trials = []
        for i, spec in enumerate(grid):
            point = fit_model(train, spec, reference)
            result = metrics(valid[TARGET], predict(point, valid, spec, reference))
            trials.append(dict(candidate=i, **spec, **result))
            print(i, spec["family"], spec["mode"], round(result["mae_gcal"], 5), flush=True)
        search = pd.DataFrame(trials).sort_values(["mae_gcal", "rmse_gcal", "candidate"])
        selected = grid[int(search.iloc[0].candidate)]
        output.mkdir(parents=True, exist_ok=True)
        search.to_csv(output / "search.csv", index=False, lineterminator="\n")
        _, _, transfer = periods(holdout)
        report = dict(is_synthetic=True, seeds=[r["seed"] for r in reports],
            intervals_crc32=crcs, training_archive_sha256=hashlib.sha256(demo_path.read_bytes()).hexdigest(),
            versions={k: version(k) for k in ["catboost", "lightgbm", "numpy", "pandas", "scikit-learn"]},
            train_2023=len(train), tuning_2024=len(valid), calibration_2024=len(calibration),
            tuning_locations=valid.location_id.nunique(), calibration_locations=calibration.location_id.nunique(),
            selection="Lowest 2024 tuning MAE, then RMSE", selected=selected, models={})
        for label, spec, cal in [("previous", grid[0], year), ("selected", selected, calibration)]:
            point, upper, corrections, sizes = fit_pair(train, cal, spec, reference)
            report["models"][label] = {}
            for population, rows, archive in [("demo", test, demo), ("holdout", transfer, holdout)]:
                frame = apply_bounds(scored(rows, point, upper, spec, reference), corrections)
                report["models"][label][population] = describe(frame, archive)
            if label == "selected":
                save_bundle(output, spec, reference, point, upper, corrections, sizes)
        (output / "benchmark.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("demo", type=Path)
    parser.add_argument("holdout", type=Path)
    parser.add_argument("--output", type=Path, default=BUNDLE.parent / "heat_norm_trial")
    args = parser.parse_args()
    run(args.demo, args.holdout, args.output)
