from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from app.domain.forecasts import ForecastResult, MlDemoDataset, Resource


class ResourceAdapter(Protocol):
    @property
    def resource(self) -> Resource: ...

    def model_version(self) -> str: ...

    def predict_batch(
        self, dataset: MlDemoDataset, model_version: str,
    ) -> Iterable[ForecastResult]: ...


def build_resource_registry(bundle: Path) -> dict[Resource, ResourceAdapter]:
    if (bundle / "model.joblib").is_file():
        from app.services.heat_v2_adapter import HeatV2Adapter

        return {"heat": HeatV2Adapter(bundle)}
    from app.services.heat_resource_adapter import HeatResourceAdapter

    heat = HeatResourceAdapter(bundle)
    return {heat.resource: heat}
