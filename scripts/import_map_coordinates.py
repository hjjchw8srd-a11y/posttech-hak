import argparse
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.schemas.network_map import CoordinateImport
from app.storage.codec import decode_snapshot_bytes
from app.storage.dataset_base import DATASET_ARCHIVE_NAME, DatasetBase


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--state", type=Path, default=Path("data/demo-state.json"))
    args = parser.parse_args()
    incoming = CoordinateImport.model_validate_json(args.input.read_bytes())
    snapshot = decode_snapshot_bytes(args.state.read_bytes())
    index = args.state.with_name(DATASET_ARCHIVE_NAME)
    if snapshot.seed_version == 21 and index.is_file():
        snapshot = DatasetBase(index).merge(snapshot)
    known = {b.id for b in snapshot.branches if b.archived_at is None}
    if incoming.branches.keys() - known:
        parser.error("В файле есть неизвестные или архивные ОПС.")
    target = args.state.with_name("branch-coordinates.json")
    previous = (
        CoordinateImport.model_validate_json(target.read_bytes())
        if target.exists()
        else CoordinateImport(branches={})
    )
    merged = CoordinateImport(branches=previous.branches | incoming.branches)
    if target.exists():
        target.with_suffix(".backup.json").write_bytes(target.read_bytes())
    temporary = None
    try:
        with NamedTemporaryFile(
            dir=target.parent, delete=False, suffix=".tmp"
        ) as handle:
            temporary = Path(handle.name)
            handle.write(merged.model_dump_json(indent=2).encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(
        f"Сохранено координат: {len(merged.branches)}. Источники и точность сохранены."
    )


if __name__ == "__main__":
    main()
