from datetime import datetime
from uuid import UUID

from app.domain.access_scope import build_access_scope
from app.domain.common import ReadSnapshot, RoleCode, UserRecord
from app.domain.repository import UnitOfWork
from app.seed.config import deterministic_uuid

DEMO_EMPLOYEE_ID = deterministic_uuid("user", "demo-employee-01")
DEMO_OWNER_ID = deterministic_uuid("user", "demo-network-owner-01")
DEMO_NETWORK_ID = deterministic_uuid("network", "demo-postal-network")
DEMO_ENGINEER_ID = deterministic_uuid("user", "demo-engineer-01")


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
