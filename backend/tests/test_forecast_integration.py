from dataclasses import replace
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import heat_norm
import pytest

from app.domain.common import ValidationDomainError
from app.domain.forecasts import source_uuid
from app.forecast_import import import_archive
from app.services.forecasts import ForecastRefreshError, ForecastService
from app.services.heat_resource_adapter import HeatResourceAdapter
from app.storage.forecast_codec import PUBLIC_ROOT, public_archive
from app.storage.json_uow import JsonUnitOfWork

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/synthetic/data.zip"
CREATED = datetime(2026, 11, 27, tzinfo=UTC)


@pytest.fixture(scope="module")
def staging(tmp_path_factory):
    target = tmp_path_factory.mktemp("forecast-staging") / "ml-demo.json"
    initial = import_archive(ARCHIVE, created_at=CREATED)
    uow = JsonUnitOfWork(target)
    uow.write_initial_snapshot(initial, allow_overwrite=False)
    adapter = HeatResourceAdapter(heat_norm.BUNDLE)
    service = ForecastService(uow, {"heat": adapter})
    return target, uow, adapter, service


def test_public_import_and_repeatable_mapping(staging):
    _, uow, _, _ = staging
    snapshot = uow.read_snapshot()
    dataset = snapshot.ml_dataset
    assert dataset == import_archive(ARCHIVE, created_at=CREATED).ml_dataset
    assert not snapshot.branches and not snapshot.meters and not snapshot.tariffs
    assert len(dataset.branch_ids) == 2000
    assert dict(dataset.row_counts)["heat_intervals.csv"] == 56586
    with ZipFile(ARCHIVE) as source, ZipFile(BytesIO(public_archive(dataset))) as saved:
        assert sorted(saved.namelist()) == sorted(
            name for name in source.namelist() if name.startswith(PUBLIC_ROOT)
            and name.endswith(".csv")
        )
        assert all(saved.read(name) == source.read(name) for name in saved.namelist())


def test_batch_parity_pricing_and_idempotence(staging):
    target, uow, _, service = staging
    first = service.refresh("heat")
    assert first.status == "published"
    state = uow.read_snapshot()
    rows = {item.source_interval_id: item for item in first.batch.results}
    assert len(rows) == 18855
    assert sum(x.forecast_status == "available" for x in rows.values()) == 11074
    assert {r.forecast_status for r in rows.values()} == {
        "available", "insufficient_data", "not_applicable",
    }
    with ZipFile(ARCHIVE) as source:
        scored = heat_norm.score_bundle(heat_norm.periods(source)[2], heat_norm.BUNDLE)
    for item in scored.itertuples():
        result = rows[item.Index]
        assert result.branch_id == source_uuid(
            state.ml_dataset.source_sha256, "branch", item.branch_id,
        )
        assert result.period_start.isoformat() == item.start_date
        assert result.period_end.isoformat() == item.end_date
        assert result.forecast == Decimal(str(item.expected_gcal))
        assert result.upper_bound == Decimal(str(item.q95_cal95))
        assert result.excess == max(result.actual - result.forecast, Decimal(0))
        assert (result.anomaly_status == "above_threshold") == (result.actual > result.upper_bound)
        if result.excess_cost is not None:
            assert result.excess_cost == (result.excess * result.tariff).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP,
            )
    assert any(x.excess > 0 and x.excess_cost is None for x in rows.values() if x.excess)
    assert any(x.excess_cost is not None and x.excess_cost > 0 for x in rows.values())
    before = target.read_bytes()
    assert service.current("heat") == first.batch
    assert service.refresh("heat").status == "unchanged"
    assert all(service.refresh(resource).status == "unsupported" for resource in (
        "electricity", "water", "gas",
    ))
    assert uow.read_snapshot().revision == state.revision
    assert target.read_bytes() == before

    class BrokenAdapter(HeatResourceAdapter):
        def model_version(self):
            return "0" * 64

        def predict_batch(self, dataset, model_version):
            raise ValueError("broken artifact")

    broken = ForecastService(uow, {"heat": BrokenAdapter(heat_norm.BUNDLE)})
    assert broken.current("heat") is None
    with pytest.raises(ForecastRefreshError, match="broken artifact"):
        broken.refresh("heat")
    assert target.read_bytes() == before


def test_damaged_or_partial_batch_does_not_publish(staging):
    target, uow, _, service = staging
    batch = service.refresh("heat").batch
    state = uow.read_snapshot()
    before = target.read_bytes()
    for invalid in (
        replace(batch, results=batch.results[:-1]),
        replace(batch, results=(*batch.results, batch.results[0])),
    ):
        with pytest.raises(ValidationDomainError), uow.transaction(
            expected_revision=state.revision,
        ) as tx:
            tx.forecasts.replace(invalid)
        assert target.read_bytes() == before
