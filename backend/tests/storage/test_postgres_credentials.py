import json
import os
from uuid import uuid4

import pytest

from app.domain.common import StorageBusyError, StorageCorruptedError
from app.services.passwords import hash_password, verify_password
from app.storage.postgres_credentials import (
    PostgresCredentialStore,
    require_credentials_database,
)


def test_references_require_database_and_legacy_payload_remains_readable():
    require_credentials_database(b'{"collections":{"users":[]}}')
    payload = json.dumps(
        {"collections": {"users": [{"password_hash": f"pgref:{uuid4()}"}]}}
    ).encode()
    with pytest.raises(StorageBusyError, match="Настройте"):
        require_credentials_database(payload)


@pytest.mark.skipif(
    not os.environ.get("AUTH_TEST_DATABASE_DSN"),
    reason="Требуется отдельная тестовая PostgreSQL-база",
)
def test_postgres_hash_migration_and_immutable_references(tmp_path):
    store = PostgresCredentialStore(os.environ["AUTH_TEST_DATABASE_DSN"], tmp_path / "state.json")
    store.initialize()
    user_id = str(uuid4())
    password = "test-password-" + uuid4().hex
    original_hash = hash_password(password)
    raw = json.dumps(
        {"collections": {"users": [{"id": user_id, "password_hash": original_hash}]}}
    ).encode()
    external = store.externalize(raw)
    assert original_hash.encode() not in external
    assert password.encode() not in external
    assert b"pgref:" in external
    assert store.externalize(raw) == external
    restored = json.loads(store.hydrate(external))["collections"]["users"][0]
    assert verify_password(password, restored["password_hash"])
    changed = json.loads(raw)
    changed["collections"]["users"][0]["password_hash"] = hash_password("new-" + password)
    newer = store.externalize(json.dumps(changed).encode())
    assert newer != external
    assert (
        json.loads(store.hydrate(external))["collections"]["users"][0]["password_hash"]
        == original_hash
    )
    wrong_user = json.loads(external)
    wrong_user["collections"]["users"][0]["id"] = str(uuid4())
    with pytest.raises(StorageCorruptedError):
        store.hydrate(json.dumps(wrong_user).encode())
