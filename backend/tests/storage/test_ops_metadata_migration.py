import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.domain.access_scope import build_access_scope
from app.domain.common import RoleCode
from app.seed.generator import build_seed_snapshot
from app.storage import ops_metadata_runtime
from app.storage.codec import decode_snapshot_bytes, encode_snapshot_bytes, snapshot_to_dict
from app.storage.json_uow import JsonUnitOfWork
from app.storage.migrate_ops_metadata import import_metadata, project_metadata
from app.storage.ops_metadata_runtime import OpsMetadataRuntime, restore_payload, split_payload


def test_prepare_metadata_preserves_assignment_and_photo_order() -> None:
    source = {
        "collections": {
            "users": [{"id": "a"}, {"id": "b"}],
            "branches": [
                {
                    "id": "branch",
                    "dataset_code": "OPS-0304",
                    "responsible_user_ids": ["b", "a"],
                    "photo_ids": ["live"],
                }
            ],
            "media": [
                {"id": "old", "branch_id": "branch", "archived_at": "2025-01-01T00:00:00Z"},
                {"id": "live", "branch_id": "branch", "archived_at": None},
            ],
        }
    }
    rows = project_metadata(source)
    collections = source["collections"]

    assert rows["branches"] == [
        ("branch", "OPS-0304", {"id": "branch", "dataset_code": "OPS-0304"})
    ]
    assert rows["responsibles"] == [("branch", "b", 0), ("branch", "a", 1)]
    assert rows["photos"] == [
        ("old", "branch", None, collections["media"][0]),
        ("live", "branch", 0, collections["media"][1]),
    ]
    assert collections["branches"][0]["responsible_user_ids"] == ["b", "a"]


def test_overlay_separates_and_restores_metadata_and_audit() -> None:
    snapshot, _ = build_seed_snapshot(as_of=datetime(2026, 11, 29, tzinfo=UTC))
    revision, overlay, protected, rows = split_payload(encode_snapshot_bytes(snapshot))
    assert revision == snapshot.revision
    present = json.loads(overlay)["collections"]
    assert not {"users", "branches", "media", "audit_logs", "idempotency_records"} & present.keys()
    restored = decode_snapshot_bytes(restore_payload(overlay, protected, rows))
    assert sorted(project_metadata(snapshot_to_dict(restored))["responsibles"]) == sorted(
        project_metadata(snapshot_to_dict(snapshot))["responsibles"]
    )
    assert set(restored.branches) == set(snapshot.branches)
    assert set(restored.users) == set(snapshot.users)
    assert restored.audit_logs == snapshot.audit_logs


def test_postgresql_switch_commit_restart_and_failed_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    dsn = os.environ.get("OPS_METADATA_TEST_DSN")
    if not dsn:
        pytest.skip("OPS_METADATA_TEST_DSN must target a fresh test database")

    snapshot, _ = build_seed_snapshot(as_of=datetime(2026, 11, 29, tzinfo=UTC))
    owner = next(user for user in snapshot.users if user.role_code == RoleCode.NETWORK_OWNER)
    scope = build_access_scope(owner, snapshot)
    original = next(branch for branch in snapshot.branches if scope.allows_branch_id(branch.id))
    state_file = tmp_path / "demo-state.json"
    import_metadata(dsn, snapshot.revision, project_metadata(snapshot_to_dict(snapshot)))
    runtime = OpsMetadataRuntime(dsn, state_file)
    runtime.initialize(encode_snapshot_bytes(snapshot))
    uow = JsonUnitOfWork(state_file, ops_metadata=runtime)
    assert {item.id for item in uow.read_snapshot().branches} == {b.id for b in snapshot.branches}

    def change_address(address: str) -> None:
        with uow.transaction() as tx:
            previous = tx.branches.get(original.id, scope)
            assert previous is not None
            tx.branches.update(
                replace(previous, address=address), scope, expected_version=previous.version
            )

    change_address("Тестовый адрес PostgreSQL")
    newest = JsonUnitOfWork(state_file, ops_metadata=OpsMetadataRuntime(dsn, state_file))
    assert next(b for b in newest.read_snapshot().branches if b.id == original.id).address == (
        "Тестовый адрес PostgreSQL"
    )
    assert not state_file.exists()

    def fail_disk_write(*args, **kwargs):
        raise OSError("Local overlay publication failed")

    with monkeypatch.context() as context:
        context.setattr(ops_metadata_runtime, "write_snapshot_payload_atomically", fail_disk_write)
        with pytest.raises(OSError):
            change_address("Отменяемое изменение")

    restored = newest.read_snapshot()
    assert next(b for b in restored.branches if b.id == original.id).address == (
        "Тестовый адрес PostgreSQL"
    )
    assert restored.revision == snapshot.revision + 1
