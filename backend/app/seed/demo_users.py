from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.domain.access_scope import build_access_scope
from app.domain.common import ReadSnapshot, RoleCode, UserRecord
from app.domain.repository import UnitOfWork
from app.seed.config import deterministic_uuid
from app.services.auth import can_sign_in, internal_user_scope
from app.services.passwords import hash_password, verify_password

DEMO_EMPLOYEE_ID = deterministic_uuid("user", "demo-employee-01")
DEMO_OWNER_ID = deterministic_uuid("user", "demo-network-owner-01")
DEMO_NETWORK_ID = deterministic_uuid("network", "demo-postal-network")
DEMO_ENGINEER_ID = deterministic_uuid("user", "demo-engineer-01")
DEMO_PASSWORD = "Postcode-Demo-2026"
DEMO_ACCOUNTS = {
    DEMO_OWNER_ID: (RoleCode.NETWORK_OWNER, "demo-owner"),
    DEMO_ENGINEER_ID: (RoleCode.ENGINEER, "demo-engineer"),
    DEMO_EMPLOYEE_ID: (RoleCode.EMPLOYEE, "demo-employee"),
}


def demo_accounts_with_shared_password(
    snapshot: ReadSnapshot, *, initialize: bool = False
) -> tuple[UserRecord, ...]:
    if not snapshot.is_demo:
        return ()

    profiles = {user.id: user for user in snapshot.users}
    login_owners = {user.login: user.id for user in snapshot.users if user.login}
    accounts = []
    for user_id, (role, login) in DEMO_ACCOUNTS.items():
        user = profiles.get(user_id)
        if user is None or user.role_code != role or not can_sign_in(user, snapshot):
            continue
        if user.login != login and not (initialize and user.login is None):
            continue
        if login_owners.get(login, user_id) != user_id:
            continue
        if user.login == login and not user.must_change_password and verify_password(
            DEMO_PASSWORD, user.password_hash
        ):
            accounts.append(user)
        else:
            accounts.append(
                replace(
                    user,
                    login=login,
                    password_hash=hash_password(DEMO_PASSWORD),
                    must_change_password=False,
                )
            )
    return tuple(accounts)


def sync_demo_credentials(
    uow: UnitOfWork, *, initialize: bool = False
) -> tuple[UserRecord, ...]:
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        profiles = {user.id: user for user in snapshot.users}
        accounts = demo_accounts_with_shared_password(snapshot, initialize=initialize)
        updates = [user for user in accounts if user is not profiles[user.id]]
        for user in updates:
            tx.users.update(user, internal_user_scope(user), expected_version=user.version)
        if updates:
            tx.commit()
    return accounts


def _demo_engineer_assignment(snapshot: ReadSnapshot) -> tuple[UserRecord, UUID] | None:
    # Keep changes made by the network owner, including disabling or archiving the account.
    if any(user.id == DEMO_ENGINEER_ID for user in snapshot.users):
        return None
    active_users = {
        user.id: user for user in snapshot.users if user.active and user.archived_at is None
    }
    owner = active_users.get(DEMO_OWNER_ID)
    employee = active_users.get(DEMO_EMPLOYEE_ID)
    if (
        owner is None
        or owner.role_code != RoleCode.NETWORK_OWNER
        or owner.network_id != DEMO_NETWORK_ID
        or employee is None
    ):
        return None
    for branch in snapshot.branches:
        if (
            branch.id == employee.primary_branch_id
            and branch.network_id == owner.network_id
            and branch.archived_at is None
        ):
            return owner, branch.id
    return None


def ensure_demo_engineer(uow: UnitOfWork, now: datetime) -> None:
    if _demo_engineer_assignment(uow.read_snapshot()) is None:
        return
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        assignment = _demo_engineer_assignment(snapshot)
        if assignment is None:
            return
        owner, branch_id = assignment
        tx.users.add(
            UserRecord(
                id=DEMO_ENGINEER_ID,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                display_name="Демо-инженер",
                role_code=RoleCode.ENGINEER,
                branch_ids=(branch_id,),
                region_ids=(),
                active=True,
                network_id=owner.network_id,
            ),
            build_access_scope(owner, snapshot),
        )
        tx.commit()
