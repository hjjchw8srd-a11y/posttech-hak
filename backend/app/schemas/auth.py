from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.domain.clock import format_utc_datetime
from app.domain.common import RoleCode, UserRecord


class DemoUserDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    display_name: str
    role_code: RoleCode
    scope_label: str


class DemoUsersDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[DemoUserDTO]


class LoginRequestDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID


class UserDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    display_name: str
    role_code: RoleCode
    branch_ids: list[UUID]
    region_ids: list[UUID]
    active: bool

    @field_serializer("created_at", "updated_at")
    def serialize_dt(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @field_serializer("archived_at")
    def serialize_optional_dt(self, value: datetime | None) -> str | None:
        return format_utc_datetime(value) if value is not None else None

    @classmethod
    def from_record(cls, user: UserRecord) -> "UserDTO":
        return cls(
            id=user.id,
            version=user.version,
            created_at=user.created_at,
            updated_at=user.updated_at,
            archived_at=user.archived_at,
            display_name=user.display_name,
            role_code=user.role_code,
            branch_ids=list(user.branch_ids),
            region_ids=list(user.region_ids),
            active=user.active,
        )


class SessionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: UserDTO
    expires_at: datetime

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> str:
        return format_utc_datetime(value)
