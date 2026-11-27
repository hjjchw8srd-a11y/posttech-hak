from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.domain.common import ReadSnapshot
from app.domain.forecasts import ForecastBatch, Resource, batch_fingerprint
from app.domain.repository import UnitOfWork
from app.services.resource_adapters import ResourceAdapter


class ForecastRefreshError(RuntimeError):
    pass


@dataclass(frozen=True)
class RefreshResult:
    status: Literal["published", "unchanged", "unsupported"]
    batch: ForecastBatch | None = None


@dataclass(frozen=True)
class ForecastLookup:
    status: Literal["available", "missing", "stale", "failed", "unsupported"]
    batch: ForecastBatch | None = None


class ForecastService:
    def __init__(
        self, uow: UnitOfWork, adapters: Mapping[Resource, ResourceAdapter],
    ) -> None:
        self._uow = uow
        self._adapters = adapters

    def current(self, resource: Resource) -> ForecastBatch | None:
        return self.lookup(resource, self._uow.read_snapshot()).batch

    def lookup(self, resource: Resource, snapshot: ReadSnapshot) -> ForecastLookup:
        adapter = self._adapters.get(resource)
        if adapter is None:
            return ForecastLookup("unsupported")
        batch = next(
            (item for item in snapshot.forecast_batches if item.resource == resource), None,
        )
        if batch is None or snapshot.ml_dataset is None:
            return ForecastLookup("missing")
        try:
            version = adapter.model_version()
        except OSError:
            return ForecastLookup("failed")
        if batch.input_fingerprint != batch_fingerprint(snapshot.ml_dataset, resource, version):
            return ForecastLookup("stale")
        return ForecastLookup("available", batch)

    def refresh(self, resource: Resource) -> RefreshResult:
        adapter = self._adapters.get(resource)
        if adapter is None:
            return RefreshResult("unsupported")
        snapshot = self._uow.read_snapshot()
        dataset = snapshot.ml_dataset
        if dataset is None:
            raise ForecastRefreshError("Forecast refresh requires an isolated ML demo snapshot")
        try:
            version = adapter.model_version()
            fingerprint = batch_fingerprint(dataset, resource, version)
            for batch in snapshot.forecast_batches:
                if batch.resource == resource and batch.input_fingerprint == fingerprint:
                    return RefreshResult("unchanged", batch)
            results = tuple(adapter.predict_batch(dataset, version))
            if version != adapter.model_version():
                raise ValueError("Model bundle or preprocessing changed during prediction")
        except Exception as exc:
            raise ForecastRefreshError(f"{resource} inference failed: {exc}") from exc
        batch = ForecastBatch(resource, fingerprint, version, results)
        with self._uow.transaction(expected_revision=snapshot.revision) as tx:
            tx.forecasts.replace(batch)
        return RefreshResult("published", batch)
