import json
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from app.domain.common import StorageBusyError, StorageCorruptedError

REFERENCE_PREFIX = "pgref:"
SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_credentials (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL,
    namespace TEXT NOT NULL,
    password_hash TEXT NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
    hash_fingerprint TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(namespace, user_id, hash_fingerprint)
);
CREATE INDEX IF NOT EXISTS auth_credentials_user ON auth_credentials(user_id);
"""


def users_in(payload):
    return payload.get("collections", {}).get("users", [])


def encode(payload):
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


class PostgresCredentialStore:
    def __init__(self, dsn: str, state_file: Path):
        self._dsn = dsn
        self.namespace = sha256(str(state_file.resolve()).encode()).hexdigest()

    def connect(self):
        try:
            import psycopg

            return psycopg.connect(
                self._dsn, connect_timeout=5, options="-c statement_timeout=15000"
            )
        except Exception as exc:
            raise StorageBusyError(
                "AUTH_DB_UNAVAILABLE", "База учётных данных PostgreSQL недоступна."
            ) from exc

    def initialize(self):
        try:
            with self.connect() as connection:
                connection.execute(SCHEMA)
        except StorageBusyError:
            raise
        except Exception as exc:
            raise StorageBusyError(
                "AUTH_DB_UNAVAILABLE", "Не удалось подготовить базу учётных данных."
            ) from exc

    def externalize(self, raw: bytes) -> bytes:
        payload = json.loads(raw)
        users = [
            u
            for u in users_in(payload)
            if u.get("password_hash") and not u["password_hash"].startswith(REFERENCE_PREFIX)
        ]
        if not users:
            return raw
        try:
            with self.connect() as connection:
                for user in users:
                    password_hash = user["password_hash"]
                    fingerprint = sha256(password_hash.encode()).hexdigest()
                    row = connection.execute(
                        """INSERT INTO auth_credentials
                        (id,user_id,namespace,password_hash,hash_fingerprint) VALUES(%s,%s,%s,%s,%s)
                        ON CONFLICT(namespace,user_id,hash_fingerprint) DO UPDATE
                        SET hash_fingerprint=EXCLUDED.hash_fingerprint RETURNING id""",
                        (uuid4(), UUID(user["id"]), self.namespace, password_hash, fingerprint),
                    ).fetchone()
                    user["password_hash"] = REFERENCE_PREFIX + str(row[0])
        except StorageBusyError:
            raise
        except Exception as exc:
            raise StorageBusyError(
                "AUTH_DB_WRITE_FAILED", "Не удалось сохранить учётные данные."
            ) from exc
        return encode(payload)

    def hydrate(self, raw: bytes) -> bytes:
        payload = json.loads(raw)
        references = [
            u
            for u in users_in(payload)
            if (u.get("password_hash") or "").startswith(REFERENCE_PREFIX)
        ]
        if not references:
            return raw
        try:
            ids = [UUID(u["password_hash"].removeprefix(REFERENCE_PREFIX)) for u in references]
            with self.connect() as connection:
                rows = connection.execute(
                    "SELECT id,user_id,password_hash FROM auth_credentials WHERE id=ANY(%s)", (ids,)
                ).fetchall()
            saved = {str(row[0]): (str(row[1]), row[2]) for row in rows}
            for user in references:
                record = saved.get(user["password_hash"].removeprefix(REFERENCE_PREFIX))
                if record is None or record[0] != user["id"]:
                    raise StorageCorruptedError(
                        "AUTH_CREDENTIAL_MISSING", "Учётные данные отсутствуют в PostgreSQL."
                    )
                user["password_hash"] = record[1]
        except (StorageBusyError, StorageCorruptedError):
            raise
        except Exception as exc:
            raise StorageBusyError(
                "AUTH_DB_UNAVAILABLE", "Не удалось прочитать учётные данные."
            ) from exc
        return encode(payload)


def require_credentials_database(raw: bytes):
    if REFERENCE_PREFIX.encode() not in raw:
        return
    if any(
        (u.get("password_hash") or "").startswith(REFERENCE_PREFIX)
        for u in users_in(json.loads(raw))
    ):
        raise StorageBusyError("AUTH_DB_REQUIRED", "Настройте AUTH_DATABASE_DSN для входа.")
