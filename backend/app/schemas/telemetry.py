from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints

from app.schemas.improvements import ImprovementModel
from app.schemas.zont import FindingDetail

ExternalId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._:-]{1,80}$")]
ControllerCode = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._:-]{1,40}$")]
Temp = Annotated[float, Field(ge=-60, le=180, allow_inf_nan=False)]


class FaultCode(ImprovementModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=140)]
    severity: Literal["critical", "warning"] = "warning"


class GatewayRegistration(ImprovementModel):
    equipment_id: UUID
    external_id: ExternalId
    interval_seconds: int = Field(default=60, ge=15, le=3600)
    codes: dict[ControllerCode, FaultCode] = Field(default_factory=dict, max_length=40)
    infer_heat_interruptions: bool = False


class GatewayCredential(ImprovementModel):
    id: UUID
    external_id: ExternalId
    token: str
    simulated: bool


class BoilerEvent(ImprovementModel):
    event_id: UUID
    external_id: ExternalId
    observed_at: AwareDatetime
    quality: Literal["good", "uncertain", "invalid"] = "good"
    mode: Literal["idle", "heating", "maintenance", "unknown"] = "unknown"
    heat_requested: bool | None = None
    burner_running: bool | None = None
    supply_c: Temp | None = None
    return_c: Temp | None = None
    setpoint_c: Temp | None = None
    active_codes: Annotated[list[ControllerCode], Field(max_length=20)] | None = None


class EventReceipt(ImprovementModel):
    event_id: UUID
    replayed: bool


class Incident(ImprovementModel):
    id: UUID
    device_id: UUID
    branch_id: UUID
    equipment_id: UUID
    equipment: str
    simulated: bool
    rule: str
    code: str | None = None
    title: str
    severity: Literal["critical", "warning", "info"]
    opened_at: datetime
    last_at: datetime
    recovered_at: datetime | None = None
    read_at: datetime | None = None
    request_id: UUID | None = None
    occurrences: int = 1
    downtime_seconds: int | None = None
    evidence: list[BoilerEvent] = Field(default_factory=list)
    detail: FindingDetail | None = None
    postal_code: str = ""
    address: str = ""


class MonitorDevice(ImprovementModel):
    id: UUID
    equipment_id: UUID
    equipment: str
    external_id: ExternalId
    simulated: bool
    interval_seconds: int
    link: Literal["connected", "awaiting", "offline"]
    latest: BoilerEvent | None = None
    last_good: BoilerEvent | None = None


class MonitoringView(ImprovementModel):
    devices: list[MonitorDevice]
    incidents: list[Incident]
    samples: list[BoilerEvent]
    observed_hours: float
    missing_hours: float
    maintenance_hours: float
    window_hours: float
    downtime_hours: float
    status: Literal["not_connected", "insufficient", "signals", "clear"]
    period_start: datetime
    period_end: datetime
    truncated: bool = False


class TelemetryNotices(ImprovementModel):
    items: list[Incident]
    total: int
