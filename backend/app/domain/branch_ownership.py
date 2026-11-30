from uuid import UUID

from app.domain.common import BranchRecord, ReadSnapshot


def branch_creator_id(snapshot: ReadSnapshot, branch: BranchRecord) -> UUID | None:
    if branch.dataset_code is not None:
        return None
    if branch.created_by_user_id is not None:
        return branch.created_by_user_id
    creators = {
        event.actor_id
        for event in snapshot.audit_logs
        if event.action == "branch.create"
        and event.entity_type == "branch"
        and event.entity_id == branch.id
        and event.before is None
    }
    return next(iter(creators)) if len(creators) == 1 else None
