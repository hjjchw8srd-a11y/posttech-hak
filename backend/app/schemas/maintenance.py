from datetime import date, datetime
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import BeforeValidator, Field, field_serializer

from app.domain.clock import format_utc_datetime
from app.domain.common import (
    MaintenanceLogRecord,
    NotificationKind,
    NotificationRecord,
)
from app.schemas.branches import TaskDTO
from app.schemas.custom_fields import (
    BaseEntityDTO,
    CustomValueDTO,
    StrictDTO,
    StrictPatchDTO,
    parse_optional_strict_int,
    parse_trimmed_str,
)
from app.schemas.resources import UtcDatetime

EditableTaskStatus = Literal["planned", "in_progress", "cancelled"]


def validate_title_or_text(value: Any) -> str:
    return parse_trimmed_str(value, min_len=1, max_len=2000)


def validate_recurrence_days(value: Any) -> int | None:
    return parse_optional_strict_int(value, minimum=1)


TitleStr = Annotated[str, BeforeValidator(validate_title_or_text)]
RecurrenceDaysInt = Annotated[int | None, BeforeValidator(validate_recurrence_days)]


class TaskCreateDTO(StrictDTO):
    branch_id: UUID
    maintenance_type_id: UUID
    title: TitleStr
    assigned_user_id: UUID
    contractor_id: UUID | None
    due_at: UtcDatetime
    status: EditableTaskStatus
    recurrence_days: RecurrenceDaysInt
    custom_values: list[CustomValueDTO] = Field(default_factory=list)


class TaskPatchDTO(StrictPatchDTO):
    _nullable_fields: ClassVar[frozenset[str]] = frozenset({"contractor_id", "recurrence_days"})

    maintenance_type_id: UUID | None = None
    title: TitleStr | None = None
    assigned_user_id: UUID | None = None
    contractor_id: UUID | None = None
    due_at: UtcDatetime | None = None
    status: EditableTaskStatus | None = None
    recurrence_days: RecurrenceDaysInt = None
    custom_values: list[CustomValueDTO] | None = None


class TaskListDTO(StrictDTO):
    items: list[TaskDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class CompleteTaskDTO(StrictDTO):
    performed_at: UtcDatetime
    note: TitleStr
    outcome: TitleStr


class MaintenanceLogDTO(BaseEntityDTO):
    task_id: UUID
    performed_at: datetime
    author_user_id: UUID
    note: str
    outcome: str

    @field_serializer("performed_at")
    def serialize_performed_at(self, value: datetime) -> str:
        return format_utc_datetime(value)

    @classmethod
    def from_record(cls, record: MaintenanceLogRecord) -> "MaintenanceLogDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            task_id=record.task_id,
            performed_at=record.performed_at,
            author_user_id=record.author_user_id,
            note=record.note,
            outcome=record.outcome,
        )


class MaintenanceLogListDTO(StrictDTO):
    items: list[MaintenanceLogDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)


class NotificationDTO(BaseEntityDTO):
    recipient_id: UUID
    task_id: UUID
    occurrence_date: date
    kind: NotificationKind
    read_at: datetime | None

    @field_serializer("occurrence_date")
    def serialize_occurrence_date(self, value: date) -> str:
        return value.isoformat()

    @field_serializer("read_at")
    def serialize_read_at(self, value: datetime | None) -> str | None:
        return format_utc_datetime(value) if value is not None else None

    @classmethod
    def from_record(cls, record: NotificationRecord) -> "NotificationDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            recipient_id=record.recipient_id,
            task_id=record.task_id,
            occurrence_date=record.occurrence_date,
            kind=record.kind,
            read_at=record.read_at,
        )


class NotificationListDTO(StrictDTO):
    items: list[NotificationDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)
