from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.common import ResourceUnit

MapStatus = Literal["normal", "warning", "critical", "unknown"]
MapKind = Literal["region", "settlement", "branch", "network"]


class MapCoordinate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latitude: float = Field(ge=-85, le=85, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    source: str = Field(min_length=1, max_length=500)
    precision: Literal["address", "city_centroid"]


class MapNode(BaseModel):
    id: UUID
    kind: MapKind
    name: str
    region_id: UUID | None = None
    region_name: str = ""
    settlement_id: UUID | None = None
    settlement_name: str = ""
    network_id: UUID | None = None
    network_name: str = ""
    address: str = ""
    coordinate: MapCoordinate | None = None
    bounds: list[list[float]] = []
    status: MapStatus = "unknown"
    counts: dict[MapStatus, int] = {}
    branch_count: int = 0
    active_requests: int = 0
    request_ids: list[UUID] = []
    problems: list[str] = []
    rank: int | None = None
    score: str | None = None
    scored_count: int = 0
    ranking_reason: str | None = None
    assessment_note: str = ""


class MapResourceUsage(BaseModel):
    resource_id: UUID
    name: str
    unit: ResourceUnit
    quantity: str
    partial: bool


class MapUsage(BaseModel):
    known_cost_rub: str | None
    partial_cost: bool
    resources: list[MapResourceUsage]


class MapResponse(BaseModel):
    nodes: list[MapNode]
    networks: list[MapNode]
    selected: MapNode | None = None
    branch_count: int
    counts: dict[MapStatus, int]
    missing_coordinates: int
    month: str
    revision: int
    is_demo: bool
    ranking_note: str
    status_note: str = ""
    bounds: list[list[float]]
    usage: MapUsage | None = None
    issues: list[MapNode] = []


class CoordinateImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branches: dict[UUID, MapCoordinate]

    @model_validator(mode="after")
    def bounded_size(self):
        if len(self.branches) > 10000:
            raise ValueError("Не более 10 000 координат в файле.")
        return self
