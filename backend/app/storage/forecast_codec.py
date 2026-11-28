import base64
import csv
import hashlib
import re
from dataclasses import MISSING, asdict, fields
from datetime import date
from decimal import Decimal
from functools import lru_cache
from io import BytesIO, TextIOWrapper
from uuid import UUID
from zipfile import ZipFile

from tools.energy_dataset.config import PUBLIC_TABLE_SCHEMAS
from tools.energy_dataset_v2.config import V2_PUBLIC_TABLE_SCHEMAS

from app.domain.forecasts import (
    ForecastBatch,
    ForecastResult,
    MlDemoDataset,
    batch_fingerprint,
    source_uuid,
)

AMOUNTS = ("actual", "forecast", "upper_bound", "excess", "tariff", "excess_cost")
PUBLIC_ROOT = "data/synthetic/energy_v1/public/"
MAX_PUBLIC_BYTES = 64 * 1024 * 1024
OPERATIONS_CSV = {
    "heat_operation_hours.csv": {"branch_id", "month", "operating_hours", "is_synthetic"},
    "heat_service_notices.csv": {"location_id", "month", "published_at", "notice", "is_synthetic"},
    "heat_quality_complaints.csv": {
        "branch_id", "contract_id", "observed_at", "issue", "is_synthetic",
    },
    "heat_quality_observations.csv": {
        "observation_id", "branch_id", "contract_id", "start", "end", "point", "parameter",
        "measured_c", "unit", "outdoor_c", "source", "during_work", "is_synthetic",
    },
}
QUALITY_TERMS = "heat_quality_terms.json"
OPERATIONS_TABLES = {*OPERATIONS_CSV, QUALITY_TERMS}


def public_archive(dataset: MlDemoDataset) -> bytes:
    archive = base64.b64decode(dataset.public_zip_base64, validate=True)
    if hashlib.sha256(archive).hexdigest() != dataset.payload_sha256:
        raise ValueError("ML demo payload checksum mismatch")
    return archive


@lru_cache(maxsize=4)
def source_meter_branches(dataset: MlDemoDataset) -> dict[UUID, UUID]:
    with (
        ZipFile(BytesIO(public_archive(dataset))) as archive,
        archive.open(PUBLIC_ROOT + "meters.csv") as stream,
    ):
        return {
            source_uuid(dataset.source_sha256, "meter", row["meter_id"]):
            source_uuid(dataset.source_sha256, "branch", row["branch_id"])
            for row in csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline=""))
        }


def validate_heat_coverage(
    payload: bytes, batch: ForecastBatch, branches: dict[str, UUID],
) -> None:
    results = {row.source_interval_id: row for row in batch.results}
    with (
        ZipFile(BytesIO(payload)) as archive,
        archive.open(PUBLIC_ROOT + "heat_intervals.csv") as stream,
    ):
        for source in csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline="")):
            start, end = source["start_date"], source["end_date"]
            if start < "2025-01-01" or end > "2026-01-01":
                continue
            result = results.pop(source["interval_id"], None)
            if (
                result is None
                or result.branch_id != branches[source["branch_id"]]
                or result.period_start.isoformat() != start
                or result.period_end.isoformat() != end
            ):
                raise ValueError("Forecast batch does not match all source intervals")
    if results:
        raise ValueError("Forecast batch contains intervals outside the source period")


def validate_ml_section(dataset: MlDemoDataset, batches: tuple[ForecastBatch, ...]) -> None:
    if not re.fullmatch(r"[0-9a-f]{64}", dataset.source_sha256):
        raise ValueError("Invalid ML source checksum")
    payload = public_archive(dataset)
    if (
        len(dataset.branch_ids) != len(set(dataset.branch_ids))
        or any(not key for key in dataset.branch_ids)
        or len(dataset.row_counts) != len(dict(dataset.row_counts))
        or any(type(count) is not int or count < 0 for _, count in dataset.row_counts)
        or any(
            key not in (
                V2_PUBLIC_TABLE_SCHEMAS
                if "rooms.csv" in dict(dataset.row_counts) else PUBLIC_TABLE_SCHEMAS
            ) and key not in OPERATIONS_TABLES
            for key, _ in dataset.row_counts
        )
        or dict(dataset.row_counts).get("branches.csv") != len(dataset.branch_ids)
    ):
        raise ValueError("Invalid ML source manifest")
    with ZipFile(BytesIO(payload)) as archive:
        if (
            sorted(archive.namelist()) != sorted(PUBLIC_ROOT + key for key, _ in dataset.row_counts)
            or sum(member.file_size for member in archive.infolist()) > MAX_PUBLIC_BYTES
        ):
            raise ValueError("Public archive does not match the ML source manifest")
        with archive.open(PUBLIC_ROOT + "branches.csv") as stream:
            entries = csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline=""))
            if tuple(sorted(row["branch_id"] for row in entries)) != dataset.branch_ids:
                raise ValueError("ML branch manifest does not match the source registry")
    branches = {
        key: source_uuid(dataset.source_sha256, "branch", key) for key in dataset.branch_ids
    }
    resources = set()
    for batch in batches:
        if (
            batch.resource in resources
            or batch.input_fingerprint != batch_fingerprint(
                dataset, batch.resource, batch.model_version,
            )
            or not re.fullmatch(r"[0-9a-f]{64}", batch.model_version)
        ):
            raise ValueError("Invalid or duplicate forecast batch")
        resources.add(batch.resource)
        batch.validate(set(branches.values()))
        if batch.resource == "heat":
            validate_heat_coverage(payload, batch, branches)


def encode_ml_section(dataset: MlDemoDataset, batches: tuple[ForecastBatch, ...]) -> dict:
    manifest = asdict(dataset)
    manifest["branch_uuid_by_source_id"] = {
        key: str(source_uuid(dataset.source_sha256, "branch", key)) for key in dataset.branch_ids
    }
    encoded_batches = []
    for batch in batches:
        rows = []
        for result in batch.results:
            row = asdict(result)
            row["branch_id"] = str(result.branch_id)
            row["period_start"] = result.period_start.isoformat()
            row["period_end"] = result.period_end.isoformat()
            for key in AMOUNTS:
                row[key] = str(row[key]) if row[key] is not None else None
            rows.append(row)
        encoded_batches.append({
            "resource": batch.resource,
            "input_fingerprint": batch.input_fingerprint,
            "model_version": batch.model_version,
            "results": rows,
        })
    return {"dataset": manifest, "batches": encoded_batches}


def decode_ml_section(section: dict) -> tuple[MlDemoDataset, tuple[ForecastBatch, ...]]:
    if set(section) != {"dataset", "batches"} or not isinstance(section["batches"], list):
        raise ValueError("Invalid ML section")
    raw = dict(section["dataset"])
    mapping = raw.pop("branch_uuid_by_source_id")
    raw["branch_ids"] = tuple(raw["branch_ids"])
    raw["row_counts"] = tuple(tuple(pair) for pair in raw["row_counts"])
    dataset = MlDemoDataset(**raw)
    expected = {
        key: str(source_uuid(dataset.source_sha256, "branch", key)) for key in dataset.branch_ids
    }
    if mapping != expected:
        raise ValueError("ML branch UUID manifest mismatch")
    batches = []
    for raw_batch in section["batches"]:
        batch = dict(raw_batch)
        rows = []
        for record in batch.pop("results"):
            allowed = {field.name for field in fields(ForecastResult)}
            required = {field.name for field in fields(ForecastResult) if field.default is MISSING}
            if not required <= set(record) <= allowed:
                raise ValueError("Invalid forecast fields")
            row = dict(record)
            row["branch_id"] = UUID(row["branch_id"])
            row["period_start"] = date.fromisoformat(row["period_start"])
            row["period_end"] = date.fromisoformat(row["period_end"])
            for key in AMOUNTS:
                if row[key] is not None:
                    if not isinstance(row[key], str):
                        raise ValueError("Forecast amounts must be decimal strings")
                    row[key] = Decimal(row[key])
            rows.append(ForecastResult(**row))
        batches.append(ForecastBatch(results=tuple(rows), **batch))
    return dataset, tuple(batches)
