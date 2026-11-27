import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from app.config import build_settings
from app.domain.clock import parse_utc_datetime
from app.domain.common import ConflictError
from app.storage.json_uow import (
    JsonUnitOfWork,
    acquire_file_lock,
    backup_path_for,
    fsync_directory_if_posix,
    write_bytes_durably,
)
from legacy_seed.config import DEFAULT_AS_OF_ISO, DEFAULT_SEED
from legacy_seed.generator import SeedManifest, build_seed_snapshot


def execute_seed(
    *,
    state_file: Path,
    seed: int = DEFAULT_SEED,
    as_of: datetime | None = None,
    reset_demo: bool = False,
    confirm: bool = False,
) -> tuple[bool, SeedManifest | None]:
    if reset_demo and not confirm:
        raise ValueError("Флаг --reset-demo требует явного подтверждения --confirm.")

    backup_file = backup_path_for(state_file)
    uow = JsonUnitOfWork(state_file)

    if not reset_demo:
        with acquire_file_lock(state_file, exclusive=True):
            if state_file.exists() or backup_file.exists():
                return False, None
        snapshot, manifest = build_seed_snapshot(seed=seed, as_of=as_of)
        try:
            uow.write_initial_snapshot(snapshot, allow_overwrite=False)
        except ConflictError:
            return False, None
        return True, manifest

    snapshot, manifest = build_seed_snapshot(seed=seed, as_of=as_of)
    with acquire_file_lock(state_file, exclusive=True):
        if state_file.exists():
            timestamp = manifest.as_of.strftime("%Y%m%dT%H%M%SZ")
            pre_reset_backup = state_file.with_name(
                f"{state_file.stem}.pre-reset.{timestamp}.backup.json"
            )
            temp_pre = state_file.with_name(f"{pre_reset_backup.name}.{os.getpid()}.tmp")
            write_bytes_durably(temp_pre, state_file.read_bytes())
            os.replace(temp_pre, pre_reset_backup)
            fsync_directory_if_posix(state_file.parent)
    uow.write_initial_snapshot(snapshot, allow_overwrite=True)
    return True, manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Генератор демонстрационного снимка данных.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--as-of", type=str, default=DEFAULT_AS_OF_ISO)
    parser.add_argument("--reset-demo", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.reset_demo and not args.confirm:
        print("Ошибка: --reset-demo требует явного флага --confirm.", file=sys.stderr)
        return 2

    settings = build_settings()
    target_state = (
        args.data_dir / "demo-state.json" if args.data_dir is not None else settings.state_file
    )
    assert target_state is not None

    as_of_dt = parse_utc_datetime(args.as_of)
    created, manifest = execute_seed(
        state_file=target_state,
        seed=args.seed,
        as_of=as_of_dt,
        reset_demo=args.reset_demo,
        confirm=args.confirm,
    )
    if not created:
        print(f"Снимок уже существует ({target_state}); повторный seed пропущен.")
        return 0
    assert manifest is not None
    print(
        f"Создан синтетический снимок: {target_state} "
        f"(branches={manifest.counts['branches']}, sha256={manifest.snapshot_sha256[:12]})"
    )
    return 0
