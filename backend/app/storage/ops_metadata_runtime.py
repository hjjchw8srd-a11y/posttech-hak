import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

from app.domain.common import (
    ConflictError,
    StaleVersionError,
    StorageBusyError,
    StorageCorruptedError,
)
from app.storage.json_uow import write_snapshot_payload_atomically
from app.storage.migrate_ops_metadata import (
    insert_metadata,
    metadata_digest,
    project_metadata,
    read_metadata,
)

LOCK_ID = 169170217
PROTECTED_COLLECTIONS = ("audit_logs", "idempotency_records")
METADATA_COLLECTIONS = ("branches", "users", "media")


def split_payload(payload: bytes) -> tuple[int, bytes, dict, dict[str, list[tuple]]]:
    source = json.loads(payload)
    rows = project_metadata(source)
    collections = source["collections"]
    protected = {name: collections.pop(name) for name in PROTECTED_COLLECTIONS}
    for name in METADATA_COLLECTIONS:
        del collections[name]
    return source["revision"], encode_json(source), protected, rows


def encode_json(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(
        "utf-8"
    )


def restore_payload(overlay: bytes, protected: dict, rows: dict[str, list[tuple]]) -> bytes:
    assignments: dict[str, list[str]] = {}
    photos: dict[str, list[str]] = {}
    for branch_id, user_id, _ in sorted(rows["responsibles"], key=lambda item: (item[0], item[2])):
        assignments.setdefault(branch_id, []).append(user_id)
    linked_photos = [item for item in rows["photos"] if item[2] is not None]
    for photo_id, branch_id, _, _ in sorted(linked_photos, key=lambda item: (item[1], item[2])):
        photos.setdefault(branch_id, []).append(photo_id)
    source = json.loads(overlay)
    source["collections"].update(
        users=[row[1] for row in sorted(rows["users"])],
        branches=[
            record
            | {
                "responsible_user_ids": assignments.get(branch_id, []),
                "photo_ids": photos.get(branch_id, []),
            }
            for branch_id, _, record in sorted(rows["branches"])
        ],
        media=[row[3] for row in sorted(rows["photos"])],
        **protected,
    )
    return encode_json(source)


class OpsMetadataRuntime:
    def __init__(self, dsn: str, state_file: Path) -> None:
        self._dsn = dsn
        self._directory = state_file.with_name(f"{state_file.stem}.postgres-overlay")

    @contextmanager
    def _transaction(self, *, exclusive: bool):
        try:
            import psycopg
        except ModuleNotFoundError as exc:
            raise StorageBusyError(
                "METADATA_DRIVER_UNAVAILABLE", "Установите клиент psycopg для метаданных."
            ) from exc
        lock = (
            "SELECT pg_advisory_xact_lock(%s)"
            if exclusive
            else "SELECT pg_advisory_xact_lock_shared(%s)"
        )
        try:
            with (
                psycopg.connect(self._dsn, connect_timeout=5) as connection,
                connection.cursor() as cursor,
            ):
                cursor.execute("SET LOCAL statement_timeout = '15s'")
                cursor.execute(lock, (LOCK_ID,))
                yield cursor
        except psycopg.Error as exc:
            raise StorageBusyError(
                "METADATA_DB_UNAVAILABLE", "Хранилище метаданных PostgreSQL недоступно."
            ) from exc

    def _overlay_path(self, revision: int) -> Path:
        return self._directory / f"slot-{revision % 2}.json"

    @staticmethod
    def _head(cursor):
        cursor.execute(
            "SELECT revision, overlay_sha256, metadata_sha256, protected_records "
            "FROM ops_metadata.snapshot_head WHERE singleton"
        )
        return cursor.fetchone()

    @staticmethod
    def _write_head(cursor, revision: int, overlay: bytes, digest: str, protected: dict) -> None:
        from psycopg.types.json import Jsonb

        cursor.execute(
            "INSERT INTO ops_metadata.snapshot_head "
            "(revision, overlay_sha256, metadata_sha256, protected_records) VALUES (%s,%s,%s,%s) "
            "ON CONFLICT (singleton) DO UPDATE SET revision=EXCLUDED.revision, "
            "overlay_sha256=EXCLUDED.overlay_sha256, metadata_sha256=EXCLUDED.metadata_sha256, "
            "protected_records=EXCLUDED.protected_records",
            (revision, hashlib.sha256(overlay).hexdigest(), digest, Jsonb(protected)),
        )

    def initialize(self, payload: bytes) -> None:
        revision, overlay, protected, rows = split_payload(payload)
        digest = metadata_digest(rows)
        with self._transaction(exclusive=True) as cursor:
            cursor.execute(
                (Path(__file__).with_name("migrations") / "002_ops_runtime.sql").read_text(
                    encoding="utf-8"
                )
            )
            head = self._head(cursor)
            if head is not None:
                raise ConflictError("METADATA_DB_INITIALIZED", "PostgreSQL уже подключён к снимку.")
            if metadata_digest(read_metadata(cursor)) != digest:
                raise StorageCorruptedError(
                    "METADATA_SOURCE_MISMATCH", "Содержимое PostgreSQL отличается от снимка."
                )
            write_snapshot_payload_atomically(self._overlay_path(revision), overlay)
            self._write_head(cursor, revision, overlay, digest, protected)

    def read(self) -> bytes:
        with self._transaction(exclusive=False) as cursor:
            head = self._head(cursor)
            if head is None:
                raise StorageCorruptedError(
                    "METADATA_NOT_INITIALIZED", "Сначала выполните активацию переноса метаданных."
                )
            revision, expected_sha, digest, protected = head
            try:
                overlay = self._overlay_path(revision).read_bytes()
            except OSError as exc:
                raise StorageCorruptedError(
                    "METADATA_OVERLAY_MISSING", "Файл данных для текущей ревизии не найден."
                ) from exc
            rows = read_metadata(cursor)
            if (
                hashlib.sha256(overlay).hexdigest() != expected_sha
                or metadata_digest(rows) != digest
            ):
                raise StorageCorruptedError(
                    "METADATA_REVISION_MISMATCH", "Нарушена целостность ревизии метаданных."
                )
            return restore_payload(overlay, protected, rows)

    def write(self, payload: bytes) -> None:
        revision, overlay, protected, rows = split_payload(payload)
        digest = metadata_digest(rows)
        with self._transaction(exclusive=True) as cursor:
            head = self._head(cursor)
            if head is None or head[0] + 1 != revision:
                raise StaleVersionError("STALE_REVISION", "Ревизия PostgreSQL изменилась.")
            if digest != head[2]:
                cursor.execute(
                    "DELETE FROM ops_metadata.responsibles; DELETE FROM ops_metadata.photos; "
                    "DELETE FROM ops_metadata.branches; DELETE FROM ops_metadata.users"
                )
                insert_metadata(cursor, rows)
            write_snapshot_payload_atomically(self._overlay_path(revision), overlay)
            self._write_head(cursor, revision, overlay, digest, protected)
