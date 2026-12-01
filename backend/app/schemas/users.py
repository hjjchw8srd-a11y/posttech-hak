from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field, field_serializer

from app.domain.clock import format_utc_datetime
from app.domain.common import AuditRecord, RoleCode, RoleRecord, thaw_value
from app.schemas.auth import Login, NewPassword, UserDTO
from app.schemas.custom_fields import (
    BaseEntityDTO,
    StrictBoolean,
    StrictDTO,
    StrictPatchDTO,
    TrimmedName,
)


class UserCreateDTO(StrictDTO):
    display_name: TrimmedName
    role_code: RoleCode
    branch_ids: list[UUID]
    region_ids: list[UUID]
    active: StrictBoolean
    login: Login
    temporary_password: NewPassword


class UserCredentialsDTO(StrictDTO):
    login: Login
    temporary_password: NewPassword


class UserPatchDTO(StrictPatchDTO):
    display_name: TrimmedName | None = None
    role_code: RoleCode | None = None
    branch_ids: list[UUID] | None = None
    region_ids: list[UUID] | None = None
    active: StrictBoolean | None = None


class UserListDTO(StrictDTO):
    items: list[UserDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class RoleDTO(BaseEntityDTO):
    code: RoleCode
    name: str

    @classmethod
    def from_record(cls, record: RoleRecord) -> "RoleDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            code=record.code,
            name=record.name,
        )


class RoleListDTO(StrictDTO):
    items: list[RoleDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class AuditDTO(BaseEntityDTO):
    actor_id: UUID
    action: str
    entity_type: str
    entity_id: UUID
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    request_id: UUID
    timestamp: datetime

    @field_serializer("timestamp")
    def serialize_timestamp(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @classmethod
    def from_record(cls, record: AuditRecord) -> "AuditDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            actor_id=record.actor_id,
            action=record.action,
            entity_type=record.entity_type,
            entity_id=record.entity_id,
            before=thaw_value(record.before) if record.before is not None else None,
            after=thaw_value(record.after) if record.after is not None else None,
            request_id=record.request_id,
            timestamp=record.timestamp,
        )


class AuditListDTO(StrictDTO):
    items: list[AuditDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)
