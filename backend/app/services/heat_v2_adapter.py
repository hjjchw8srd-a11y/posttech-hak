import hashlib
import json
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

import joblib
from evaluate_heat_alerts import tariff_records
from export_heat_cards import estimate_cost
from heat_comfort_v2 import monthly_comfort
from heat_features_v2 import build_features

from app.domain.forecasts import ForecastResult, source_uuid
from app.services.heat_resource_adapter import amount
from app.storage.forecast_codec import PUBLIC_ROOT, public_archive

DEFAULT_V2_BUNDLE = Path(__file__).resolve().parents[3] / "heat_results/v2_benchmark/bundle"


class HeatV2Adapter:
    resource = "heat"

    def __init__(self, bundle: Path):
        self.bundle = bundle

    def model_version(self) -> str:
        digest = hashlib.sha256()
        for path in [
            self.bundle / "model.joblib",
            self.bundle / "model.json",
            self.bundle / "calibration.json",
            Path(__file__),
            Path(__file__).resolve().parents[3] / "heat_features_v2.py",
            Path(__file__).resolve().parents[3] / "heat_comfort_v2.py",
            Path(__file__).resolve().parents[3] / "heat_norm_v2.py",
        ]:
            digest.update(path.read_bytes())
        return digest.hexdigest()

    def predict_batch(self, dataset, model_version):
        with (
            ZipFile(BytesIO(public_archive(dataset))) as archive,
            TemporaryDirectory(prefix="postcode-v2-features-") as temporary,
        ):
            tariffs = tariff_records(archive)
            root = Path(temporary)
            for name in archive.namelist():
                if name.startswith(PUBLIC_ROOT) and name.endswith(".csv"):
                    (root / Path(name).name).write_bytes(archive.read(name))
            frame = build_features(root)
            comfort = monthly_comfort(root).set_index(["branch_id", "month"])
        model = joblib.load(self.bundle / "model.joblib")
        margin = json.loads((self.bundle / "calibration.json").read_text(encoding="utf-8"))[
            "upper_margin_gcal"
        ]
        selected = frame[frame.start_date.ge("2025-01-01") & frame.end_date.le("2026-01-01")].copy()
        predictions = model.predict(selected)
        results = []
        for row, predicted in zip(selected.itertuples(), predictions, strict=True):
            actual = amount(row.actual)
            applicable = bool(row.is_admissible)
            point = Decimal(f"{predicted:.6f}") if applicable else None
            upper = Decimal(f"{predicted + margin:.6f}") if applicable else None
            excess = max(actual - point, Decimal(0)) if actual is not None and applicable else None
            method = (
                "history_norm"
                if row.past_intensity == row.past_intensity
                else "passport_weather_cold_start"
            )
            monthly = (
                row.start_date.endswith("-01")
                and row.duration_days <= 31
                and row.end_date.endswith("-01")
            )
            observed = comfort.loc[(row.branch_id, row.start_date[:7])] if monthly else None
            tariff = cost = None
            if applicable and excess is not None:
                tariff, cost, _ = estimate_cost(
                    SimpleNamespace(
                        payment_scheme=row.payment_scheme,
                        cost_status=row.cost_status,
                        contract_id=row.contract_id,
                        start_date=row.start_date,
                        end_date=row.end_date,
                        excess_gcal=excess,
                    ),
                    tariffs,
                )
            results.append(
                ForecastResult(
                    branch_id=source_uuid(dataset.source_sha256, "branch", row.branch_id),
                    resource="heat",
                    source_interval_id=row.interval_id,
                    period_start=date.fromisoformat(row.start_date),
                    period_end=date.fromisoformat(row.end_date),
                    unit="gcal",
                    actual=actual,
                    forecast=point,
                    upper_bound=upper,
                    excess=excess,
                    tariff=amount(tariff),
                    excess_cost=amount(cost),
                    forecast_status="available" if applicable else "not_applicable",
                    anomaly_status=("above_threshold" if actual > upper else "normal")
                    if actual is not None and applicable
                    else "unknown",
                    model_version=model_version,
                    method_used=method if applicable else None,
                    fallback_reason=("none" if method == "history_norm" else "no_branch_history")
                    if applicable
                    else None,
                    comfort_status=str(observed.comfort_status) if observed is not None else None,
                    measured_work_temp_c=f"{observed.actual_work_temp_c:.2f}"
                    if observed is not None
                    else None,
                    target_indoor_temp_c=f"{observed.target_indoor_temp_c:.2f}"
                    if observed is not None
                    else None,
                )
            )
        return tuple(results)
