from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from app.domain.access_scope import AccessScope
from app.domain.common import ReadSnapshot

ReportDataset = Literal["consumption", "leaderboard"]
ReportColumnKind = Literal["text", "decimal", "integer", "boolean"]


@dataclass(frozen=True)
class ReportColumn:
    key: str
    label: str
    kind: ReportColumnKind


@dataclass(frozen=True)
class ReportQuery:
    month: str
    resource_id: str | None = None
    level: str | None = None
    region_id: UUID | None = None
    settlement_id: UUID | None = None
    cohort_branch_id: UUID | None = None
    metric: str | None = None
    direction: str | None = None
    q: str | None = None
    sort: str | None = None


@dataclass(frozen=True)
class ReportTable:
    columns: list[ReportColumn]
    rows: list[dict[str, str | int | bool | None]]
    source_revision: int
    metadata: dict[str, str | int | bool | None]


class ReportingService(Protocol):
    def build(
        self,
        dataset: ReportDataset,
        query: ReportQuery,
        scope: AccessScope,
        snapshot: ReadSnapshot,
    ) -> ReportTable: ...


__all__ = [
    "AccessScope",
    "ReadSnapshot",
    "ReportColumn",
    "ReportColumnKind",
    "ReportDataset",
    "ReportQuery",
    "ReportTable",
    "ReportingService",
]
