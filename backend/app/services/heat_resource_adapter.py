import hashlib
from datetime import date
from decimal import Decimal
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import evaluate_heat_alerts
import export_heat_cards
import heat_features
import heat_norm
import pandas as pd
import tune_heat

from app.domain.forecasts import (
    AnomalyStatus,
    ForecastResult,
    ForecastStatus,
    MlDemoDataset,
    Resource,
    source_uuid,
)
from app.storage.forecast_codec import public_archive


def amount(value: object) -> Decimal | None:
    if pd.isna(value):
        return None
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Non-finite heat value")
    return result


class HeatResourceAdapter:
    resource: Resource = "heat"

    def __init__(self, bundle: Path) -> None:
        self._bundle = bundle

    def model_version(self) -> str:
        sha = hashlib.sha256()
        paths = [self._bundle / name for name in ("model.json", "point.txt", "upper.txt")]
        paths.extend(Path(module.__file__) for module in (
            heat_norm, heat_features, tune_heat, evaluate_heat_alerts, export_heat_cards,
        ))
        paths.append(Path(__file__))
        for path in paths:
            sha.update(path.name.encode("utf-8"))
            contents = path.read_bytes().replace(b"\r\n", b"\n")
            sha.update(hashlib.sha256(contents).digest())
        for package in ("lightgbm", "numpy", "pandas", "scikit-learn"):
            sha.update(f"{package}=={version(package)}\n".encode())
        return sha.hexdigest()

    def predict_batch(
        self, dataset: MlDemoDataset, model_version: str,
    ) -> tuple[ForecastResult, ...]:
        with ZipFile(BytesIO(public_archive(dataset))) as archive:
            _, _, demo = heat_norm.periods(archive)
            scored = heat_norm.score_bundle(demo, self._bundle)
            forecasts = {
                key: (amount(point), amount(upper))
                for key, point, upper in scored[["expected_gcal", "q95_cal95"]].itertuples()
            }
            tariffs = evaluate_heat_alerts.tariff_records(archive)
            intervals = heat_features.table(archive, "heat_intervals")
        selection = intervals.start_date.ge("2025-01-01") & intervals.end_date.le("2026-01-01")
        selected = intervals.loc[selection].sort_values("interval_id")
        if not forecasts.keys() <= set(selected.interval_id):
            raise ValueError("Heat inference returned intervals outside the source period")
        branch_map = {
            key: source_uuid(dataset.source_sha256, "branch", key) for key in dataset.branch_ids
        }
        results = []
        for row in selected.itertuples(index=False):
            actual = amount(row.branch_attributed_gcal)
            forecast, upper = forecasts.get(row.interval_id, (None, None))
            status: ForecastStatus = "insufficient_data"
            anomaly: AnomalyStatus = "unknown"
            excess = tariff = cost = None
            if not row.is_individual_comparable or row.meter_scope != "heating_only":
                status = "not_applicable"
            elif row.interval_id in forecasts:
                if forecast is None or upper is None:
                    raise ValueError(f"Missing model result for interval {row.interval_id}")
                status = "available"
                if actual is not None:
                    excess = max(actual - forecast, Decimal(0))
                    anomaly = "above_threshold" if actual > upper else "normal"
                    price_input = SimpleNamespace(
                        payment_scheme=row.payment_scheme, cost_status=row.cost_status,
                        contract_id=row.contract_id, start_date=row.start_date,
                        end_date=row.end_date, excess_gcal=excess,
                    )
                    rate, priced_excess, _ = export_heat_cards.estimate_cost(price_input, tariffs)
                    tariff, cost = amount(rate), amount(priced_excess)
            results.append(ForecastResult(
                branch_id=branch_map[row.branch_id],
                resource=self.resource,
                source_interval_id=row.interval_id,
                period_start=date.fromisoformat(row.start_date),
                period_end=date.fromisoformat(row.end_date),
                unit="gcal",
                actual=actual,
                forecast=forecast,
                upper_bound=upper,
                excess=excess,
                tariff=tariff,
                excess_cost=cost,
                forecast_status=status,
                anomaly_status=anomaly,
                model_version=model_version,
            ))
        return tuple(results)
