import base64
import csv
import hashlib
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from tools.energy_dataset_v2.config import V2_PUBLIC_TABLE_SCHEMAS
from tools.energy_dataset_v2.validate import validate_dataset_v2

from app.domain.common import ReadSnapshot
from app.domain.forecasts import MlDemoDataset
from app.storage.codec import COLLECTION_NAMES
from app.storage.forecast_codec import MAX_PUBLIC_BYTES, PUBLIC_ROOT


def import_v2_archive(source_bytes: bytes, created_at: datetime) -> ReadSnapshot:
    packed = BytesIO()
    with (
        ZipFile(BytesIO(source_bytes)) as archive,
        TemporaryDirectory(prefix="postcode-v2-import-") as temporary,
    ):
        names = archive.namelist()
        members = [archive.getinfo("public/" + name) for name in V2_PUBLIC_TABLE_SCHEMAS]
        if (
            len(names) != len(set(names))
            or sum(info.file_size for info in members) > MAX_PUBLIC_BYTES
        ):
            raise ValueError("Invalid v2 archive members or size")
        root = Path(temporary)
        (root / "public").mkdir()
        with ZipFile(packed, "w", ZIP_DEFLATED) as target:
            for name in V2_PUBLIC_TABLE_SCHEMAS:
                contents = archive.read("public/" + name)
                (root / "public" / name).write_bytes(contents)
                entry = ZipInfo(PUBLIC_ROOT + name)
                entry.compress_type = ZIP_DEFLATED
                target.writestr(entry, contents)
        validation = validate_dataset_v2(root)
        if not validation.passed:
            raise ValueError(f"Invalid v2 public dataset: {validation.violation_samples}")
        with (root / "public/branches.csv").open(encoding="utf-8", newline="") as stream:
            branch_ids = tuple(sorted(row["branch_id"] for row in csv.DictReader(stream)))
    payload = packed.getvalue()
    return ReadSnapshot(
        schema_version=2,
        revision=0,
        seed_version=2,
        methodology_version="energy-v2",
        generated_at=created_at,
        is_demo=True,
        ml_dataset=MlDemoDataset(
            hashlib.sha256(source_bytes).hexdigest(),
            hashlib.sha256(payload).hexdigest(),
            base64.b64encode(payload).decode("ascii"),
            branch_ids,
            tuple(sorted(validation.table_row_counts.items())),
        ),
        **dict.fromkeys(COLLECTION_NAMES, ()),
    )
