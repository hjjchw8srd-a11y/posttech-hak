import csv
import json
import os
from copy import deepcopy
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import pytest

from tools.energy_dataset.receipt_examples import latest_full_month
from tools.energy_dataset.receipt_holdout import (
    DEFAULT_SOURCE,
    PUBLIC_NAME,
    SOURCE_NAME,
    score,
)


@pytest.fixture(scope="module")
def prepared() -> Path:
    directory = os.getenv("POSTCODE_RECEIPT_DEMO_DIR")
    if not directory:
        pytest.skip("Подготовьте демо и установите POSTCODE_RECEIPT_DEMO_DIR.")
    return Path(directory)


def test_holdout_is_absent_from_application_inputs(prepared):
    month = "2025-12"
    with ZipFile(prepared / "app" / "dataset-2.1.zip") as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["holdout_month"] == month
        assert manifest["branches"] == 4019
        for item in archive.namelist():
            if item.startswith("branches/"):
                view = json.loads(archive.read(item))
                assert all(period < month for period in view["months"])
        readings = json.loads(archive.read("meter_readings.json"))
        assert readings
        assert max(item["measured_at"] for item in readings) < "2025-12-02"
        assert all(row[2] < month for row in json.loads(archive.read("cost-rounding.json")))
        assert all(row["month"] < month for row in json.loads(archive.read("visitor_statistics.json")))
    snapshot = json.loads((prepared / "app" / "demo-state.json").read_bytes())
    receipts = snapshot["collections"]["monthly_receipts"]
    assert len(receipts) == 1 and receipts[0]["month"] == "2025-11"
    feature_files = list(prepared.glob("features/*/*.csv"))
    assert feature_files
    for path in feature_files:
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            assert "target_consumption" not in reader.fieldnames
            assert all(row["month"] <= f"{month}-01" for row in reader)


def test_changed_reference_only_changes_the_score(prepared):
    path = prepared / "forecasts.json"
    frozen_bytes = path.read_bytes()
    frozen = json.loads(frozen_bytes)
    with ZipFile(DEFAULT_SOURCE / SOURCE_NAME / PUBLIC_NAME) as archive:
        cutoff, history, truth = latest_full_month(archive)
    copied = deepcopy(truth)
    point = next(row for row in copied if (row["branch_id"], row["resource"]) == ("OPS-0304", "gas"))
    point["quantity"] = "5000"
    projections = {
        kind: pd.DataFrame(
            [{"branch_id": branch, "forecast": float(values[kind])}
             for branch, values in frozen["predictions"].items() if kind in values],
        )
        for kind in frozen["models"]
    }
    original = score(projections, history, truth, pd.Timestamp(cutoff), frozen["models"])
    changed = score(projections, history, copied, pd.Timestamp(cutoff), frozen["models"])
    assert original["gas"]["compared"] == 545 and original["gas"]["facts"] == 545
    assert original["gas"]["metrics"]["forecast"]["wape_pct"] == pytest.approx(6.756938)
    assert changed["gas"]["metrics"]["forecast"]["mae"] > original["gas"]["metrics"]["forecast"]["mae"]
    assert changed["water"] == original["water"]
    assert path.read_bytes() == frozen_bytes
    manifest = json.loads((prepared / "ready.json").read_bytes())
    fixture = "simulation" if manifest.get("receipt_fixture") == "simulation" else "reference"
    with (prepared / fixture / "resource_intervals.csv").open("rb") as resource:
        rows = list(csv.DictReader(TextIOWrapper(resource, encoding="utf-8")))
    assert len(rows) == 6545
    assert len({(row["branch_id"], row["resource"]) for row in rows}) == len(rows)
