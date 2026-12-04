from __future__ import annotations

import errno
import json
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import portalocker

from app.domain.clock import Clock, SystemClock
from app.domain.common import (
    AuditRecord,
    BranchRecord,
    BranchTypeRecord,
    ConflictError,
    ContractorRecord,
    CustomFieldRecord,
    CustomFieldValueRecord,
    DomainError,
    EngineeringRecord,
    EquipmentRecord,
    EquipmentTypeRecord,
    IdempotencyConflictError,
    IdempotencyRecord,
    ImportPreviewRecord,
    MaintenanceLogRecord,
    MaintenanceTypeRecord,
    MediaRecord,
    MeterRecord,
    MonthlyReceiptRecord,
    NotFoundError,
    NotificationRecord,
    ReadingRecord,
    ReadSnapshot,
    RegionRecord,
    ResourceTypeRecord,
    RoleRecord,
    ServiceRequestRecord,
    SessionRecord,
    SettlementRecord,
    SnapshotQuotaExceededError,
    StaleVersionError,
    StorageBusyError,
    StorageCorruptedError,
    TariffRecord,
    TaskRecord,
    UserRecord,
    VisitorRecord,
)
from app.domain.repository import (
    AppendOnlyRepository,
    Repository,
    UnitOfWork,
    UnitOfWorkTransaction,
)
from app.repositories import (
    MutableSnapshotState,
    SnapshotCollectionRepository,
    allow_admin_only,
    allow_all,
    allow_branch,
    allow_branch_child,
    allow_custom_field_value,
    allow_import_preview,
    allow_maintenance_log,
    allow_notification,
    allow_reading,
    allow_region,
    allow_settlement,
    allow_user,
)
from app.storage.codec import (
    decode_snapshot,
    decode_snapshot_bytes,
    encode_snapshot_bytes,
    snapshot_to_dict,
)
from app.storage.dataset_base import DATASET_ARCHIVE_NAME, DATASET_SEED_VERSION, DatasetBase
from app.storage.postgres_credentials import PostgresCredentialStore, require_credentials_database
from app.storage.validator import (
    validate_snapshot,
    validate_snapshot_changes,
    validate_snapshot_for_write,
)

if TYPE_CHECKING:
    from app.storage.ops_metadata_runtime import OpsMetadataRuntime

MAX_SNAPSHOT_BYTES = 25 * 1024 * 1024
DEFAULT_LOCK_TIMEOUT_SECONDS = 5.0
LOCK_CHECK_INTERVAL_SECONDS = 0.05
UNSUPPORTED_SHARED_ERRNOS = frozenset(
    code
    for name in ("ENOSYS", "EINVAL", "EOPNOTSUPP", "ENOTSUP")
    if (code := getattr(errno, name, None)) is not None
)


def fsync_directory_if_posix(directory: Path) -> None:
    if os.name != "posix":
        return
    dir_fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def write_bytes_durably(target_path: Path, payload: bytes) -> None:
    with target_path.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())


def backup_path_for(state_file: Path) -> Path:
    return state_file.with_name(f"{state_file.stem}.backup.json")


def lock_path_for(state_file: Path) -> Path:
    return state_file.parent / "state.lock"


def _is_unsupported_shared_lock_error(exc: BaseException) -> bool:
    current: BaseException | None = exc
    visited: set[int] = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        if isinstance(current, NotImplementedError):
            return True
        if isinstance(current, OSError) and current.errno in UNSUPPORTED_SHARED_ERRNOS:
            return True
        for arg in getattr(current, "args", ()):
            if isinstance(arg, NotImplementedError):
                return True
            if isinstance(arg, OSError) and arg.errno in UNSUPPORTED_SHARED_ERRNOS:
                return True
        current = current.__cause__
    return False


def _acquire_lock_handle(
    lock_file: Path,
    *,
    exclusive: bool,
    timeout_seconds: float,
) -> portalocker.Lock:
    flags = (
        portalocker.LOCK_EX | portalocker.LOCK_NB
        if exclusive
        else portalocker.LOCK_SH | portalocker.LOCK_NB
    )
    lock = portalocker.Lock(
        str(lock_file),
        mode="a+",
        timeout=timeout_seconds,
        check_interval=LOCK_CHECK_INTERVAL_SECONDS,
        flags=flags,
    )
    try:
        lock.acquire()
        return lock
    except (portalocker.exceptions.LockException, NotImplementedError, OSError) as exc:
        if not exclusive and _is_unsupported_shared_lock_error(exc):
            fallback_lock = portalocker.Lock(
                str(lock_file),
                mode="a+",
                timeout=timeout_seconds,
                check_interval=LOCK_CHECK_INTERVAL_SECONDS,
                flags=portalocker.LOCK_EX | portalocker.LOCK_NB,
            )
            try:
                fallback_lock.acquire()
                return fallback_lock
            except portalocker.exceptions.LockException as lock_exc:
                raise StorageBusyError(
                    "STORAGE_BUSY",
                    "Хранилище временно занято другой операцией.",
                ) from lock_exc
        if isinstance(exc, portalocker.exceptions.LockException):
            raise StorageBusyError(
                "STORAGE_BUSY",
                "Хранилище временно занято другой операцией.",
            ) from exc
        raise


@contextmanager
def acquire_file_lock(
    state_file: Path,
    *,
    exclusive: bool,
    timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> Iterator[None]:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    lock_file = lock_path_for(state_file)
    lock = _acquire_lock_handle(
        lock_file,
        exclusive=exclusive,
        timeout_seconds=timeout_seconds,
    )
    try:
        yield
    finally:
        lock.release()


def load_and_validate_snapshot(
    state_file: Path, dataset_base: DatasetBase | None = None
) -> ReadSnapshot:
    if not state_file.exists():
        raise NotFoundError("SNAPSHOT_NOT_FOUND", "Файл снимка состояния не найден.")
    return decode_and_validate_snapshot(state_file.read_bytes(), dataset_base)


def decode_and_validate_snapshot(
    raw_bytes: bytes, dataset_base: DatasetBase | None
) -> ReadSnapshot:
    snapshot = decode_snapshot_bytes(raw_bytes)
    if dataset_base is not None:
        snapshot = dataset_base.merge(snapshot)
    elif snapshot.seed_version == DATASET_SEED_VERSION:
        raise StorageCorruptedError(
            "DATASET_INDEX_REQUIRED",
            f"Для снимка поставки 2.1 нужен файл {DATASET_ARCHIVE_NAME} рядом со снимком "
            "или путь к индексу в DATASET_INDEX.",
        )
    try:
        validate_snapshot(snapshot)
    except DomainError as exc:
        if isinstance(exc, StorageBusyError):
            raise
        raise StorageCorruptedError(
            "STORAGE_CORRUPTED",
            f"Нарушена целостность файла снимка состояния: {exc.message}",
        ) from exc
    return snapshot


def write_snapshot_payload_atomically(
    state_file: Path,
    payload: bytes,
    *,
    max_snapshot_bytes: int = MAX_SNAPSHOT_BYTES,
    crash_before_replace_hook: Callable[[Path], None] | None = None,
) -> None:
    if len(payload) > max_snapshot_bytes:
        raise SnapshotQuotaExceededError(
            "SNAPSHOT_QUOTA_EXCEEDED",
            "Превышен лимит размера снимка JSON (25 МБ). Заархивируйте устаревшие записи.",
        )

    state_file.parent.mkdir(parents=True, exist_ok=True)
    backup_file = backup_path_for(state_file)
    temp_main = state_file.with_name(f"{state_file.name}.{os.getpid()}.{uuid4().hex}.tmp")
    temp_backup = state_file.with_name(f"{state_file.stem}.backup.{os.getpid()}.{uuid4().hex}.tmp")

    try:
        write_bytes_durably(temp_main, payload)

        if state_file.exists():
            previous_bytes = state_file.read_bytes()
            write_bytes_durably(temp_backup, previous_bytes)
            os.replace(temp_backup, backup_file)

        if crash_before_replace_hook is not None:
            crash_before_replace_hook(temp_main)

        os.replace(temp_main, state_file)
        fsync_directory_if_posix(state_file.parent)
    except Exception:
        for orphan in (temp_backup, temp_main):
            if orphan.exists():
                with suppress(OSError):
                    orphan.unlink()
        raise


def write_snapshot_atomically(
    state_file: Path,
    snapshot: ReadSnapshot,
    *,
    max_snapshot_bytes: int = MAX_SNAPSHOT_BYTES,
    crash_before_replace_hook: Callable[[Path], None] | None = None,
) -> None:
    payload = validate_snapshot_for_write(snapshot)
    write_snapshot_payload_atomically(
        state_file,
        payload,
        max_snapshot_bytes=max_snapshot_bytes,
        crash_before_replace_hook=crash_before_replace_hook,
    )


class JsonTransaction(UnitOfWorkTransaction):
    def __init__(
        self,
        base_snapshot: ReadSnapshot,
        clock: Clock,
        on_commit: Callable[[bytes, ReadSnapshot], None],
        encode_candidate: Callable[[ReadSnapshot], bytes] = validate_snapshot_for_write,
    ) -> None:
        self._base_snapshot = base_snapshot
        self._clock = clock
        self._on_commit = on_commit
        self._encode_candidate = encode_candidate
        self._state = MutableSnapshotState.from_snapshot(base_snapshot)
        self._committed_snapshot: ReadSnapshot | None = None
        self._roles = SnapshotCollectionRepository[RoleRecord](
            self._state, "roles", allow_all, archivable=False
        )
        self._users = SnapshotCollectionRepository[UserRecord](self._state, "users", allow_user)
        self._regions = SnapshotCollectionRepository[RegionRecord](
            self._state, "regions", allow_region
        )
        self._settlements = SnapshotCollectionRepository[SettlementRecord](
            self._state, "settlements", allow_settlement
        )
        self._branch_types = SnapshotCollectionRepository[BranchTypeRecord](
            self._state, "branch_types", allow_all
        )
        self._equipment_types = SnapshotCollectionRepository[EquipmentTypeRecord](
            self._state, "equipment_types", allow_all
        )
        self._resource_types = SnapshotCollectionRepository[ResourceTypeRecord](
            self._state, "resource_types", allow_all
        )
        self._maintenance_types = SnapshotCollectionRepository[MaintenanceTypeRecord](
            self._state, "maintenance_types", allow_all
        )
        self._contractors = SnapshotCollectionRepository[ContractorRecord](
            self._state, "contractors", allow_all
        )
        self._branches = SnapshotCollectionRepository[BranchRecord](
            self._state, "branches", allow_branch
        )
        self._equipment = SnapshotCollectionRepository[EquipmentRecord](
            self._state, "equipment", allow_branch_child
        )
        self._meters = SnapshotCollectionRepository[MeterRecord](
            self._state, "meters", allow_branch_child
        )
        self._meter_readings = SnapshotCollectionRepository[ReadingRecord](
            self._state, "meter_readings", allow_reading
        )
        self._tariffs = SnapshotCollectionRepository[TariffRecord](
            self._state, "tariffs", allow_branch_child
        )
        self.monthly_receipts = SnapshotCollectionRepository[MonthlyReceiptRecord](
            self._state, "monthly_receipts", allow_branch_child, archivable=False
        )
        self._visitor_statistics = SnapshotCollectionRepository[VisitorRecord](
            self._state, "visitor_statistics", allow_branch_child
        )
        self.service_requests = SnapshotCollectionRepository[ServiceRequestRecord](
            self._state, "service_requests", allow_branch_child
        )
        self.engineering_records = SnapshotCollectionRepository[EngineeringRecord](
            self._state, "engineering_records", allow_branch_child
        )
        self._maintenance_tasks = SnapshotCollectionRepository[TaskRecord](
            self._state, "maintenance_tasks", allow_branch_child
        )
        self._maintenance_logs = SnapshotCollectionRepository[MaintenanceLogRecord](
            self._state,
            "maintenance_logs",
            allow_maintenance_log,
            archivable=False,
            append_only=True,
        )
        self._custom_field_definitions = SnapshotCollectionRepository[CustomFieldRecord](
            self._state, "custom_field_definitions", allow_all
        )
        self._custom_field_values = SnapshotCollectionRepository[CustomFieldValueRecord](
            self._state, "custom_field_values", allow_custom_field_value
        )
        self._notifications = SnapshotCollectionRepository[NotificationRecord](
            self._state, "notifications", allow_notification
        )
        self._audit_logs = SnapshotCollectionRepository[AuditRecord](
            self._state,
            "audit_logs",
            allow_admin_only,
            archivable=False,
            append_only=True,
        )
        self._sessions = SnapshotCollectionRepository[SessionRecord](
            self._state, "sessions", allow_all, archivable=False
        )
        self._import_previews = SnapshotCollectionRepository[ImportPreviewRecord](
            self._state, "import_previews", allow_import_preview, archivable=False
        )
        self._media = SnapshotCollectionRepository[MediaRecord](
            self._state, "media", allow_branch_child
        )

    @property
    def base_revision(self) -> int:
        return self._base_snapshot.revision

    @property
    def roles(self) -> Repository[RoleRecord]:
        return self._roles

    @property
    def users(self) -> Repository[UserRecord]:
        return self._users

    @property
    def regions(self) -> Repository[RegionRecord]:
        return self._regions

    @property
    def settlements(self) -> Repository[SettlementRecord]:
        return self._settlements

    @property
    def branch_types(self) -> Repository[BranchTypeRecord]:
        return self._branch_types

    @property
    def equipment_types(self) -> Repository[EquipmentTypeRecord]:
        return self._equipment_types

    @property
    def resource_types(self) -> Repository[ResourceTypeRecord]:
        return self._resource_types

    @property
    def maintenance_types(self) -> Repository[MaintenanceTypeRecord]:
        return self._maintenance_types

    @property
    def contractors(self) -> Repository[ContractorRecord]:
        return self._contractors

    @property
    def branches(self) -> Repository[BranchRecord]:
        return self._branches

    @property
    def equipment(self) -> Repository[EquipmentRecord]:
        return self._equipment

    @property
    def meters(self) -> Repository[MeterRecord]:
        return self._meters

    @property
    def meter_readings(self) -> Repository[ReadingRecord]:
        return self._meter_readings

    @property
    def tariffs(self) -> Repository[TariffRecord]:
        return self._tariffs

    @property
    def visitor_statistics(self) -> Repository[VisitorRecord]:
        return self._visitor_statistics

    @property
    def maintenance_tasks(self) -> Repository[TaskRecord]:
        return self._maintenance_tasks

    @property
    def maintenance_logs(self) -> AppendOnlyRepository[MaintenanceLogRecord]:
        return self._maintenance_logs

    @property
    def custom_field_definitions(self) -> Repository[CustomFieldRecord]:
        return self._custom_field_definitions

    @property
    def custom_field_values(self) -> Repository[CustomFieldValueRecord]:
        return self._custom_field_values

    @property
    def notifications(self) -> Repository[NotificationRecord]:
        return self._notifications

    @property
    def audit_logs(self) -> AppendOnlyRepository[AuditRecord]:
        return self._audit_logs

    @property
    def sessions(self) -> Repository[SessionRecord]:
        return self._sessions

    @property
    def import_previews(self) -> Repository[ImportPreviewRecord]:
        return self._import_previews

    @property
    def media(self) -> Repository[MediaRecord]:
        return self._media

    def snapshot(self) -> ReadSnapshot:
        return self._state.to_snapshot()

    def append_audit(self, record: AuditRecord) -> AuditRecord:
        self._state.assert_open()
        if any(existing.id == record.id for existing in self._state.audit_logs):
            raise ConflictError(
                "DUPLICATE_ID", "Запись аудита с таким идентификатором уже существует."
            )
        self._state.audit_logs.append(record)
        self._state.dirty = True
        return record

    def get_idempotency_record(
        self,
        principal_id: UUID,
        route: str,
        key: str,
    ) -> IdempotencyRecord | None:
        now = self._clock.now()
        for record in self._state.idempotency_records:
            if (
                record.principal_id == principal_id
                and record.route == route
                and record.key == key
                and record.expires_at > now
            ):
                return record
        return None

    def save_idempotency_record(self, record: IdempotencyRecord) -> None:
        self._state.assert_open()
        now = self._clock.now()
        self._state.idempotency_records = [
            existing
            for existing in self._state.idempotency_records
            if existing.expires_at > now
            and not (
                existing.principal_id == record.principal_id
                and existing.route == record.route
                and existing.key == record.key
            )
        ]
        self._state.idempotency_records.append(record)
        self._state.dirty = True

    def find_or_check_idempotency(
        self,
        principal_id: UUID,
        route: str,
        key: str,
        request_hash: str,
    ) -> IdempotencyRecord | None:
        existing = self.get_idempotency_record(principal_id, route, key)
        if existing is None:
            return None
        if existing.request_hash != request_hash:
            raise IdempotencyConflictError(
                "IDEMPOTENCY_CONFLICT",
                "Ключ идемпотентности уже использован с другим телом запроса.",
            )
        return existing

    def commit(self) -> ReadSnapshot:
        if self._committed_snapshot is not None:
            return self._committed_snapshot
        self._state.assert_open()
        if not self._state.dirty:
            self._state.closed = True
            self._committed_snapshot = self._base_snapshot
            return self._base_snapshot

        now = self._clock.now()
        pruned_idempotency = [
            record for record in self._state.idempotency_records if record.expires_at > now
        ]
        candidate_state = MutableSnapshotState.from_snapshot(
            self._state.to_snapshot(revision_override=self._base_snapshot.revision + 1)
        )
        candidate_state.idempotency_records = pruned_idempotency
        candidate = candidate_state.to_snapshot()
        payload = self._encode_candidate(candidate)
        self._on_commit(payload, candidate)

        self._state.idempotency_records = pruned_idempotency
        self._state.revision = candidate.revision
        self._state.dirty = False
        self._state.closed = True
        self._committed_snapshot = candidate
        return candidate


class JsonUnitOfWork(UnitOfWork):
    def __init__(
        self,
        state_file: Path,
        *,
        clock: Clock | None = None,
        lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
        max_snapshot_bytes: int = MAX_SNAPSHOT_BYTES,
        crash_before_replace_hook: Callable[[Path], None] | None = None,
        dataset_base: DatasetBase | None = None,
        ops_metadata: OpsMetadataRuntime | None = None,
        credentials: PostgresCredentialStore | None = None,
    ) -> None:
        self._state_file = state_file
        self._clock = clock or SystemClock()
        self._lock_timeout_seconds = lock_timeout_seconds
        self._max_snapshot_bytes = max_snapshot_bytes
        self._crash_before_replace_hook = crash_before_replace_hook
        self._dataset_base = dataset_base
        self._ops_metadata = ops_metadata
        self._credentials = credentials
        self._cached: tuple[bytes, ReadSnapshot] | None = None
        self._cache_lock = Lock()

    def _load(self) -> ReadSnapshot:
        if self._ops_metadata is not None:
            payload = self._ops_metadata.read()
        elif not self._state_file.exists():
            return load_and_validate_snapshot(self._state_file, self._dataset_base)
        else:
            payload = self._state_file.read_bytes()
        if self._credentials is not None:
            payload = self._credentials.hydrate(payload)
        else:
            require_credentials_database(payload)
        with self._cache_lock:
            cached = self._cached
            if cached is not None and payload == cached[0]:
                return cached[1]
            loaded = decode_and_validate_snapshot(payload, self._dataset_base)
            self._cached = payload, loaded
            return loaded

    def _encode_candidate(self, snapshot: ReadSnapshot, previous: ReadSnapshot) -> bytes:
        if self._dataset_base is None:
            return validate_snapshot_for_write(snapshot)
        validate_snapshot_changes(snapshot, previous)
        cached = self._cached
        if cached is not None and cached[1] is previous:
            # The cached bytes contain the validated overlay, including previous user edits.
            stored = json.loads(cached[0])["collections"]
            unchanged = {
                name: () for name in stored if getattr(snapshot, name) == getattr(previous, name)
            }
            changes = replace(snapshot, **unchanged)
            document = snapshot_to_dict(self._dataset_base.overlay(changes))
            decode_snapshot(document)
            document["collections"].update({name: stored[name] for name in unchanged})
            return json.dumps(
                document, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
        overlay = self._dataset_base.overlay(snapshot)
        payload = encode_snapshot_bytes(overlay)
        decode_snapshot_bytes(payload)
        return payload

    @property
    def state_file(self) -> Path:
        return self._state_file

    @property
    def dataset_base(self) -> DatasetBase | None:
        return self._dataset_base

    def read_snapshot(self) -> ReadSnapshot:
        with acquire_file_lock(
            self._state_file,
            exclusive=False,
            timeout_seconds=self._lock_timeout_seconds,
        ):
            return self._load()

    @contextmanager
    def transaction(
        self,
        expected_revision: int | None = None,
        expected_versions: Mapping[tuple[str, UUID], int] | None = None,
    ) -> Iterator[JsonTransaction]:
        with acquire_file_lock(
            self._state_file,
            exclusive=True,
            timeout_seconds=self._lock_timeout_seconds,
        ):
            latest = self._load()
            if expected_revision is not None and latest.revision != expected_revision:
                raise StaleVersionError(
                    "STALE_REVISION",
                    "Состояние данных было изменено другой операцией.",
                )
            if expected_versions:
                self._assert_expected_versions(latest, expected_versions)

            def commit_payload(payload: bytes, candidate: ReadSnapshot) -> None:
                if self._credentials is not None:
                    payload = self._credentials.externalize(payload)
                if self._ops_metadata is not None:
                    self._ops_metadata.write(payload)
                    return
                write_snapshot_payload_atomically(
                    self._state_file,
                    payload,
                    max_snapshot_bytes=self._max_snapshot_bytes,
                    crash_before_replace_hook=self._crash_before_replace_hook,
                )
                if self._dataset_base is not None:
                    # The candidate was validated by the encoder before the atomic write.
                    with self._cache_lock:
                        self._cached = payload, replace(
                            candidate, dataset_rounding=self._dataset_base.rounding,
                        )

            tx = JsonTransaction(
                latest, self._clock, commit_payload,
                lambda candidate: self._encode_candidate(candidate, latest),
            )
            try:
                yield tx
                if not tx._state.closed and tx._state.dirty:
                    tx.commit()
            finally:
                tx._state.closed = True

    def write_initial_snapshot(
        self,
        snapshot: ReadSnapshot,
        *,
        allow_overwrite: bool = False,
    ) -> ReadSnapshot:
        if self._ops_metadata is not None:
            raise ConflictError(
                "METADATA_DB_INITIALIZED", "Используйте отдельную команду переноса в PostgreSQL."
            )
        with acquire_file_lock(
            self._state_file,
            exclusive=True,
            timeout_seconds=self._lock_timeout_seconds,
        ):
            backup_file = backup_path_for(self._state_file)
            if not allow_overwrite and (self._state_file.exists() or backup_file.exists()):
                raise ConflictError(
                    "SNAPSHOT_ALREADY_EXISTS",
                    "Хранилище уже инициализировано и не может быть перезаписано.",
                )
            payload = validate_snapshot_for_write(snapshot)
            if self._credentials is not None:
                payload = self._credentials.externalize(payload)
            write_snapshot_payload_atomically(
                self._state_file,
                payload,
                max_snapshot_bytes=self._max_snapshot_bytes,
                crash_before_replace_hook=self._crash_before_replace_hook,
            )
            return snapshot

    def migrate_credentials(self) -> None:
        if self._credentials is None:
            return
        self._credentials.initialize()
        with acquire_file_lock(self._state_file, exclusive=True,
                               timeout_seconds=self._lock_timeout_seconds):
            if self._ops_metadata is not None:
                import json

                original = self._ops_metadata.read()
                migrated = self._credentials.externalize(original)
                if migrated != original:
                    payload = json.loads(migrated)
                    payload["revision"] += 1
                    self._ops_metadata.write(json.dumps(payload, ensure_ascii=False).encode())
            files = [backup_path_for(self._state_file), self._state_file]
            for file in files:
                if not file.is_file():
                    continue
                original = file.read_bytes()
                migrated = self._credentials.externalize(original)
                if migrated == original:
                    continue
                temporary = file.with_name(f"{file.name}.{uuid4().hex}.tmp")
                write_bytes_durably(temporary, migrated)
                os.replace(temporary, file)
                fsync_directory_if_posix(file.parent)

    @staticmethod
    def _assert_expected_versions(
        snapshot: ReadSnapshot,
        expected_versions: Mapping[tuple[str, UUID], int],
    ) -> None:
        for (collection_name, entity_id), expected_ver in expected_versions.items():
            collection = getattr(snapshot, collection_name, None)
            if collection is None:
                raise StaleVersionError(
                    "STALE_VERSION", "Неизвестная коллекция для проверки версии."
                )
            entity = next((item for item in collection if item.id == entity_id), None)
            if entity is None or entity.version != expected_ver:
                raise StaleVersionError("STALE_VERSION", "Версия объекта устарела.")
