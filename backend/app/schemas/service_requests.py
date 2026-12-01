from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.custom_fields import CustomValueDTO
from app.schemas.resources import UtcDatetime

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class WorkflowModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequestEvent(WorkflowModel):
    id: UUID
    at: AwareDatetime
    actor_id: UUID
    actor_name: ShortText = ""
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    recipients: tuple[UUID, ...] = ()
    read_by: tuple[UUID, ...] = ()


class RequestPhoto(WorkflowModel):
    id: UUID
    stage: Literal["before", "after"]


MoneyText = Annotated[str, StringConstraints(pattern=r"^(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,2})?$")]


class ServiceReceipt(WorkflowModel):
    id: UUID
    document_number: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    paid_on: date
    amount_rub: MoneyText
    confirmed_by: UUID
    issuer_id: UUID
    created_at: AwareDatetime


class RequestData(WorkflowModel):
    monitoring_simulated: bool = False
    origin: Literal["request", "direct"] = "request"
    quote_status: Literal["none", "proposed", "approved", "rejected"] = "none"
    quote_amount_rub: MoneyText | None = None
    quote_note: ShortText = ""
    quote_revision: int = Field(default=0, ge=0)
    quote_decision_note: ShortText = ""
    quote_approved_by: UUID | None = None
    quote_approved_at: AwareDatetime | None = None
    expense: ServiceReceipt | None = None
    description: Text
    priority: Literal["normal", "urgent", "emergency"] = "normal"
    urgency_reason: ShortText = ""
    status: Literal["submitted", "clarification", "accepted", "rejected"] = "submitted"
    task_id: UUID | None = None
    assigned_user_id: UUID | None = None
    assigned_user_name: ShortText = ""
    work_status: Literal["assigned", "in_progress", "waiting", "review", "completed"] | None = None
    due_at: AwareDatetime | None = None
    result: ShortText = ""
    materials: ShortText = ""
    measurements: ShortText = ""
    minutes_spent: int | None = Field(default=None, ge=0, le=100000, strict=True)
    wait_reason: ShortText = ""
    resume_at: AwareDatetime | None = None
    photos: tuple[RequestPhoto, ...] = Field(default=(), max_length=8)
    events: tuple[RequestEvent, ...] = ()
    engineering_plan_id: UUID | None = None
    engineering_plan_index: int | None = None
    telemetry_incident_id: UUID | None = None
    commissioned_on: date | None = None
    actual_cost_rub: Decimal | None = None
    installed_equipment_id: UUID | None = None


class ServiceRequestDTO(WorkflowModel):
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    branch_id: UUID
    author_id: UUID
    title: str
    equipment_id: UUID | None
    data: RequestData


class ServiceRequestListDTO(WorkflowModel):
    items: list[ServiceRequestDTO]
    total: int
    limit: int
    offset: int


class RequestCreateDTO(WorkflowModel):
    branch_id: UUID
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    equipment_id: UUID | None = None
    description: Text
    priority: Literal["normal", "urgent", "emergency"] = "normal"
    urgency_reason: ShortText = ""


class RequestCommandDTO(WorkflowModel):
    custom_values: list[CustomValueDTO] = Field(default_factory=list)
    action: Literal[
        "accept",
        "clarify",
        "reject",
        "resubmit",
        "start",
        "wait",
        "resume",
        "save",
        "submit",
        "return",
        "finish",
        "read",
        "propose_cost",
        "approve_cost",
        "reject_cost",
        "record_payment",
    ]
    amount_rub: MoneyText | None = None
    document_number: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    paid_on: date | None = None
    note: ShortText = ""
    description: ShortText | None = None
    assigned_user_id: UUID | None = None
    maintenance_type_id: UUID | None = None
    due_at: UtcDatetime | None = None
    result: ShortText | None = None
    materials: ShortText | None = None
    measurements: ShortText | None = None
    minutes_spent: int | None = Field(default=None, ge=0, le=100000, strict=True)
    resume_at: UtcDatetime | None = None
    commissioned_on: date | None = None
    actual_cost_rub: Decimal | None = Field(default=None, ge=0, le=1_000_000_000)


class RequestAssigneeDTO(WorkflowModel):
    id: UUID
    display_name: str
    branch_ids: list[UUID]


class ServiceSummaryDTO(WorkflowModel):
    branch_count: int
    pending_requests: int
    active_works: int
    awaiting_cost: int
    next_work: ServiceRequestDTO | None
