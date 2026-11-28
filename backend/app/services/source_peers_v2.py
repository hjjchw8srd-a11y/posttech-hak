import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

import joblib
from evaluate_heat_alerts import tariff_records
from export_heat_cards import estimate_cost
from heat_features_v2 import build_features
from heat_peers_v2 import assess_peers

from app.schemas.ml_demo import SourcePeerDTO
from app.services.heat_v2_adapter import DEFAULT_V2_BUNDLE
from app.storage.forecast_codec import PUBLIC_ROOT


def assessments(payload: bytes, month: str) -> dict[str, SourcePeerDTO]:
    if not "2025-01" <= month <= "2025-12":
        return {}
    with (
        ZipFile(BytesIO(payload)) as archive,
        TemporaryDirectory(prefix="postcode-v2-peers-") as temporary,
    ):
        costs = tariff_records(archive)
        root = Path(temporary)
        for name in archive.namelist():
            if name.startswith(PUBLIC_ROOT) and name.endswith(".csv"):
                (root / Path(name).name).write_bytes(archive.read(name))
        frame = build_features(root)
    model = joblib.load(DEFAULT_V2_BUNDLE / "model.joblib")
    predicted = model.predict(frame)
    result = assess_peers(frame, month, predicted)
    source = frame.set_index("interval_id")
    margin = json.loads((DEFAULT_V2_BUNDLE / "calibration.json").read_text(encoding="utf-8"))[
        "upper_margin_gcal"
    ]
    output = {}
    for row in result.itertuples():
        interval = source.loc[row.interval_id]
        expected = float(row.expected_gcal)
        upper = expected + margin
        excess = max(0, float(interval.actual) - expected)
        _, cost, _ = estimate_cost(
            SimpleNamespace(
                payment_scheme=interval.payment_scheme,
                cost_status=interval.cost_status,
                contract_id=interval.contract_id,
                start_date=interval.start_date,
                end_date=interval.end_date,
                excess_gcal=excess,
            ),
            costs,
        )
        output[row.branch_id] = SourcePeerDTO(
            month=month,
            actual=f"{interval.actual:.5f}",
            expected=f"{expected:.5f}",
            lower=f"{max(0, expected - margin):.5f}",
            upper=f"{upper:.5f}",
            threshold=f"{margin:.5f}",
            count=int(row.peer_count),
            reason=None,
            score=f"{interval.actual / expected:.5f}" if expected > 0 else None,
            alert=bool(interval.actual > upper),
            review="check_operations" if interval.actual > upper else "normal",
            advice="Проверить режим отопления" if interval.actual > upper else None,
            excess=f"{excess:.5f}",
            excess_cost=f"{cost:.2f}" if cost is not None else None,
            payment_scheme=interval.payment_scheme,
            method_used=row.method_used,
            fallback_reason=row.fallback_reason,
        )
    return output
