from dataclasses import dataclass
from uuid import UUID

from app.domain.common import ReadSnapshot, RoleCode, UserRecord


@dataclass(frozen=True)
class AccessScope:
    user_id: UUID
    role_code: RoleCode | None
    scope_revision: int
    is_global: bool
    allowed_region_ids: frozenset[UUID]
    allowed_branch_ids: frozenset[UUID]
    primary_branch_id: UUID | None
    network_id: UUID | None = None

    def allows_branch_id(self, branch_id: UUID) -> bool:
        if self.is_global:
            return True
        return branch_id in self.allowed_branch_ids

    def allows_region_id(self, region_id: UUID) -> bool:
        if self.is_global:
            return True
        return region_id in self.allowed_region_ids


def build_access_scope(user: UserRecord, snapshot: ReadSnapshot) -> AccessScope:
    primary_branch_id = user.primary_branch_id
    role_code = user.role_code if isinstance(user.role_code, RoleCode) else None
    network_id = user.network_id if role_code == RoleCode.NETWORK_OWNER else None
    if network_id is not None and not any(
        network.id == network_id for network in snapshot.networks
    ):
        network_id = None
    branches = tuple(
        item
        for item in snapshot.branches
        if (
            (role_code == RoleCode.EMPLOYEE and item.id == primary_branch_id)
            or (network_id is not None and item.network_id == network_id)
            or (
                role_code == RoleCode.ENGINEER
                and item.archived_at is None
                and item.network_id == user.network_id
                and item.id in user.branch_ids
            )
        )
    )
    settlements = {item.id: item.region_id for item in snapshot.settlements}
    return AccessScope(
        user_id=user.id,
        role_code=role_code,
        scope_revision=user.version,
        is_global=False,
        allowed_region_ids=frozenset(
            settlements[item.settlement_id]
            for item in branches
            if item.settlement_id in settlements
        ),
        allowed_branch_ids=frozenset(item.id for item in branches),
        primary_branch_id=primary_branch_id,
        network_id=network_id,
    )
