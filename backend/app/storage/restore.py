import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from app.config import build_settings
from app.domain.clock import SystemClock
from app.domain.common import NotFoundError, ReadSnapshot
from app.storage.codec import encode_snapshot_bytes
from app.storage.dataset_base import DatasetBase
from app.storage.json_uow import (
    DEFAULT_LOCK_TIMEOUT_SECONDS,
    acquire_file_lock,
    backup_path_for,
    fsync_directory_if_posix,
    load_and_validate_snapshot,
    write_bytes_durably,
)


def restore_from_backup(
    state_file: Path,
    backup_file: Path | None = None,
    *,
    now: datetime | None = None,
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    dataset_base: DatasetBase | None = None,
) -> tuple[ReadSnapshot, Path | None]:
    resolved_backup = backup_file if backup_file is not None else backup_path_for(state_file)
    timestamp = (now or SystemClock().now()).strftime("%Y%m%dT%H%M%SZ")
    corrupted_archive: Path | None = None

    with acquire_file_lock(
        state_file,
        exclusive=True,
        timeout_seconds=lock_timeout_seconds,
    ):
        if not resolved_backup.exists():
            raise NotFoundError("BACKUP_NOT_FOUND", "Резервная копия снимка не найдена.")

        validated_snapshot = load_and_validate_snapshot(resolved_backup, dataset_base)
        payload = encode_snapshot_bytes(
            validated_snapshot if dataset_base is None else dataset_base.overlay(validated_snapshot)
        )

        temp_restore = state_file.with_name(f"{state_file.name}.restore.{os.getpid()}.tmp")
        try:
            write_bytes_durably(temp_restore, payload)
            if state_file.exists():
                corrupted_archive = state_file.with_name(
                    f"{state_file.stem}.corrupted.{timestamp}.json"
                )
                os.replace(state_file, corrupted_archive)
            os.replace(temp_restore, state_file)
            fsync_directory_if_posix(state_file.parent)
        except Exception:
            if temp_restore.exists():
                temp_restore.unlink()
            raise

        return validated_snapshot, corrupted_archive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Восстановление JSON-хранилища из резервной копии."
    )
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument("--backup-file", type=Path, default=None)
    parser.add_argument("--dataset-index", type=Path, default=None)
    args = parser.parse_args(argv)

    settings = build_settings()
    target_state = args.state_file if args.state_file is not None else settings.state_file
    assert target_state is not None
    index = args.dataset_index or settings.dataset_index
    snapshot, archived_corrupted = restore_from_backup(
        target_state,
        args.backup_file,
        dataset_base=DatasetBase(index) if index else None,
    )
    print(f"Восстановлен снимок revision={snapshot.revision} в {target_state}")
    if archived_corrupted is not None:
        print(f"Повреждённый файл сохранён как {archived_corrupted}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
