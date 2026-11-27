import json
import subprocess
import sys
from dataclasses import FrozenInstanceError, replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from uuid import uuid4

import portalocker
import pytest
from legacy_seed.cli import execute_seed
from legacy_seed.generator import build_seed_snapshot

from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.clock import FixedClock, parse_utc_datetime
from app.domain.common import (
    AuditRecord,
    ConflictError,
    CustomFieldValueRecord,
    IdempotencyConflictError,
    IdempotencyRecord,
    ImportPreviewRecord,
    ImportPreviewState,
    MaintenanceLogRecord,
    NotFoundError,
    SessionRecord,
    SnapshotQuotaExceededError,
    StaleVersionError,
    StorageBusyError,
    StorageCorruptedError,
    TariffRecord,
    ValidationDomainError,
    freeze_mapping,
)
from app.domain.reporting import (
    ReportColumn,
    ReportQuery,
    ReportTable,
)
from app.storage.json_uow import (
    JsonUnitOfWork,
    acquire_file_lock,
    backup_path_for,
    lock_path_for,
)
from app.storage.restore import restore_from_backup
from app.storage.validator import validate_snapshot


def _make_global_scope(snapshot) -> AccessScope:
    admin = next(user for user in snapshot.users if user.role_code.value == "admin")
    return build_access_scope(admin, snapshot)


@pytest.mark.storage
def test_atomic_commit_updates_revision_version_backup_and_persists_restart(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)

    global_scope = _make_global_scope(snapshot)
    target_branch = snapshot.branches[0]

    with uow.transaction(expected_versions={("branches", target_branch.id): 1}) as tx:
        updated_branch = replace(
            target_branch,
            address="Тверь, ул. Обновлённая, д. 10",
            area_m2=Decimal("145"),
            updated_at=fixed_time + timedelta(minutes=5),
        )
        saved = tx.branches.update(updated_branch, global_scope, expected_version=1)
        assert saved.version == 2

    reloaded_uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    reloaded = reloaded_uow.read_snapshot()
    assert reloaded.revision == 1
    reloaded_branch = next(b for b in reloaded.branches if b.id == target_branch.id)
    assert reloaded_branch.version == 2
    assert reloaded_branch.address == "Тверь, ул. Обновлённая, д. 10"
    assert reloaded_branch.area_m2 == Decimal("145")

    backup_file = backup_path_for(state_file)
    assert backup_file.exists()
    backup_uow = JsonUnitOfWork(backup_file, clock=FixedClock(fixed_time))
    backup_snapshot = backup_uow.read_snapshot()
    assert backup_snapshot.revision == 0


@pytest.mark.storage
def test_crash_before_replace_leaves_previous_snapshot_intact(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    JsonUnitOfWork(state_file, clock=FixedClock(fixed_time)).write_initial_snapshot(snapshot)

    global_scope = _make_global_scope(snapshot)
    target_branch = snapshot.branches[0]
    original_address = target_branch.address

    def crash_hook(_temp_path: Path) -> None:
        raise RuntimeError("Simulated crash before os.replace")

    crashing_uow = JsonUnitOfWork(
        state_file,
        clock=FixedClock(fixed_time),
        crash_before_replace_hook=crash_hook,
    )

    with pytest.raises(RuntimeError, match="Simulated crash"), crashing_uow.transaction() as tx:
        tx.branches.update(
            replace(target_branch, address="Несохранённый адрес"),
            global_scope,
            expected_version=1,
        )

    after = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time)).read_snapshot()
    assert after.revision == 0
    assert next(b for b in after.branches if b.id == target_branch.id).address == original_address
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.storage
def test_corrupted_startup_refuses_overwrite_and_explicit_restore_recovers(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)

    global_scope = _make_global_scope(snapshot)
    with uow.transaction() as tx:
        tx.branches.update(
            replace(snapshot.branches[0], address="Версия 2"),
            global_scope,
            expected_version=1,
        )

    state_file.write_text("{corrupted_json", encoding="utf-8")

    with pytest.raises(StorageCorruptedError):
        uow.read_snapshot()

    with pytest.raises(StorageCorruptedError), uow.transaction():
        pass

    created, _ = execute_seed(state_file=state_file, as_of=fixed_time)
    assert created is False
    assert state_file.read_text(encoding="utf-8") == "{corrupted_json"

    restored, archived_corrupted = restore_from_backup(
        state_file,
        now=fixed_time + timedelta(minutes=10),
    )
    assert restored.revision == 0
    assert archived_corrupted is not None and archived_corrupted.exists()
    assert archived_corrupted.read_text(encoding="utf-8") == "{corrupted_json"
    assert uow.read_snapshot().revision == 0


@pytest.mark.storage
def test_stale_version_and_unrelated_branch_update_isolation(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)
    global_scope = _make_global_scope(snapshot)

    branch_a = snapshot.branches[0]
    branch_b = snapshot.branches[1]

    with uow.transaction(expected_versions={("branches", branch_a.id): 1}) as tx:
        tx.branches.update(replace(branch_a, address="A v2"), global_scope, expected_version=1)

    with (
        pytest.raises(StaleVersionError),
        uow.transaction(expected_versions={("branches", branch_a.id): 1}),
    ):
        pass

    with pytest.raises(StaleVersionError), uow.transaction(expected_revision=0):
        pass

    with uow.transaction(expected_versions={("branches", branch_b.id): 1}) as tx:
        updated_b = tx.branches.update(
            replace(branch_b, address="B v2"),
            global_scope,
            expected_version=1,
        )
        assert updated_b.version == 2


@pytest.mark.storage
def test_concurrent_writers_race_no_lost_updates_and_stale_conflict(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    JsonUnitOfWork(state_file, clock=FixedClock(fixed_time)).write_initial_snapshot(snapshot)

    backend_dir = str(Path(__file__).resolve().parents[2])
    branch_zero = snapshot.branches[0]
    branch_one = snapshot.branches[1]
    admin_id = str(next(u.id for u in snapshot.users if u.role_code.value == "admin"))

    stale_race_code = (
        "import sys\n"
        "from dataclasses import replace\n"
        "from pathlib import Path\n"
        "from app.domain.access_scope import build_access_scope\n"
        "from app.domain.common import StaleVersionError\n"
        "from app.storage.json_uow import JsonUnitOfWork\n"
        "state_path, bid, uid, tag = sys.argv[1:5]\n"
        "uow = JsonUnitOfWork(Path(state_path))\n"
        "snap = uow.read_snapshot()\n"
        "admin = next(u for u in snap.users if str(u.id) == uid)\n"
        "scope = build_access_scope(admin, snap)\n"
        "b = next(x for x in snap.branches if str(x.id) == bid)\n"
        "try:\n"
        "    with uow.transaction(expected_versions={('branches', b.id): 1}) as tx:\n"
        "        tx.branches.update(replace(b, address=tag), scope, expected_version=1)\n"
        "    print('WIN')\n"
        "except StaleVersionError:\n"
        "    print('STALE')\n"
    )

    proc1 = subprocess.Popen(
        [
            sys.executable,
            "-c",
            stale_race_code,
            str(state_file),
            str(branch_zero.id),
            admin_id,
            "W1",
        ],
        cwd=backend_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    proc2 = subprocess.Popen(
        [
            sys.executable,
            "-c",
            stale_race_code,
            str(state_file),
            str(branch_zero.id),
            admin_id,
            "W2",
        ],
        cwd=backend_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out1, err1 = proc1.communicate(timeout=20)
    out2, err2 = proc2.communicate(timeout=20)
    assert proc1.returncode == 0, err1
    assert proc2.returncode == 0, err2
    results = {out1.strip(), out2.strip()}
    assert results == {"WIN", "STALE"}

    serialized_code = (
        "import sys\n"
        "from dataclasses import replace\n"
        "from pathlib import Path\n"
        "from app.domain.access_scope import build_access_scope\n"
        "from app.storage.json_uow import JsonUnitOfWork\n"
        "state_path, bid, uid, count = sys.argv[1:5]\n"
        "uow = JsonUnitOfWork(Path(state_path))\n"
        "for step in range(int(count)):\n"
        "    with uow.transaction() as tx:\n"
        "        snap = tx.snapshot()\n"
        "        admin = next(u for u in snap.users if str(u.id) == uid)\n"
        "        scope = build_access_scope(admin, snap)\n"
        "        b = next(x for x in snap.branches if str(x.id) == bid)\n"
        "        tx.branches.update(\n"
        "            replace(b, address=f'{bid}-{step}'), scope, expected_version=b.version\n"
        "        )\n"
    )

    p_a = subprocess.Popen(
        [
            sys.executable,
            "-c",
            serialized_code,
            str(state_file),
            str(branch_zero.id),
            admin_id,
            "3",
        ],
        cwd=backend_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    p_b = subprocess.Popen(
        [sys.executable, "-c", serialized_code, str(state_file), str(branch_one.id), admin_id, "3"],
        cwd=backend_dir,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _, err_a = p_a.communicate(timeout=20)
    _, err_b = p_b.communicate(timeout=20)
    assert p_a.returncode == 0, err_a
    assert p_b.returncode == 0, err_b

    final_snapshot = JsonUnitOfWork(state_file).read_snapshot()
    assert final_snapshot.revision == 7
    assert next(b for b in final_snapshot.branches if b.id == branch_zero.id).version == 5
    assert next(b for b in final_snapshot.branches if b.id == branch_one.id).version == 4


@pytest.mark.storage
def test_idempotency_replay_conflict_principal_isolation_and_24h_ttl(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "demo-state.json"
    t0 = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=t0)
    JsonUnitOfWork(state_file, clock=FixedClock(t0)).write_initial_snapshot(snapshot)

    principal_a = snapshot.users[0].id
    principal_b = snapshot.users[1].id
    uow_t0 = JsonUnitOfWork(state_file, clock=FixedClock(t0))

    record = IdempotencyRecord(
        id=uuid4(),
        version=1,
        created_at=t0,
        updated_at=t0,
        archived_at=None,
        principal_id=principal_a,
        route="POST:/api/v1/branches",
        key="11111111-1111-1111-1111-111111111111",
        request_hash="hash-aaa",
        status_code=201,
        response=MappingProxyType({"id": str(uuid4())}),
        expires_at=t0 + timedelta(hours=24),
    )

    with uow_t0.transaction() as tx:
        tx.save_idempotency_record(record)

    with uow_t0.transaction() as tx:
        replayed = tx.find_or_check_idempotency(
            principal_a,
            "POST:/api/v1/branches",
            "11111111-1111-1111-1111-111111111111",
            "hash-aaa",
        )
        assert replayed is not None
        assert replayed.status_code == 201
        assert (
            tx.get_idempotency_record(
                principal_b,
                "POST:/api/v1/branches",
                "11111111-1111-1111-1111-111111111111",
            )
            is None
        )

        with pytest.raises(IdempotencyConflictError):
            tx.find_or_check_idempotency(
                principal_a,
                "POST:/api/v1/branches",
                "11111111-1111-1111-1111-111111111111",
                "hash-bbb",
            )

    uow_expired = JsonUnitOfWork(state_file, clock=FixedClock(t0 + timedelta(hours=25)))
    with uow_expired.transaction() as tx:
        assert (
            tx.find_or_check_idempotency(
                principal_a,
                "POST:/api/v1/branches",
                "11111111-1111-1111-1111-111111111111",
                "hash-aaa",
            )
            is None
        )
        branch = tx.snapshot().branches[0]
        tx.branches.update(
            replace(branch, address="Cleanup commit"),
            _make_global_scope(snapshot),
            expected_version=1,
        )

    assert len(uow_expired.read_snapshot().idempotency_records) == 0


@pytest.mark.storage
def test_snapshot_size_budget_and_lock_timeout(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)

    small_uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time), max_snapshot_bytes=1024)
    with pytest.raises(SnapshotQuotaExceededError):
        small_uow.write_initial_snapshot(snapshot)
    assert not state_file.exists()

    JsonUnitOfWork(state_file, clock=FixedClock(fixed_time)).write_initial_snapshot(snapshot)
    lock_file = lock_path_for(state_file)
    busy_uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time), lock_timeout_seconds=0.15)
    with (
        portalocker.Lock(
            str(lock_file), mode="a+", flags=portalocker.LOCK_EX | portalocker.LOCK_NB
        ),
        pytest.raises(StorageBusyError),
    ):
        busy_uow.read_snapshot()


@pytest.mark.storage
def test_scope_filtering_immutability_and_reporting_contracts(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)

    with pytest.raises(FrozenInstanceError):
        snapshot.revision = 99

    employee = next(u for u in snapshot.users if u.role_code.value == "employee")
    regional = next(u for u in snapshot.users if u.role_code.value == "regional_manager")
    manager = next(u for u in snapshot.users if u.role_code.value == "manager")

    emp_scope = build_access_scope(employee, snapshot)
    reg_scope = build_access_scope(regional, snapshot)
    mgr_scope = build_access_scope(manager, snapshot)

    assert emp_scope.primary_branch_id == employee.branch_ids[0]
    assert reg_scope.primary_branch_id is None
    assert mgr_scope.is_global is True

    foreign_branch = next(b for b in snapshot.branches if b.id != emp_scope.primary_branch_id)
    with uow.transaction() as tx:
        assert len(tx.branches.list(emp_scope)) == 1
        assert len(tx.branches.list(reg_scope)) == 32
        assert len(tx.branches.list(mgr_scope)) == 64
        assert tx.branches.get(foreign_branch.id, emp_scope) is None
        with pytest.raises(NotFoundError):
            tx.branches.update(
                replace(foreign_branch, address="Взлом"),
                emp_scope,
                expected_version=1,
            )

    query = ReportQuery(month="2026-10")
    assert query.resource_id is None
    assert query.direction is None
    assert query.level is None
    table = ReportTable(
        columns=[ReportColumn(key="postal_code", label="Индекс", kind="text")],
        rows=[{"postal_code": "170001"}],
        source_revision=snapshot.revision,
        metadata={"month": "2026-10"},
    )
    assert table.source_revision == 0
    assert json.loads(state_file.read_text(encoding="utf-8"))["schema_version"] == 1


@pytest.mark.storage
def test_restore_refuses_corrupted_backup_and_cli_restores_valid_backup(
    tmp_path: Path,
) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)
    global_scope = _make_global_scope(snapshot)
    with uow.transaction() as tx:
        tx.branches.update(
            replace(snapshot.branches[0], address="До повреждения"),
            global_scope,
            expected_version=1,
        )

    backup_file = backup_path_for(state_file)
    valid_backup_bytes = backup_file.read_bytes()
    backup_file.write_text("{bad_backup", encoding="utf-8")
    state_file.write_text("{bad_main", encoding="utf-8")

    with pytest.raises(StorageCorruptedError):
        restore_from_backup(state_file, now=fixed_time)
    assert state_file.read_text(encoding="utf-8") == "{bad_main"

    backup_file.write_bytes(valid_backup_bytes)
    backend_dir = str(Path(__file__).resolve().parents[2])
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.storage.restore",
            "--state-file",
            str(state_file),
            "--backup-file",
            str(backup_file),
        ],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert uow.read_snapshot().revision == 0


@pytest.mark.storage
def test_validator_rejects_tariff_overlap_fk_violation_and_invalid_custom_value() -> None:
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)

    first_tariff = snapshot.tariffs[0]
    overlapping = TariffRecord(
        id=uuid4(),
        version=1,
        created_at=fixed_time,
        updated_at=fixed_time,
        archived_at=None,
        branch_id=first_tariff.branch_id,
        resource_type_id=first_tariff.resource_type_id,
        valid_from=first_tariff.valid_from,
        valid_to=None,
        price_per_unit=Decimal("9.99"),
        currency="RUB",
    )
    with pytest.raises(ValidationDomainError):
        validate_snapshot(replace(snapshot, tariffs=(*snapshot.tariffs, overlapping)))

    bad_branch = replace(snapshot.branches[0], settlement_id=uuid4())
    with pytest.raises(ValidationDomainError):
        validate_snapshot(replace(snapshot, branches=(bad_branch, *snapshot.branches[1:])))

    number_def = next(
        d for d in snapshot.custom_field_definitions if d.value_type.value == "number"
    )
    bad_cf_val = CustomFieldValueRecord(
        id=uuid4(),
        version=1,
        created_at=fixed_time,
        updated_at=fixed_time,
        archived_at=None,
        definition_id=number_def.id,
        entity_id=snapshot.branches[0].id,
        value="not-a-decimal",
    )
    existing_filtered = tuple(
        v
        for v in snapshot.custom_field_values
        if not (v.definition_id == number_def.id and v.entity_id == snapshot.branches[0].id)
    )
    with pytest.raises(ValidationDomainError):
        validate_snapshot(replace(snapshot, custom_field_values=(*existing_filtered, bad_cf_val)))


@pytest.mark.storage
def test_b1_invalid_types_and_version_rejected_before_replace(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    backup_file = backup_path_for(state_file)
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)
    global_scope = _make_global_scope(snapshot)

    with uow.transaction() as tx:
        tx.branches.update(
            replace(snapshot.branches[0], address="До невалидного коммита"),
            global_scope,
            expected_version=1,
        )

    main_bytes_before = state_file.read_bytes()
    backup_bytes_before = backup_file.read_bytes()

    visitor = snapshot.visitor_statistics[0]
    with pytest.raises(ValidationDomainError), uow.transaction() as tx:
        invalid_visitor = replace(visitor, visitors=True)
        tx.visitor_statistics.update(invalid_visitor, global_scope, expected_version=1)

    assert state_file.read_bytes() == main_bytes_before
    assert backup_file.read_bytes() == backup_bytes_before
    assert uow.read_snapshot().revision == 1

    bad_new_visitor = replace(visitor, id=uuid4(), month="2027-01", version=0)
    with pytest.raises(ValidationDomainError), uow.transaction() as tx:
        tx.visitor_statistics.add(bad_new_visitor, global_scope)

    assert state_file.read_bytes() == main_bytes_before
    assert uow.read_snapshot().revision == 1

    with pytest.raises(ValidationDomainError), uow.transaction() as tx:
        tx.branches.update(
            replace(snapshot.branches[0], area_m2=Decimal("100.1234567")),
            global_scope,
            expected_version=2,
        )

    assert uow.read_snapshot().revision == 1

    with pytest.raises(ValidationDomainError), uow.transaction() as tx:
        tx.append_audit(
            AuditRecord(
                id=uuid4(),
                version=1,
                created_at=fixed_time,
                updated_at=fixed_time,
                archived_at=None,
                actor_id=global_scope.user_id,
                action="bad.payload",
                entity_type="branch",
                entity_id=snapshot.branches[0].id,
                before={"bad": object()},
                after=None,
                request_id=uuid4(),
                timestamp=fixed_time,
            )
        )

    assert state_file.read_bytes() == main_bytes_before
    assert uow.read_snapshot().revision == 1

    with uow.transaction() as tx:
        saved = tx.branches.update(
            replace(snapshot.branches[0], address="Валидное обновление после отказа"),
            global_scope,
            expected_version=2,
        )
        assert saved.version == 3

    after_valid = uow.read_snapshot()
    assert after_valid.revision == 2
    assert after_valid.branches[0].address == "Валидное обновление после отказа"


@pytest.mark.storage
def test_b2_explicit_commit_and_exit_close_transaction(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)
    global_scope = _make_global_scope(snapshot)
    branch = snapshot.branches[0]

    with uow.transaction() as tx:
        saved = tx.branches.update(
            replace(branch, address="REVIEW_FIRST"),
            global_scope,
            expected_version=1,
        )
        committed_first = tx.commit()
        committed_repeat = tx.commit()
        assert committed_first == committed_repeat
        assert committed_first.revision == 1

        with pytest.raises(ConflictError) as exc_info:
            tx.branches.update(
                replace(saved, address="REVIEW_SECOND"),
                global_scope,
                expected_version=saved.version,
            )
        assert exc_info.value.code == "TRANSACTION_CLOSED"

        with pytest.raises(ConflictError):
            tx.branches.add(replace(branch, id=uuid4(), postal_code="999999"), global_scope)

        with pytest.raises(ConflictError):
            tx.branches.archive(
                saved.id,
                global_scope,
                expected_version=saved.version,
                archived_at=fixed_time,
            )

        with pytest.raises(ConflictError):
            tx.save_idempotency_record(
                IdempotencyRecord(
                    id=uuid4(),
                    version=1,
                    created_at=fixed_time,
                    updated_at=fixed_time,
                    archived_at=None,
                    principal_id=global_scope.user_id,
                    route="POST:/api/v1/branches",
                    key=str(uuid4()),
                    request_hash="h",
                    status_code=201,
                    response=MappingProxyType({"ok": True}),
                    expires_at=fixed_time + timedelta(hours=24),
                )
            )

        with pytest.raises(ConflictError):
            tx.append_audit(
                AuditRecord(
                    id=uuid4(),
                    version=1,
                    created_at=fixed_time,
                    updated_at=fixed_time,
                    archived_at=None,
                    actor_id=global_scope.user_id,
                    action="test",
                    entity_type="branch",
                    entity_id=branch.id,
                    before=None,
                    after={"address": "x"},
                    request_id=uuid4(),
                    timestamp=fixed_time,
                )
            )

    persisted = uow.read_snapshot()
    assert persisted == committed_first
    assert persisted.branches[0].address == "REVIEW_FIRST"

    escaped_tx = None
    with pytest.raises(RuntimeError, match="rollback"), uow.transaction() as tx_fail:
        escaped_tx = tx_fail
        tx_fail.branches.update(
            replace(persisted.branches[0], address="ROLLED_BACK"),
            global_scope,
            expected_version=2,
        )
        raise RuntimeError("rollback")

    assert escaped_tx is not None
    with pytest.raises(ConflictError):
        escaped_tx.commit()
    with pytest.raises(ConflictError):
        escaped_tx.branches.update(
            replace(persisted.branches[0], address="AFTER_EXIT"),
            global_scope,
            expected_version=2,
        )
    assert uow.read_snapshot().branches[0].address == "REVIEW_FIRST"


@pytest.mark.storage
def test_b3_lock_body_errors_unmasked_and_shared_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time), lock_timeout_seconds=0.3)
    uow.write_initial_snapshot(snapshot)

    shared_calls = 0
    with (
        pytest.raises(OSError, match="SIMULATED_SHARED_IO"),
        acquire_file_lock(state_file, exclusive=False, timeout_seconds=0.3),
    ):
        shared_calls += 1
        raise OSError("SIMULATED_SHARED_IO")
    assert shared_calls == 1

    exclusive_calls = 0
    with (
        pytest.raises(OSError, match="SIMULATED_EXCLUSIVE_IO"),
        acquire_file_lock(state_file, exclusive=True, timeout_seconds=0.3),
    ):
        exclusive_calls += 1
        raise OSError("SIMULATED_EXCLUSIVE_IO")
    assert exclusive_calls == 1

    with acquire_file_lock(state_file, exclusive=True, timeout_seconds=0.3):
        pass

    global_scope = _make_global_scope(snapshot)
    real_replace = __import__("os").replace

    def failing_replace(src, dst):
        if Path(dst) == state_file:
            raise OSError("DISK_FULL")
        real_replace(src, dst)

    monkeypatch.setattr("app.storage.json_uow.os.replace", failing_replace)
    with pytest.raises(OSError, match="DISK_FULL"), uow.transaction() as tx:
        tx.branches.update(
            replace(snapshot.branches[0], address="FAIL_REPLACE"),
            global_scope,
            expected_version=1,
        )
    monkeypatch.undo()
    assert uow.read_snapshot().revision == 0

    real_lock_acquire = portalocker.Lock.acquire
    attempts: list[int] = []

    def unsupported_shared_acquire(self, *args, **kwargs):
        attempts.append(int(self.flags))
        if self.flags & portalocker.LOCK_SH:
            cause = NotImplementedError("shared unsupported")
            raise portalocker.exceptions.LockException(cause) from cause
        return real_lock_acquire(self, *args, **kwargs)

    monkeypatch.setattr(portalocker.Lock, "acquire", unsupported_shared_acquire)
    fallback_body_calls = 0
    with (
        pytest.raises(OSError, match="BODY_AFTER_FALLBACK"),
        acquire_file_lock(state_file, exclusive=False, timeout_seconds=0.3),
    ):
        fallback_body_calls += 1
        raise OSError("BODY_AFTER_FALLBACK")
    monkeypatch.undo()
    assert fallback_body_calls == 1
    assert len(attempts) == 2

    with uow.transaction() as tx:
        assert tx.base_revision == 0


@pytest.mark.storage
def test_b4_append_only_logs_and_trusted_audit_append(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)

    admin_scope = _make_global_scope(snapshot)
    employee = next(u for u in snapshot.users if u.role_code.value == "employee")
    emp_scope = build_access_scope(employee, snapshot)

    existing_log = snapshot.maintenance_logs[0]
    with pytest.raises(ValidationDomainError) as log_upd_exc, uow.transaction() as tx:
        tx.maintenance_logs.update(
            replace(existing_log, note="REWRITTEN_HISTORY"),
            admin_scope,
            expected_version=existing_log.version,
        )
    assert log_upd_exc.value.code == "APPEND_ONLY_FORBIDDEN"

    with pytest.raises(ValidationDomainError) as log_arch_exc, uow.transaction() as tx:
        tx.maintenance_logs.archive(
            existing_log.id,
            admin_scope,
            expected_version=existing_log.version,
            archived_at=fixed_time,
        )
    assert log_arch_exc.value.code == "APPEND_ONLY_FORBIDDEN"
    assert uow.read_snapshot().revision == 0

    audit_id = uuid4()
    with uow.transaction() as tx:
        new_log = MaintenanceLogRecord(
            id=uuid4(),
            version=1,
            created_at=fixed_time,
            updated_at=fixed_time,
            archived_at=None,
            task_id=existing_log.task_id,
            performed_at=fixed_time,
            author_user_id=admin_scope.user_id,
            note="Исправляющее событие журнала",
            outcome="Уточнено новым событием",
        )
        tx.maintenance_logs.add(new_log, admin_scope)

        assert tx.audit_logs.list(emp_scope) == []
        assert tx.audit_logs.get(audit_id, emp_scope) is None
        with pytest.raises(NotFoundError):
            tx.audit_logs.add(
                AuditRecord(
                    id=uuid4(),
                    version=1,
                    created_at=fixed_time,
                    updated_at=fixed_time,
                    archived_at=None,
                    actor_id=employee.id,
                    action="forged",
                    entity_type="branch",
                    entity_id=employee.branch_ids[0],
                    before=None,
                    after=None,
                    request_id=uuid4(),
                    timestamp=fixed_time,
                ),
                emp_scope,
            )

        tx.append_audit(
            AuditRecord(
                id=audit_id,
                version=1,
                created_at=fixed_time,
                updated_at=fixed_time,
                archived_at=None,
                actor_id=employee.id,
                action="reading.create",
                entity_type="branch",
                entity_id=employee.branch_ids[0],
                before=None,
                after={"value": "1200"},
                request_id=uuid4(),
                timestamp=fixed_time,
            )
        )

    reloaded = uow.read_snapshot()
    assert any(
        log.id == existing_log.id and log.note == existing_log.note
        for log in reloaded.maintenance_logs
    )
    assert len(reloaded.maintenance_logs) == len(snapshot.maintenance_logs) + 1
    assert len(reloaded.audit_logs) == 1

    persisted_audit = reloaded.audit_logs[0]
    with pytest.raises(ValidationDomainError) as audit_upd_exc, uow.transaction() as tx:
        tx.audit_logs.update(
            replace(persisted_audit, action="tampered"),
            admin_scope,
            expected_version=persisted_audit.version,
        )
    assert audit_upd_exc.value.code == "APPEND_ONLY_FORBIDDEN"

    with pytest.raises(ValidationDomainError) as audit_arch_exc, uow.transaction() as tx:
        tx.audit_logs.archive(
            persisted_audit.id,
            admin_scope,
            expected_version=persisted_audit.version,
            archived_at=fixed_time,
        )
    assert audit_arch_exc.value.code == "APPEND_ONLY_FORBIDDEN"

    session_id = uuid4()
    with uow.transaction() as tx:
        sess = SessionRecord(
            id=session_id,
            version=1,
            created_at=fixed_time,
            updated_at=fixed_time,
            archived_at=None,
            token_hash="hash-1",
            user_id=employee.id,
            expires_at=fixed_time + timedelta(hours=8),
            revoked_at=None,
        )
        tx.sessions.add(sess, admin_scope)
        revoked = tx.sessions.update(
            replace(sess, revoked_at=fixed_time + timedelta(minutes=5)),
            admin_scope,
            expected_version=1,
        )
        assert revoked.version == 2
        with pytest.raises(ValidationDomainError) as sess_arch_exc:
            tx.sessions.archive(
                session_id,
                admin_scope,
                expected_version=2,
                archived_at=fixed_time,
            )
        assert sess_arch_exc.value.code == "ARCHIVE_FORBIDDEN"


@pytest.mark.storage
def test_b5_recursive_freeze_no_caller_aliasing_and_roundtrip(tmp_path: Path) -> None:
    state_file = tmp_path / "demo-state.json"
    fixed_time = parse_utc_datetime("2026-11-25T09:00:00Z")
    snapshot, _ = build_seed_snapshot(as_of=fixed_time)
    uow = JsonUnitOfWork(state_file, clock=FixedClock(fixed_time))
    uow.write_initial_snapshot(snapshot)
    admin_scope = _make_global_scope(snapshot)

    frozen = freeze_mapping({"items": [{"label": "original"}], "flags": [True, False]})
    assert frozen is not None
    with pytest.raises(TypeError):
        frozen["items"][0]["label"] = "MUTATED"
    with pytest.raises(AttributeError):
        frozen["flags"].append(True)

    caller_before = {"items": [{"label": "original"}], "meta": {"count": 1}}
    caller_response = {"created": [{"id": "1", "nested": {"ok": True}}]}
    caller_rows = [{"meter_id": str(snapshot.meters[0].id), "tags": ["a", "b"]}]
    caller_result = {"summary": {"valid": 1}}

    audit = AuditRecord(
        id=uuid4(),
        version=1,
        created_at=fixed_time,
        updated_at=fixed_time,
        archived_at=None,
        actor_id=admin_scope.user_id,
        action="branch.update",
        entity_type="branch",
        entity_id=snapshot.branches[0].id,
        before=caller_before,
        after=None,
        request_id=uuid4(),
        timestamp=fixed_time,
    )
    idemp = IdempotencyRecord(
        id=uuid4(),
        version=1,
        created_at=fixed_time,
        updated_at=fixed_time,
        archived_at=None,
        principal_id=admin_scope.user_id,
        route="POST:/api/v1/branches",
        key=str(uuid4()),
        request_hash="hash-nested",
        status_code=201,
        response=caller_response,
        expires_at=fixed_time + timedelta(hours=24),
    )
    preview = ImportPreviewRecord(
        id=uuid4(),
        version=1,
        created_at=fixed_time,
        updated_at=fixed_time,
        archived_at=None,
        owner_id=admin_scope.user_id,
        scope_revision=1,
        file_hash="file-hash",
        normalized_rows=caller_rows,
        errors=[],
        expires_at=fixed_time + timedelta(minutes=30),
        state=ImportPreviewState.COMMITTED,
        result=caller_result,
    )

    caller_before["items"][0]["label"] = "CALLER_MUTATED"
    caller_response["created"][0]["nested"]["ok"] = False
    caller_rows[0]["tags"].append("mutated")
    caller_result["summary"]["valid"] = 999

    with uow.transaction() as tx:
        tx.append_audit(audit)
        tx.save_idempotency_record(idemp)
        tx.import_previews.add(preview, admin_scope)
        in_tx_snap = tx.snapshot()
        assert in_tx_snap.audit_logs[0].before["items"][0]["label"] == "original"
        assert in_tx_snap.idempotency_records[0].response["created"][0]["nested"]["ok"] is True
        assert in_tx_snap.import_previews[0].normalized_rows[0]["tags"] == ("a", "b")
        assert in_tx_snap.import_previews[0].result["summary"]["valid"] == 1

    reloaded = uow.read_snapshot()
    assert reloaded.audit_logs[0].before["items"][0]["label"] == "original"
    assert reloaded.idempotency_records[0].response["created"][0]["nested"]["ok"] is True
    assert reloaded.import_previews[0].normalized_rows[0]["tags"] == ("a", "b")
    assert reloaded.import_previews[0].result["summary"]["valid"] == 1

    with pytest.raises(TypeError):
        reloaded.audit_logs[0].before["items"][0]["label"] = "MUTATED_IN_SNAPSHOT"
    with pytest.raises(TypeError):
        reloaded.idempotency_records[0].response["created"][0]["nested"]["ok"] = False
    with pytest.raises(TypeError):
        reloaded.import_previews[0].result["summary"]["valid"] = 0
