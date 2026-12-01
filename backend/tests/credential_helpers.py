from dataclasses import replace
from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from httpx import Response

from app.api.composition import storage_for
from app.domain.common import UserRecord
from app.services.auth import internal_user_scope
from app.services.passwords import hash_password

TEMPORARY_PASSWORD = token_urlsafe(24)
PERSONAL_PASSWORD = token_urlsafe(24)


def new_credentials() -> dict[str, str]:
    return {"login": f"test-{uuid4().hex}", "temporary_password": TEMPORARY_PASSWORD}


def fixture_users(client: TestClient) -> tuple[UserRecord, ...]:
    state = client.app.state
    uow = getattr(state, "uow", None) or storage_for(state.settings, state.clock)
    return uow.read_snapshot().users


def provision_profile(client: TestClient, user_id: UUID | str) -> UserRecord:
    state = client.app.state
    user_id = UUID(str(user_id))
    uow = getattr(state, "uow", None) or storage_for(state.settings, state.clock)
    user = next(user for user in uow.read_snapshot().users if user.id == user_id)
    if user.login is not None:
        return user
    with uow.transaction() as tx:
        profile = next(user for user in tx.snapshot().users if user.id == user_id)
        if profile.login is not None:
            return profile
        account = tx.users.update(
            replace(
                profile, login=f"test-{profile.id.hex}",
                password_hash=hash_password(PERSONAL_PASSWORD),
            ),
            internal_user_scope(profile),
            expected_version=profile.version,
        )
        tx.commit()
        return account


def login_for(
    client: TestClient, user_id: UUID | str, headers: dict[str, str] | None = None,
) -> Response:
    user = provision_profile(client, user_id)
    headers = headers or {"Origin": client.app.state.settings.allowed_origins[0]}
    password = TEMPORARY_PASSWORD if user.must_change_password else PERSONAL_PASSWORD
    result = client.post(
        "/api/v1/auth/session", headers=headers, json={"login": user.login, "password": password}
    )
    if result.is_success and user.must_change_password:
        return client.put(
            "/api/v1/auth/password", headers=headers,
            json={"current_password": password, "new_password": PERSONAL_PASSWORD},
        )
    return result
