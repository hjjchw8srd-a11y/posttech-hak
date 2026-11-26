from dataclasses import dataclass
from uuid import UUID

from app.domain.common import ReadSnapshot, RoleCode, UserRecord


@dataclass(frozen=True)
class AccessScope:
    user_id: UUID
    role_code: RoleCode
    scope_revision: int
    is_global: bool
    allowed_region_ids: frozenset[UUID]
    allowed_branch_ids: frozenset[UUID]
    primary_branch_id: UUID | None

    def allows_branch_id(self, branch_id: UUID) -> bool:
        if self.is_global:
            return True
        return branch_id in self.allowed_branch_ids

    def allows_region_id(self, region_id: UUID) -> bool:
        if self.is_global:
            return True
        return region_id in self.allowed_region_ids


def build_access_scope(user: UserRecord, snapshot: ReadSnapshot) -> AccessScope:
    settlements_by_id = {item.id: item for item in snapshot.settlements}
    if user.role_code in (RoleCode.MANAGER, RoleCode.ADMIN):
        return AccessScope(
            user_id=user.id,
            role_code=user.role_code,
            scope_revision=user.version,
            is_global=True,
            allowed_region_ids=frozenset(item.id for item in snapshot.regions),
            allowed_branch_ids=frozenset(item.id for item in snapshot.branches),
            primary_branch_id=None,
        )

    if user.role_code in (RoleCode.MAINTENANCE, RoleCode.REGIONAL_MANAGER):
        region_ids = frozenset(user.region_ids)
        branch_ids = frozenset(
            branch.id
            for branch in snapshot.branches
            if (settlement := settlements_by_id.get(branch.settlement_id)) is not None
            and settlement.region_id in region_ids
        )
        return AccessScope(
            user_id=user.id,
            role_code=user.role_code,
            scope_revision=user.version,
            is_global=False,
            allowed_region_ids=region_ids,
            allowed_branch_ids=branch_ids,
            primary_branch_id=None,
        )

    branch_ids = frozenset(user.branch_ids)
    region_ids = frozenset(
        settlement.region_id
        for branch in snapshot.branches
        if branch.id in branch_ids
        and (settlement := settlements_by_id.get(branch.settlement_id)) is not None
    )
    primary_branch_id = user.branch_ids[0] if user.branch_ids else None
    return AccessScope(
        user_id=user.id,
        role_code=user.role_code,
        scope_revision=user.version,
        is_global=False,
        allowed_region_ids=region_ids,
        allowed_branch_ids=branch_ids,
        primary_branch_id=primary_branch_id,
    )
