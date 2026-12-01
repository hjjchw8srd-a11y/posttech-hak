"""Prepare, predict and evaluate a sealed month of the public synthetic release."""

import argparse
import csv
import json
import shutil
from collections import Counter
from decimal import Decimal
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid5
from zipfile import ZipFile

import numpy as np
import pandas as pd
from app.domain.common import MonthlyReceiptRecord, RoleCode
from app.seed.dataset import (
    PUBLIC_NAME,
    SOURCE_NAME,
    csv_rows,
    initialize,
    month_boundary,
)
from app.services.auth import internal_user_scope
from app.storage.dataset_base import DATASET_ARCHIVE_NAME, DatasetBase
from app.storage.json_uow import JsonUnitOfWork

from tools.energy_dataset_v2.simulate import CLIMATES
from tools.energy_dataset_v2.split_training import HISTORY, KEY

from .forecast_next_month import model_directory
from .receipt_examples import EXAMPLES, RESOURCES, latest_full_month
from .train_ml import TARGET, predict_saved

PILOT_BRANCH, PILOT_RESOURCE = EXAMPLES[0]
DEFAULT_SOURCE = Path("data/synthetic")


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_weather(source: Path, cutoff: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    with ZipFile(source) as archive:
        locations = pd.DataFrame(csv_rows(archive, "locations"))
        branches = pd.DataFrame(csv_rows(archive, "branches"))[["branch_id", "location_id"]]
        weather = pd.DataFrame(csv_rows(archive, "weather_daily"))
    weather["month"] = pd.to_datetime(weather["date"]).dt.to_period("M").dt.to_timestamp()
    historical = weather.loc[weather.month.lt(cutoff)].copy()
    historical["heating_days"] = historical.is_heating_day.str.lower().isin(("true", "1")).astype(int)
    historical = historical.groupby(["location_id", "month"], as_index=False).heating_days.sum()
    historical = branches.merge(historical, on="location_id").drop(columns="location_id")

    # Target weather comes from the generator's fixed location normals and calendar.
    # Restrict the input to location definitions and dates, both known at the cutoff.
    days = pd.DataFrame({"date": pd.date_range(cutoff, periods=cutoff.days_in_month)})
    calendar = locations[["location_id", "climate_profile"]].merge(days, how="cross")
    mean = calendar.climate_profile.map({key: value[0] for key, value in CLIMATES.items()})
    amplitude = calendar.climate_profile.map({key: value[1] for key, value in CLIMATES.items()})
    calendar["avg_temp_c"] = mean - amplitude * np.cos(
        2 * np.pi * (calendar.date.dt.dayofyear - 19) / 365.25
    )
    calendar["hdd_18"] = (18 - calendar.avg_temp_c).clip(lower=0)
    calendar["cdd_22"] = (calendar.avg_temp_c - 22).clip(lower=0)
    calendar["heating_days"] = calendar.groupby("location_id").avg_temp_c.transform(
        lambda values: values.rolling(5, min_periods=1).mean(),
    ).lt(10).astype(int)
    normals = calendar.groupby("location_id", as_index=False).agg(
        avg_temp_c=("avg_temp_c", "mean"), t_min_c=("avg_temp_c", "min"),
        t_max_c=("avg_temp_c", "max"), hdd_18=("hdd_18", "sum"),
        cdd_22=("cdd_22", "sum"), heating_days=("heating_days", "sum"),
    )
    normals["t_min_c"] -= 4
    normals["t_max_c"] += 4
    return historical, branches.merge(normals, on="location_id").drop(columns="location_id")


def release_facts(rows: list[dict[str, str]], resource: str) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    facts = frame.loc[frame.resource.eq(resource), ["branch_id", "start_date", "quantity"]].rename(
        columns={"start_date": "month", "quantity": TARGET},
    ).copy()
    facts["month"] = pd.to_datetime(facts.month)
    facts[TARGET] = pd.to_numeric(facts[TARGET])
    return facts


def model_input(
    resource: str, features: pd.DataFrame, history: pd.DataFrame, cutoff: pd.Timestamp,
    historical_heat: pd.DataFrame, weather_normals: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    features = features.loc[features.month.le(cutoff)].drop(columns=HISTORY)
    target_inputs = features.loc[features.month.eq(cutoff)].copy()
    candidates = len(target_inputs)
    if resource in ("heat", "electricity"):
        columns = ["avg_temp_c", "t_min_c", "t_max_c", "hdd_18", "heating_days"]
        if resource == "electricity":
            columns = ["hdd_18", "cdd_22", "heating_days"]
            features = features.merge(historical_heat, on=KEY, how="left", validate="1:1")
        target_inputs = target_inputs.drop(columns=columns, errors="ignore").merge(
            weather_normals[["branch_id", *columns]], on="branch_id", validate="1:1",
        )
    features = pd.concat([features.loc[features.month.lt(cutoff)], target_inputs], ignore_index=True)
    if not history.month.lt(cutoff).all() or TARGET in features:
        raise ValueError("Вход модели содержит данные, недоступные к началу месяца.")
    joined = features.merge(history, on=KEY, how="left", validate="1:1")
    # The normal application requires at least 12 consecutive closed months.
    previous_year = joined.loc[joined.month.between(cutoff - pd.DateOffset(months=12), cutoff, inclusive="left")]
    counts = previous_year.groupby("branch_id")[TARGET].count()
    eligible = set(counts.loc[counts.eq(12)].index) & set(target_inputs.branch_id)
    joined = joined.loc[joined.branch_id.isin(eligible)].sort_values(KEY, ignore_index=True)
    values = joined[TARGET]
    grouped = joined.branch_id
    finite = values.notna().astype(int)
    count = finite.groupby(grouped).cumsum() - finite
    sums = values.fillna(0).groupby(grouped).cumsum() - values.fillna(0)
    joined[HISTORY[0]] = count
    joined[HISTORY[1]] = sums.div(count.where(count.gt(0)))
    joined[HISTORY[2]] = values.groupby(grouped).shift()
    if joined.loc[joined.month.eq(cutoff), TARGET].notna().any():
        raise ValueError("Факт целевого месяца попал во вход модели.")
    return joined, features, candidates


def freeze_predictions(
    source: Path, history_rows: list[dict[str, str]], cutoff: pd.Timestamp, features_dir: Path,
) -> tuple[dict, dict[str, pd.DataFrame], dict]:
    historical_heat, weather_normals = read_weather(source, cutoff)
    frozen: dict[str, dict[str, str]] = {}
    predictions: dict[str, pd.DataFrame] = {}
    model_versions = {}
    for resource in RESOURCES:
        directory = model_directory(resource)
        with ZipFile(directory.parent / "training_by_resource.zip") as archive:
            features = pd.read_csv(archive.open(f"{resource}/features.csv"), parse_dates=["month"])
        frame, live_features, candidates = model_input(
            resource, features, release_facts(history_rows, resource),
            cutoff, historical_heat, weather_normals,
        )
        computed = predict_saved(frame, resource, directory)
        predicted = computed.loc[computed.month.eq(cutoff), ["branch_id", "forecast"]]
        predicted = predicted.loc[np.isfinite(predicted.forecast)]
        for row in predicted.itertuples(index=False):
            frozen.setdefault(row.branch_id, {})[resource] = f"{row.forecast:.6f}"
        predictions[resource] = predicted
        model_versions[resource] = {
            "candidates": candidates,
            "history_ready": int(frame.loc[frame.month.eq(cutoff), "branch_id"].nunique()),
            "weather": {
                "heat": "synthetic_calendar_normal",
                "electricity": "synthetic_calendar_normal_and_daylight",
                "gas": "synthetic_normal_and_previous_month",
                "water": "no_weather_features",
            }[resource],
            "model_files_sha256": {
                path.name: sha256_file(path)
                for path in (directory / "metrics.json", directory / f"{resource}.txt",
                             directory / f"{resource}.joblib") if path.is_file()
            },
        }
        # Expose only catalog inputs for the selected OPS; the application supplies actual history.
        branch_codes = {branch for branch, _ in EXAMPLES}
        live_features = live_features.loc[live_features.branch_id.isin(branch_codes)].copy()
        live_features["available_on"] = live_features.month.dt.strftime("%Y-%m-%d")
        target_folder = features_dir / resource
        target_folder.mkdir(parents=True)
        for code, branch_frame in live_features.groupby("branch_id"):
            branch_frame.to_csv(target_folder / f"{code}.csv", index=False, date_format="%Y-%m-%d")
    return frozen, predictions, model_versions


def score(
    predictions: dict[str, pd.DataFrame], history: list[dict[str, str]],
    reference: list[dict[str, str]], cutoff: pd.Timestamp, model_info: dict,
) -> dict:
    results = {}
    for resource, projected in predictions.items():
        facts = release_facts(reference, resource).drop(columns="month")
        known = release_facts(history, resource)
        matched = facts.merge(projected, on="branch_id", validate="1:1")
        for label, month in (
            ("previous_month", cutoff - pd.DateOffset(months=1)),
            ("year_ago", cutoff - pd.DateOffset(years=1)),
        ):
            baseline = known.loc[known.month.eq(month), ["branch_id", TARGET]].rename(
                columns={TARGET: label},
            )
            matched = matched.merge(baseline, on="branch_id", validate="1:1")
        denominator = matched[TARGET].abs().sum()
        metrics = {}
        for candidate in ("forecast", "previous_month", "year_ago"):
            errors = (matched[TARGET] - matched[candidate]).abs()
            metrics[candidate] = {
                "mae": round(float(errors.mean()), 6) if len(errors) else None,
                "wape_pct": round(float(100 * errors.sum() / denominator), 6) if denominator else None,
            }
        results[resource] = {
            "unit": next(row["unit"] for row in reference if row["resource"] == resource),
            "predictions": len(projected), "facts": len(facts), "compared": len(matched),
            "exclusions": {
                "no_target_features": len(facts) - model_info[resource]["candidates"],
                "incomplete_history": model_info[resource]["candidates"] - model_info[resource]["history_ready"],
                "no_model_result": model_info[resource]["history_ready"] - len(projected),
                "no_common_baseline": len(projected) - len(matched),
            },
            "metrics": metrics,
        }
    return results


def seed_previous_receipt(state: Path, history: list[dict[str, str]], cutoff: pd.Timestamp) -> None:
    dataset = DatasetBase(state.with_name(DATASET_ARCHIVE_NAME))
    uow = JsonUnitOfWork(state, dataset_base=dataset)
    previous = (cutoff - pd.DateOffset(months=1)).date().isoformat()
    row = next(row for row in history if
               (row["branch_id"], row["resource"], row["start_date"]) ==
               (PILOT_BRANCH, PILOT_RESOURCE, previous))
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        branch = next(item for item in snapshot.branches if item.dataset_code == PILOT_BRANCH)
        resource = next(item for item in snapshot.resource_types if item.code == PILOT_RESOURCE)
        owner = next(item for item in snapshot.users if item.role_code == RoleCode.NETWORK_OWNER)
        now = month_boundary(cutoff.date().isoformat())
        month = previous[:7]
        record = MonthlyReceiptRecord(
            uuid5(branch.id, f"receipt:{resource.id}:{month}"), 1, now, now, None, branch.id,
            resource.id, month, Decimal(row["quantity"]), Decimal(row["cost_rub"]),
        )
        tx.monthly_receipts.add(record, internal_user_scope(owner))
        tx.commit()


def write_json(path: Path, payload: dict) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def prepare(synthetic: Path, output: Path) -> dict:
    output = output.resolve()
    if output.exists():
        raise FileExistsError("Укажите новый каталог для демонстрации.")
    source = synthetic / SOURCE_NAME / PUBLIC_NAME
    with ZipFile(source) as archive:
        month, history, reference = latest_full_month(archive)
    cutoff = pd.Timestamp(month)
    cut_month = month.isoformat()[:7]
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "prepared"
        stage.mkdir()
        # The model runs before the reference is passed to the scoring step.
        frozen, projected, versions = freeze_predictions(source, history, cutoff, stage / "features")
        metadata = {
            "month": cut_month, "as_of": month.isoformat(), "synthetic": True,
            "source": "2.1-network", "source_sha256": sha256_file(source),
            "models": versions,
        }
        write_json(stage / "forecasts.json", {**metadata, "predictions": frozen})
        state = stage / "app" / "demo-state.json"
        initialize(synthetic, state, before_month=cut_month)
        seed_previous_receipt(state, history, cutoff)
        target = stage / "reference"
        target.mkdir()
        with (target / "resource_intervals.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(reference[0]))
            writer.writeheader()
            writer.writerows(reference)
        summary = {
            **metadata, "holdout_rows": len(reference),
            "branches": len({row["branch_id"] for row in reference}),
            "rows_by_resource": dict(Counter(row["resource"] for row in reference)),
            "resources": score(projected, history, reference, cutoff, versions),
        }
        write_json(target / "metrics.json", summary)
        output.mkdir()
        shutil.copytree(stage, output, dirs_exist_ok=True)
        write_json(output / "ready.json", {"month": cut_month, "source_sha256": metadata["source_sha256"]})
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать изолированное демо и оценить отложенный месяц")
    parser.add_argument("--out", type=Path, default=Path("outputs/receipt-demo"))
    parser.add_argument("--synthetic-dir", type=Path, default=DEFAULT_SOURCE)
    args = parser.parse_args()
    print(json.dumps(prepare(args.synthetic_dir, args.out), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
