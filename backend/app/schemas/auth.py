from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, field_serializer

from app.domain.clock import format_utc_datetime
from app.domain.common import RoleCode, UserRecord
from app.services.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    validate_login,
    validate_password,
)

Login = Annotated[
    str, Field(strict=True, min_length=3, max_length=128), AfterValidator(validate_login),
]
EnteredPassword = Annotated[SecretStr, Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)]


def validate_secret(value: SecretStr) -> SecretStr:
    validate_password(value.get_secret_value())
    return value


NewPassword = Annotated[
    SecretStr,
    Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH),
    AfterValidator(validate_secret),
]


class LoginRequestDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login: str = Field(strict=True, min_length=1, max_length=128)
    password: EnteredPassword


class DemoLoginRequestDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_code: RoleCode


class ChangePasswordDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: EnteredPassword
    new_password: NewPassword


class UserDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    display_name: str = Field(max_length=2000)
    role_code: RoleCode
    branch_ids: list[UUID]
    region_ids: list[UUID]
    active: bool
    primary_branch_id: UUID | None = None
    network_id: UUID | None = None
    login: str | None = None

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
            branch_ids=list(user.branch_ids)
            if user.role_code == RoleCode.ENGINEER
            else ([user.primary_branch_id] if user.primary_branch_id is not None else []),
            region_ids=list(user.region_ids),
            active=user.active,
            primary_branch_id=user.primary_branch_id,
            network_id=user.network_id,
            login=user.login,
        )


class SessionDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: UserDTO
    expires_at: datetime
    must_change_password: bool = False

    @field_serializer("expires_at")
    def serialize_expires_at(self, value: datetime) -> str:
        return format_utc_datetime(value)
