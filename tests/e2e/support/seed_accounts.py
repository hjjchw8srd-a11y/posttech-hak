import os
from dataclasses import replace

from app.api.composition import storage_for
from app.config import Settings
from app.domain.clock import SystemClock
from app.seed.demo_users import ensure_demo_engineer
from app.services.auth import can_sign_in, internal_user_scope
from app.services.passwords import hash_password

settings = Settings()
clock = SystemClock()
uow = storage_for(settings, clock)
ensure_demo_engineer(uow, clock.now())
password = os.environ["POSTCODE_TEST_PASSWORD"]
with uow.transaction() as tx:
    snapshot = tx.snapshot()
    indices = {}
    for user in snapshot.users:
        if not can_sign_in(user, snapshot):
            continue
        role = user.role_code.value
        indices[role] = indices.get(role, 0) + 1
        login = f"e2e-{role}-{indices[role]}"
        tx.users.update(
            replace(user, login=login, password_hash=hash_password(password), must_change_password=False),
            internal_user_scope(user),
            expected_version=user.version,
        )
    tx.commit()
