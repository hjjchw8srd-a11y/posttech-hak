import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

Resource = Literal["heat", "electricity", "water", "gas"]
ForecastStatus = Literal[
    "available", "insufficient_data", "unsupported", "failed", "not_applicable"
]
AnomalyStatus = Literal["normal", "above_threshold", "unknown"]
UNITS = {"heat": "gcal", "electricity": "kwh", "water": "m3", "gas": "m3"}


def source_uuid(source_sha256: str, entity: str, source_id: str) -> UUID:
    namespace = uuid5(NAMESPACE_URL, f"posttech:public-archive:{source_sha256}")
    return uuid5(namespace, f"{entity}:{source_id}")


@dataclass(frozen=True)
class MlDemoDataset:
    source_sha256: str
    payload_sha256: str
    public_zip_base64: str
    branch_ids: tuple[str, ...]
    row_counts: tuple[tuple[str, int], ...]


def batch_fingerprint(dataset: MlDemoDataset, resource: Resource, version: str) -> str:
    payload = f"{dataset.source_sha256}:{dataset.payload_sha256}:{resource}:{version}"
    return hashlib.sha256(payload.encode()).hexdigest()


@dataclass(frozen=True)
class ForecastResult:
    branch_id: UUID
    resource: Resource
    source_interval_id: str
    period_start: date
    period_end: date
    unit: str
    actual: Decimal | None
    forecast: Decimal | None
    upper_bound: Decimal | None
    excess: Decimal | None
    tariff: Decimal | None
    excess_cost: Decimal | None
    forecast_status: ForecastStatus
    anomaly_status: AnomalyStatus
    model_version: str
    method_used: str | None = None
    fallback_reason: str | None = None
    comfort_status: str | None = None
    measured_work_temp_c: str | None = None
    target_indoor_temp_c: str | None = None


@dataclass(frozen=True)
class ForecastBatch:
    resource: Resource
    input_fingerprint: str
    model_version: str
    results: tuple[ForecastResult, ...]

    def validate(self, branch_ids: set[UUID]) -> None:
        if self.resource not in UNITS:
            raise ValueError("Unknown forecast resource")
        seen = set()
        for item in self.results:
            if (
                not item.source_interval_id
                or item.source_interval_id in seen
                or item.branch_id not in branch_ids
                or item.resource != self.resource
                or item.unit != UNITS[item.resource]
                or item.model_version != self.model_version
                or item.period_start >= item.period_end
            ):
                raise ValueError("Invalid or duplicate forecast identity")
            seen.add(item.source_interval_id)
            amounts = (
                item.actual, item.forecast, item.upper_bound, item.excess,
                item.tariff, item.excess_cost,
            )
            if any(x is not None and (not x.is_finite() or x < 0) for x in amounts):
                raise ValueError("Invalid forecast quantity")
            if item.forecast_status == "available":
                if (
                    item.forecast is None
                    or item.upper_bound is None
                    or item.upper_bound < item.forecast
                ):
                    raise ValueError("Available forecast needs a point and ordered upper bound")
                if item.actual is None:
                    expected_excess, expected_anomaly = None, "unknown"
                else:
                    expected_excess = max(item.actual - item.forecast, Decimal(0))
                    expected_anomaly = (
                        "above_threshold" if item.actual > item.upper_bound else "normal"
                    )
                if item.excess != expected_excess or item.anomaly_status != expected_anomaly:
                    raise ValueError("Forecast excess or anomaly is inconsistent")
                if item.excess_cost is not None and (item.tariff is None or item.excess is None):
                    raise ValueError("Forecast cost has no known tariff or excess")
            elif (
                item.forecast_status not in {"insufficient_data", "unsupported", "not_applicable"}
                or any(x is not None for x in amounts[1:])
                or item.anomaly_status != "unknown"
            ):
                raise ValueError("Unavailable forecast has invalid status or quantities")
