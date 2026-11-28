import base64
import csv
import hashlib
import json
from dataclasses import MISSING, fields
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from tools.energy_dataset.config import PUBLIC_TABLE_SCHEMAS
from tools.energy_dataset.validate import validate_dataset

from app.domain.common import ReadSnapshot
from app.domain.forecasts import MlDemoDataset
from app.storage.codec import COLLECTION_NAMES
from app.storage.forecast_codec import (
    MAX_PUBLIC_BYTES,
    OPERATIONS_CSV,
    OPERATIONS_TABLES,
    PUBLIC_ROOT,
    QUALITY_TERMS,
)


def operation_count(path: Path) -> int:
    with path.open(encoding="utf-8", newline="") as table:
        if path.name == QUALITY_TERMS:
            from heat_quality import QualityTerms

            records = json.load(table)
            allowed = {field.name for field in fields(QualityTerms)}
            required = {field.name for field in fields(QualityTerms) if field.default is MISSING}
            if not isinstance(records, list) or not all(
                isinstance(row, dict) and required <= row.keys() <= allowed
                and row.get("is_synthetic") is True
                for row in records
            ):
                raise ValueError(f"Invalid operations table: {path.name}")
            for row in records:
                QualityTerms(**row)
            return len(records)
        reader = csv.DictReader(table)
        expected = OPERATIONS_CSV[path.name]
        if set(reader.fieldnames or ()) != expected or len(reader.fieldnames) != len(expected):
            raise ValueError(f"Invalid operations table: {path.name}")
        count = 0
        for row in reader:
            if None in row or None in row.values() or row["is_synthetic"].lower() != "true":
                raise ValueError(f"Invalid operations row: {path.name}")
            count += 1
        return count


def import_archive(archive_path: Path, *, created_at: datetime) -> ReadSnapshot:
    source_bytes = archive_path.read_bytes()
    with ZipFile(BytesIO(source_bytes)) as probe:
        if "public/rooms.csv" in probe.namelist() and "public/boilers.csv" in probe.namelist():
            from app.forecast_import.v2 import import_v2_archive

            return import_v2_archive(source_bytes, created_at)
    digest = hashlib.sha256(source_bytes).hexdigest()
    packed = BytesIO()
    with (
        ZipFile(BytesIO(source_bytes)) as source,
        TemporaryDirectory(prefix="posttech-ml-") as temp,
    ):
        optional = OPERATIONS_TABLES.intersection(
            name.removeprefix(PUBLIC_ROOT)
            for name in source.namelist() if name.startswith(PUBLIC_ROOT)
        )
        members = [
            source.getinfo(PUBLIC_ROOT + name)
            for name in (*PUBLIC_TABLE_SCHEMAS, *sorted(optional))
        ]
        if (
            sum(member.file_size for member in members) > MAX_PUBLIC_BYTES
            or len(source.namelist()) != len(set(source.namelist()))
        ):
            raise ValueError("Public archive exceeds size limit or contains duplicate members")
        public_dir = Path(temp) / "public"
        public_dir.mkdir()
        with ZipFile(packed, mode="w", compression=ZIP_DEFLATED) as target:
            for member in members:
                contents = source.read(member)
                name = member.filename.removeprefix(PUBLIC_ROOT)
                (public_dir / name).write_bytes(contents)
                entry = ZipInfo(member.filename)
                entry.compress_type = ZIP_DEFLATED
                target.writestr(entry, contents)
        validation = validate_dataset(Path(temp), require_core_passports=bool(optional))
        if not validation.passed:
            failed = {name: count for name, count in validation.rule_violations.items() if count}
            raise ValueError(f"Invalid public dataset: {failed}")
        row_counts = dict(validation.table_row_counts)
        row_counts.update({name: operation_count(public_dir / name) for name in optional})
        with (public_dir / "branches.csv").open(encoding="utf-8", newline="") as branches:
            branch_ids = tuple(sorted(row["branch_id"] for row in csv.DictReader(branches)))
    payload = packed.getvalue()
    dataset = MlDemoDataset(
        source_sha256=digest,
        payload_sha256=hashlib.sha256(payload).hexdigest(),
        public_zip_base64=base64.b64encode(payload).decode("ascii"),
        branch_ids=branch_ids,
        row_counts=tuple(sorted(row_counts.items())),
    )
    return ReadSnapshot(
        schema_version=2,
        revision=0,
        seed_version=1,
        methodology_version="ml-demo-staging-v1",
        generated_at=created_at,
        is_demo=True,
        ml_dataset=dataset,
        **dict.fromkeys(COLLECTION_NAMES, ()),
    )
