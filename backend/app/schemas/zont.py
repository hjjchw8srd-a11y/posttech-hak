from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Metric = Literal[
    "room_c",
    "outside_c",
    "supply_c",
    "return_c",
    "target_c",
    "voltage",
    "boiler_error",
    "burner_running",
    "heating_active",
    "gas_total",
    "temperature",
]
Scenario = Literal["normal", "gas", "cold", "offline", "restore", "reset"]


class MonitorModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Observation(MonitorModel):
    at: AwareDatetime
    metric: Metric
    channel: str = Field(default="", max_length=100)
    value: float | None = Field(default=None, allow_inf_nan=False)
    unit: str = Field(default="", max_length=20)
    quality: Literal["good", "missing", "invalid"] = "good"


class TelemetryBatch(MonitorModel):
    readings: list[Observation] = Field(default_factory=list)
    connected: bool | None = None


class MonitorRules(MonitorModel):
    room_min: float = Field(default=18, ge=-20, le=40)
    room_max: float = Field(default=28, ge=0, le=60)
    supply_max: float = Field(default=85, ge=30, le=150)
    target_tolerance: float = Field(default=5, ge=1, le=30)
    jump_c: float = Field(default=12, ge=1, le=80)
    heating_hours: float = Field(default=20, ge=1, le=48)
    warning_pct: float = Field(default=20, ge=1, le=200)
    critical_pct: float = Field(default=40, ge=2, le=500)
    stale_seconds: int = Field(default=2700, ge=60, le=86400)

    @model_validator(mode="after")
    def ordered_ranges(self):
        if self.room_min >= self.room_max or self.warning_pct >= self.critical_pct:
            raise ValueError("Проверьте порядок границ и порогов.")
        return self


class DeviceBinding(MonitorModel):
    branch_id: UUID
    equipment_id: UUID
    remote_id: int = Field(ge=1)
    rules: MonitorRules = Field(default_factory=MonitorRules)


class DemoCommand(MonitorModel):
    scenario: Scenario
    branch_id: UUID | None = None


class FindingDetail(MonitorModel):
    metric: str
    actual: float | None = None
    expected: float | None = None
    lower: float | None = None
    upper: float | None = None
    deviation_pct: float | None = None
    unit: str = ""
    possible_cause: str
    recommendation: str
    method: str = "Правило оборудования"
    analysis_at: datetime


class MonitorDeviceView(MonitorModel):
    id: UUID
    branch_id: UUID
    equipment_id: UUID
    postal_code: str
    address: str
    region: str
    city: str
    name: str
    equipment_type: str
    remote_id: str
    source: Literal["zont", "demo"]
    simulated: bool
    capabilities: list[str]
    connection: Literal["connected", "offline", "unknown", "api_error"]
    status: Literal["normal", "warning", "critical", "unknown"]
    last_sync: datetime | None
    last_reading: datetime | None
    last_analysis: datetime | None
    active_problems: int
    current: list[Observation]
    rules: MonitorRules


class MonitorRun(MonitorModel):
    id: UUID
    kind: str
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    message: str = ""
    device_count: int = 0


class MonitorOverview(MonitorModel):
    devices: list[MonitorDeviceView]
    statistics: dict[str, int]
    runs: list[MonitorRun]
    demo_enabled: bool
    mode: Literal["demo", "real"]
    sync_seconds: int
    analysis_seconds: int


class MonitorHistory(MonitorModel):
    device: MonitorDeviceView
    readings: list[Observation]
    analysis: list[FindingDetail]
    chart: list["MonitorChartPoint"] = Field(default_factory=list)
    truncated: bool = False


class MonitorChartPoint(MonitorModel):
    at: datetime
    metric: str
    channel: str = ""
    actual: float | None
    expected: float | None = None
    lower: float | None = None
    upper: float | None = None
    unit: str
    anomaly: bool = False


class RemoteDevice(MonitorModel):
    id: int
    name: str
    capabilities: list[str]


class ConnectionCheck(MonitorModel):
    connected: bool
    devices: list[RemoteDevice]
    message: str


PeriodDays = Annotated[int, Field(ge=1, le=30)]
