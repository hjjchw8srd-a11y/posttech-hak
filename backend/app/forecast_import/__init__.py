import base64
import csv
import hashlib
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
from app.storage.forecast_codec import MAX_PUBLIC_BYTES, PUBLIC_ROOT


def import_archive(archive_path: Path, *, created_at: datetime) -> ReadSnapshot:
    source_bytes = archive_path.read_bytes()
    digest = hashlib.sha256(source_bytes).hexdigest()
    packed = BytesIO()
    with (
        ZipFile(BytesIO(source_bytes)) as source,
        TemporaryDirectory(prefix="posttech-ml-") as temp,
    ):
        members = [source.getinfo(PUBLIC_ROOT + name) for name in PUBLIC_TABLE_SCHEMAS]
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
        validation = validate_dataset(Path(temp))
        if not validation.passed:
            failed = {name: count for name, count in validation.rule_violations.items() if count}
            raise ValueError(f"Invalid public dataset: {failed}")
        with (public_dir / "branches.csv").open(encoding="utf-8", newline="") as branches:
            branch_ids = tuple(sorted(row["branch_id"] for row in csv.DictReader(branches)))
    payload = packed.getvalue()
    dataset = MlDemoDataset(
        source_sha256=digest,
        payload_sha256=hashlib.sha256(payload).hexdigest(),
        public_zip_base64=base64.b64encode(payload).decode("ascii"),
        branch_ids=branch_ids,
        row_counts=tuple(sorted(validation.table_row_counts.items())),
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
