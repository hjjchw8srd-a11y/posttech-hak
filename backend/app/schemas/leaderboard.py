from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.custom_fields import StrictDTO

LeaderboardLevel = Literal["country", "region", "city"]
LeaderboardMetric = Literal[
    "intensity_area",
    "intensity_visitors",
    "reduction_pct",
    "deviation_pct",
]
LeaderboardDirection = Literal["leaders", "attention"]


class RankRowDTO(StrictDTO):
    branch_id: UUID
    postal_code: str
    settlement_name: str
    score: str
    rank: int = Field(ge=0)
    previous_rank: int | None
    delta_rank: int | None
    history_reason: str | None
    can_open: bool


class ExcludedReasonDTO(StrictDTO):
    code: str
    count: int = Field(ge=0)


class LeaderboardDTO(StrictDTO):
    methodology_version: str
    source_revision: int = Field(ge=0)
    is_demo: bool
    scope_label: str
    cohort_label: str
    eligible_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    status: Literal["complete", "insufficient"]
    rows: list[RankRowDTO]
    excluded_reasons: list[ExcludedReasonDTO]
    my_entry: RankRowDTO | None
    my_entry_reason: str | None
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    total: int = Field(ge=0)


class MethodologyDTO(StrictDTO):
    version: int = Field(ge=1)
    description: str
    min_group_size: int = Field(ge=0)
    min_peers: int = Field(ge=0)
    metrics: list[str]
