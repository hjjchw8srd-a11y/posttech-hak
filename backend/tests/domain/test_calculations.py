from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from legacy_seed.generator import build_seed_snapshot

from app.domain.access_scope import AccessScope
from app.domain.calculations import (
    adjacent_months,
    build_consumption_report,
    calculate_delta,
    evaluate_branch_resource_month,
    month_period_bounds_utc,
    round_money,
    same_month_previous_year,
)
from app.domain.common import (
    MeterRecord,
    NotFoundError,
    QualityStatus,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    ResourceTypeRecord,
    RoleCode,
    TariffRecord,
    ValidationDomainError,
    VisitorRecord,
)
from app.services.calculations import CalculationsService

pytestmark = pytest.mark.domain

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


class _StubUow:
    def __init__(self, snapshot: ReadSnapshot) -> None:
        self._snapshot = snapshot

    def read_snapshot(self) -> ReadSnapshot:
        return self._snapshot


def _base_scope() -> AccessScope:
    return AccessScope(
        user_id=uuid4(),
        role_code=RoleCode.ADMIN,
        scope_revision=1,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )


def _resource_by_code(snap: ReadSnapshot, code: str) -> ResourceTypeRecord:
    return next(item for item in snap.resource_types if item.code == code)


def _isolated_setup(
    *,
    tz_name: str = "Europe/Moscow",
    area_m2: Decimal = Decimal("100"),
) -> tuple[ReadSnapshot, UUID, ResourceTypeRecord, ResourceTypeRecord]:
    snap, _ = build_seed_snapshot()
    base_branch = snap.branches[0]
    branch = replace(base_branch, timezone=tz_name, area_m2=area_m2, archived_at=None)
    elec = _resource_by_code(snap, "electricity")
    water = _resource_by_code(snap, "water")
    clean = replace(
        snap,
        branches=(branch,),
        meters=(),
        meter_readings=(),
        tariffs=(),
        visitor_statistics=(),
    )
    return clean, branch.id, elec, water


def _make_meter(
    branch_id: UUID,
    resource_type_id: UUID,
    *,
    multiplier: Decimal = Decimal("1"),
    installed_at: datetime,
    retired_at: datetime | None = None,
    initial_value: Decimal = Decimal("0"),
    replacement_of_id: UUID | None = None,
) -> MeterRecord:
    return MeterRecord(
        id=uuid4(),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        archived_at=None,
        branch_id=branch_id,
        resource_type_id=resource_type_id,
        serial_number="M-001",
        multiplier=multiplier,
        installed_at=installed_at,
        retired_at=retired_at,
        initial_value=initial_value,
        replacement_of_id=replacement_of_id,
        equipment_id=None,
    )


def _make_reading(
    meter_id: UUID,
    measured_at: datetime,
    value: Decimal,
    *,
    quality: ReadingQuality = ReadingQuality.ACTUAL,
) -> ReadingRecord:
    return ReadingRecord(
        id=uuid4(),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        archived_at=None,
        meter_id=meter_id,
        measured_at=measured_at,
        value=value,
        source=ReadingSource.MANUAL,
        quality=quality,
    )


def _make_tariff(
    branch_id: UUID,
    resource_type_id: UUID,
    valid_from: datetime,
    valid_to: datetime | None,
    price_per_unit: Decimal,
) -> TariffRecord:
    return TariffRecord(
        id=uuid4(),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        archived_at=None,
        branch_id=branch_id,
        resource_type_id=resource_type_id,
        valid_from=valid_from,
        valid_to=valid_to,
        price_per_unit=price_per_unit,
        currency="RUB",
    )


def _make_visitor(branch_id: UUID, month: str, visitors: int) -> VisitorRecord:
    return VisitorRecord(
        id=uuid4(),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        archived_at=None,
        branch_id=branch_id,
        month=month,
        visitors=visitors,
    )


def test_month_period_bounds_utc_uses_branch_timezone() -> None:
    msk_from, msk_to = month_period_bounds_utc("2026-10", "Europe/Moscow")
    assert msk_from == datetime(2026, 9, 30, 21, 0, tzinfo=UTC)
    assert msk_to == datetime(2026, 10, 31, 21, 0, tzinfo=UTC)

    vvo_from, vvo_to = month_period_bounds_utc("2026-01", "Asia/Vladivostok")
    assert vvo_from == datetime(2025, 12, 31, 14, 0, tzinfo=UTC)
    assert vvo_to == datetime(2026, 1, 31, 14, 0, tzinfo=UTC)

    assert adjacent_months("2026-01") == ("2025-12", "2026-02")
    assert adjacent_months("2026-12") == ("2026-11", "2027-01")
    assert same_month_previous_year("2026-10") == "2025-10"

    with pytest.raises(ValidationDomainError):
        month_period_bounds_utc("2026-13", "Europe/Moscow")


def test_calculate_delta_rules() -> None:
    assert calculate_delta(Decimal("120"), Decimal("100")) == (Decimal("20"), Decimal("20"))
    assert calculate_delta(Decimal("90"), Decimal("100")) == (Decimal("-10"), Decimal("-10"))
    assert calculate_delta(Decimal("50"), Decimal("0")) == (Decimal("50"), None)
    assert calculate_delta(None, Decimal("100")) == (None, None)
    assert calculate_delta(Decimal("100"), None) == (None, None)
    assert round_money(Decimal("0.005")) == Decimal("0.01")


def test_control_example_multiplier_cost_and_intensities() -> None:
    snap, branch_id, elec, water = _isolated_setup(area_m2=Decimal("100"))
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")

    m_elec = _make_meter(
        branch_id,
        elec.id,
        multiplier=Decimal("2"),
        installed_at=p_from - timedelta(days=30),
        initial_value=Decimal("0"),
    )
    m_water = _make_meter(
        branch_id,
        water.id,
        multiplier=Decimal("1"),
        installed_at=p_from - timedelta(days=30),
        initial_value=Decimal("0"),
    )
    populated = replace(
        snap,
        meters=(m_elec, m_water),
        meter_readings=(
            _make_reading(m_elec.id, p_from, Decimal("1000")),
            _make_reading(m_elec.id, p_to, Decimal("1250")),
            _make_reading(m_water.id, p_from, Decimal("10")),
            _make_reading(m_water.id, p_to, Decimal("510")),
        ),
        tariffs=(
            _make_tariff(branch_id, elec.id, p_from - timedelta(days=30), None, Decimal("6")),
            _make_tariff(branch_id, water.id, p_from - timedelta(days=30), None, Decimal("40")),
        ),
        visitor_statistics=(_make_visitor(branch_id, "2026-10", 250),),
    )

    branch = populated.branches[0]
    elec_row = evaluate_branch_resource_month(branch, elec, "2026-10", populated)
    assert elec_row.quantity == Decimal("500")
    assert elec_row.cost_rub == Decimal("3000.00")
    assert elec_row.intensity_area == Decimal("5")
    assert elec_row.intensity_visitors == Decimal("2")
    assert elec_row.quality == QualityStatus.COMPLETE
    assert elec_row.reason is None

    water_row = evaluate_branch_resource_month(branch, water, "2026-10", populated)
    assert water_row.quantity == Decimal("500")
    assert water_row.cost_rub == Decimal("20000.00")
    assert water_row.intensity_visitors == Decimal("2")
    assert water_row.quality == QualityStatus.COMPLETE


def test_zero_visitors_and_zero_area_rules() -> None:
    snap, branch_id, elec, water = _isolated_setup(area_m2=Decimal("0"))
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")

    m_elec = _make_meter(branch_id, elec.id, installed_at=p_from)
    m_water = _make_meter(branch_id, water.id, installed_at=p_from)
    populated = replace(
        snap,
        meters=(m_elec, m_water),
        meter_readings=(
            _make_reading(m_elec.id, p_from, Decimal("10")),
            _make_reading(m_elec.id, p_to, Decimal("10")),
            _make_reading(m_water.id, p_from, Decimal("10")),
            _make_reading(m_water.id, p_to, Decimal("20")),
        ),
        tariffs=(
            _make_tariff(branch_id, elec.id, p_from, None, Decimal("0")),
            _make_tariff(branch_id, water.id, p_from, None, Decimal("40")),
        ),
        visitor_statistics=(_make_visitor(branch_id, "2026-10", 0),),
    )

    branch = populated.branches[0]
    elec_row = evaluate_branch_resource_month(branch, elec, "2026-10", populated)
    assert elec_row.quantity == Decimal("0")
    assert elec_row.cost_rub == Decimal("0.00")
    assert elec_row.intensity_area is None
    assert elec_row.intensity_visitors is None
    assert elec_row.quality == QualityStatus.COMPLETE

    water_row = evaluate_branch_resource_month(branch, water, "2026-10", populated)
    assert water_row.quantity == Decimal("10")
    assert water_row.cost_rub == Decimal("400.00")
    assert water_row.intensity_area is None
    assert water_row.intensity_visitors is None
    assert water_row.quality == QualityStatus.PARTIAL
    assert water_row.reason == "zero_visitors"


def test_tariff_change_with_and_without_boundary_reading() -> None:
    snap, branch_id, elec, _ = _isolated_setup()
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")
    mid = p_from + timedelta(days=15)

    meter = _make_meter(branch_id, elec.id, installed_at=p_from)
    tariffs = (
        _make_tariff(branch_id, elec.id, p_from, mid, Decimal("5")),
        _make_tariff(branch_id, elec.id, mid, None, Decimal("6")),
    )

    with_mid = replace(
        snap,
        meters=(meter,),
        meter_readings=(
            _make_reading(meter.id, p_from, Decimal("100")),
            _make_reading(meter.id, mid, Decimal("160")),
            _make_reading(meter.id, p_to, Decimal("200")),
        ),
        tariffs=tariffs,
    )
    row_ok = evaluate_branch_resource_month(with_mid.branches[0], elec, "2026-10", with_mid)
    assert row_ok.quantity == Decimal("100")
    assert row_ok.cost_rub == Decimal("540.00")
    assert row_ok.single_tariff_price is None
    assert len(row_ok.tariff_segments) == 2
    assert row_ok.quality == QualityStatus.COMPLETE

    without_mid = replace(
        with_mid,
        meter_readings=(
            _make_reading(meter.id, p_from, Decimal("100")),
            _make_reading(meter.id, p_to, Decimal("200")),
        ),
    )
    row_partial = evaluate_branch_resource_month(
        without_mid.branches[0], elec, "2026-10", without_mid
    )
    assert row_partial.quantity == Decimal("100")
    assert row_partial.cost_rub is None
    assert row_partial.tariff_segments == ()
    assert row_partial.quality == QualityStatus.PARTIAL
    assert row_partial.reason == "tariff_boundary_reading_missing"


def test_replacement_chain_continuity_and_broken_chain() -> None:
    snap, branch_id, elec, _ = _isolated_setup()
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")
    mid = p_from + timedelta(days=15)

    old_meter = _make_meter(branch_id, elec.id, installed_at=p_from, retired_at=mid)
    new_meter = _make_meter(
        branch_id,
        elec.id,
        installed_at=mid,
        initial_value=Decimal("0"),
        replacement_of_id=old_meter.id,
    )
    populated = replace(
        snap,
        meters=(old_meter, new_meter),
        meter_readings=(
            _make_reading(old_meter.id, p_from, Decimal("900")),
            _make_reading(old_meter.id, mid, Decimal("1000")),
            _make_reading(new_meter.id, mid, Decimal("0")),
            _make_reading(new_meter.id, p_to, Decimal("50")),
        ),
        tariffs=(_make_tariff(branch_id, elec.id, p_from, None, Decimal("6")),),
    )
    row = evaluate_branch_resource_month(populated.branches[0], elec, "2026-10", populated)
    assert row.quantity == Decimal("150")
    assert row.cost_rub == Decimal("900.00")
    assert row.quality == QualityStatus.COMPLETE

    broken_new = replace(new_meter, installed_at=mid + timedelta(hours=1))
    broken = replace(populated, meters=(old_meter, broken_new))
    broken_row = evaluate_branch_resource_month(broken.branches[0], elec, "2026-10", broken)
    assert broken_row.quantity is None
    assert broken_row.cost_rub is None
    assert broken_row.quality == QualityStatus.INSUFFICIENT
    assert broken_row.reason == "replacement_chain_broken"

    late_single = _make_meter(branch_id, elec.id, installed_at=mid)
    late = replace(
        populated,
        meters=(late_single,),
        meter_readings=(
            _make_reading(late_single.id, mid, Decimal("0")),
            _make_reading(late_single.id, p_to, Decimal("10")),
        ),
    )
    late_row = evaluate_branch_resource_month(late.branches[0], elec, "2026-10", late)
    assert late_row.quantity is None
    assert late_row.quality == QualityStatus.INSUFFICIENT
    assert late_row.reason == "incomplete_period_coverage"


def test_segment_rounding_round_half_up_before_summing() -> None:
    snap, branch_id, elec, _ = _isolated_setup()
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")
    mid = p_from + timedelta(days=15)

    meter = _make_meter(branch_id, elec.id, installed_at=p_from)
    populated = replace(
        snap,
        meters=(meter,),
        meter_readings=(
            _make_reading(meter.id, p_from, Decimal("1.00")),
            _make_reading(meter.id, mid, Decimal("1.01")),
            _make_reading(meter.id, p_to, Decimal("1.02")),
        ),
        tariffs=(
            _make_tariff(branch_id, elec.id, p_from, mid, Decimal("0.50")),
            _make_tariff(branch_id, elec.id, mid, None, Decimal("0.50")),
        ),
    )
    row = evaluate_branch_resource_month(populated.branches[0], elec, "2026-10", populated)
    assert row.quantity == Decimal("0.02")
    assert row.cost_rub == Decimal("0.02")
    assert [seg.cost_rub for seg in row.tariff_segments] == [Decimal("0.01"), Decimal("0.01")]


def test_tariff_gap_and_multiple_meters_incomplete_boundary() -> None:
    snap, branch_id, elec, _ = _isolated_setup()
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")
    mid = p_from + timedelta(days=15)

    m1 = _make_meter(branch_id, elec.id, installed_at=p_from)
    m2 = _make_meter(branch_id, elec.id, installed_at=p_from)

    gap_snap = replace(
        snap,
        meters=(m1,),
        meter_readings=(
            _make_reading(m1.id, p_from, Decimal("10")),
            _make_reading(m1.id, p_to, Decimal("30")),
        ),
        tariffs=(_make_tariff(branch_id, elec.id, p_from, mid, Decimal("5")),),
    )
    gap_row = evaluate_branch_resource_month(gap_snap.branches[0], elec, "2026-10", gap_snap)
    assert gap_row.quantity == Decimal("20")
    assert gap_row.cost_rub is None
    assert gap_row.quality == QualityStatus.PARTIAL
    assert gap_row.reason == "tariff_gap"

    multi_incomplete = replace(
        snap,
        meters=(m1, m2),
        meter_readings=(
            _make_reading(m1.id, p_from, Decimal("10")),
            _make_reading(m1.id, p_to, Decimal("30")),
            _make_reading(m2.id, p_from, Decimal("100")),
        ),
        tariffs=(_make_tariff(branch_id, elec.id, p_from, None, Decimal("5")),),
    )
    multi_row = evaluate_branch_resource_month(
        multi_incomplete.branches[0], elec, "2026-10", multi_incomplete
    )
    assert multi_row.quantity is None
    assert multi_row.cost_rub is None
    assert multi_row.quality == QualityStatus.INSUFFICIENT
    assert multi_row.reason == "missing_boundary_reading"

    negative_snap = replace(
        gap_snap,
        meter_readings=(
            _make_reading(m1.id, p_from, Decimal("30")),
            _make_reading(m1.id, p_to, Decimal("10")),
        ),
    )
    neg_row = evaluate_branch_resource_month(
        negative_snap.branches[0], elec, "2026-10", negative_snap
    )
    assert neg_row.quantity is None
    assert neg_row.reason == "negative_reading_delta"


def test_estimated_reading_keeps_official_values_none() -> None:
    snap, branch_id, elec, _ = _isolated_setup()
    p_from, p_to = month_period_bounds_utc("2026-10", "Europe/Moscow")

    meter = _make_meter(branch_id, elec.id, installed_at=p_from)
    est_snap = replace(
        snap,
        meters=(meter,),
        meter_readings=(
            _make_reading(meter.id, p_from, Decimal("100")),
            _make_reading(meter.id, p_to, Decimal("180"), quality=ReadingQuality.ESTIMATED),
        ),
        tariffs=(_make_tariff(branch_id, elec.id, p_from, None, Decimal("6")),),
    )
    row = evaluate_branch_resource_month(est_snap.branches[0], elec, "2026-10", est_snap)
    assert row.is_estimated is True
    assert row.quantity is None
    assert row.cost_rub is None
    assert row.estimated_quantity == Decimal("80")
    assert row.estimated_cost_rub == Decimal("480.00")
    assert row.quality == QualityStatus.INSUFFICIENT
    assert row.reason == "estimated_reading"


def test_seed_scenarios_and_report_aggregation_and_service() -> None:
    snap, meta = build_seed_snapshot()
    elec = _resource_by_code(snap, "electricity")
    water = _resource_by_code(snap, "water")
    by_id = {b.id: b for b in snap.branches}

    tariff_branch = by_id[UUID(meta.scenario_ids["tariff_change"])]
    tariff_row = evaluate_branch_resource_month(tariff_branch, elec, "2026-10", snap)
    assert tariff_row.quality == QualityStatus.COMPLETE
    assert len(tariff_row.tariff_segments) == 2
    assert tariff_row.cost_rub is not None

    repl_meter = next(
        m for m in snap.meters if m.id == UUID(meta.scenario_ids["replacement_meter"])
    )
    repl_branch = by_id[repl_meter.branch_id]
    repl_row = evaluate_branch_resource_month(repl_branch, elec, "2026-10", snap)
    assert repl_row.quality == QualityStatus.COMPLETE
    assert repl_row.quantity is not None

    missing_branch = by_id[UUID(meta.scenario_ids["missing_boundary"])]
    missing_row = evaluate_branch_resource_month(missing_branch, elec, "2026-10", snap)
    assert missing_row.quality == QualityStatus.INSUFFICIENT
    assert missing_row.quantity is None
    assert missing_row.reason == "missing_boundary_reading"

    est_branch = by_id[UUID(meta.scenario_ids["estimated_reading"])]
    est_row = evaluate_branch_resource_month(est_branch, elec, "2026-10", snap)
    assert est_row.is_estimated is True
    assert est_row.quantity is None
    assert est_row.estimated_quantity is not None

    zv_branch = by_id[UUID(meta.scenario_ids["zero_visitors"])]
    zv_row = evaluate_branch_resource_month(zv_branch, water, "2026-10", snap)
    assert zv_row.visitors == 0
    assert zv_row.intensity_visitors is None
    assert zv_row.quality == QualityStatus.PARTIAL
    assert zv_row.reason == "zero_visitors"

    global_report = build_consumption_report(snap, _base_scope(), month="2026-10")
    assert global_report.total_cost_rub is None
    assert global_report.known_total_rub > Decimal("0")
    assert global_report.complete_count < global_report.expected_count
    assert global_report.quality == QualityStatus.PARTIAL

    settlement_region = {s.id: s.region_id for s in snap.settlements}
    target_region_id = settlement_region[tariff_branch.settlement_id]
    expected_region_branch_ids = frozenset(
        b.id for b in snap.branches if settlement_region[b.settlement_id] == target_region_id
    )
    scoped_report = build_consumption_report(
        snap,
        AccessScope(
            user_id=uuid4(),
            role_code=RoleCode.REGIONAL_MANAGER,
            scope_revision=1,
            is_global=False,
            allowed_region_ids=frozenset({target_region_id}),
            allowed_branch_ids=expected_region_branch_ids,
            primary_branch_id=None,
        ),
        month="2026-10",
    )
    assert all(b.branch_id in expected_region_branch_ids for b in scoped_report.branch_summaries)

    service = CalculationsService(_StubUow(snap))
    cmp = service.build_period_comparison(
        _base_scope(),
        month="2026-10",
        branch_id=tariff_branch.id,
        resource_id="electricity",
    )
    assert cmp.current_month == "2026-10"
    assert cmp.previous_month == "2026-09"
    assert cmp.current_cost_rub == tariff_row.cost_rub
    assert cmp.previous_cost_rub is not None
    assert cmp.delta_abs_rub is not None
    assert cmp.delta_pct is not None


def test_archived_resource_type_preserves_historical_report_and_scope() -> None:
    snap, _ = build_seed_snapshot()
    first_branch = snap.branches[0]
    elec = _resource_by_code(snap, "electricity")
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    first_region_id = settlement_region[first_branch.settlement_id]
    foreign_branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] != first_region_id
    )

    before_all = build_consumption_report(
        snap, _base_scope(), month="2026-10", branch_id=first_branch.id
    )
    before_elec = build_consumption_report(
        snap,
        _base_scope(),
        month="2026-10",
        branch_id=first_branch.id,
        resource_id=str(elec.id),
    )
    assert {r.resource_code: r.cost_rub for r in before_all.rows} == {
        "electricity": Decimal("7980.00"),
        "heat": Decimal("33600.00"),
        "water": Decimal("4320.00"),
    }
    assert before_all.total_cost_rub == Decimal("45900.00")
    assert before_all.complete_count == 3
    assert before_all.expected_count == 3
    assert before_all.quality == QualityStatus.COMPLETE

    unused_archived_rt = replace(
        elec,
        id=uuid4(),
        code="archived_unused",
        name="Архивный неиспользуемый",
        archived_at=NOW,
        active=False,
    )
    archived_rt_list = [
        replace(rt, archived_at=NOW, active=False) if rt.id == elec.id else rt
        for rt in snap.resource_types
    ]
    archived_rt_list.append(unused_archived_rt)
    archived_snap = replace(snap, resource_types=tuple(archived_rt_list))

    after_all = build_consumption_report(
        archived_snap, _base_scope(), month="2026-10", branch_id=first_branch.id
    )
    assert after_all.rows == before_all.rows
    assert after_all.branch_summaries == before_all.branch_summaries
    assert after_all.resource_breakdown == before_all.resource_breakdown
    assert after_all.total_cost_rub == Decimal("45900.00")
    assert after_all.complete_count == 3
    assert after_all.expected_count == 3
    assert after_all.quality == QualityStatus.COMPLETE

    after_elec_id = build_consumption_report(
        archived_snap,
        _base_scope(),
        month="2026-10",
        branch_id=first_branch.id,
        resource_id=str(elec.id),
    )
    after_elec_code = build_consumption_report(
        archived_snap,
        _base_scope(),
        month="2026-10",
        branch_id=first_branch.id,
        resource_id="electricity",
    )
    assert after_elec_id.rows == before_elec.rows
    assert after_elec_code.rows == before_elec.rows
    assert after_elec_id.total_cost_rub == Decimal("7980.00")

    rm_scope = AccessScope(
        user_id=uuid4(),
        role_code=RoleCode.REGIONAL_MANAGER,
        scope_revision=1,
        is_global=False,
        allowed_region_ids=frozenset({first_region_id}),
        allowed_branch_ids=frozenset(
            b.id
            for b in archived_snap.branches
            if settlement_region[b.settlement_id] == first_region_id
        ),
        primary_branch_id=None,
    )
    scoped_elec = CalculationsService(_StubUow(archived_snap)).build_consumption_report(
        rm_scope,
        month="2026-10",
        branch_id=first_branch.id,
        resource_id=str(elec.id),
    )
    assert scoped_elec.total_cost_rub == Decimal("7980.00")

    with pytest.raises(NotFoundError):
        build_consumption_report(
            archived_snap,
            rm_scope,
            month="2026-10",
            branch_id=foreign_branch.id,
            resource_id=str(elec.id),
        )

    first_elec_meters = {
        m.id
        for m in archived_snap.meters
        if m.branch_id == first_branch.id and m.resource_type_id == elec.id
    }
    annulled_snap = replace(
        archived_snap,
        meter_readings=tuple(
            replace(r, archived_at=NOW) if r.meter_id in first_elec_meters else r
            for r in archived_snap.meter_readings
        ),
    )
    annulled_report = build_consumption_report(
        annulled_snap,
        _base_scope(),
        month="2026-10",
        branch_id=first_branch.id,
        resource_id=str(elec.id),
    )
    assert annulled_report.rows[0].quantity is None
    assert annulled_report.rows[0].quality == QualityStatus.INSUFFICIENT
    assert annulled_report.rows[0].reason == "missing_boundary_reading"


def test_retired_meter_with_archived_resource_keeps_prior_months() -> None:
    snap, branch_id, elec, _ = _isolated_setup()
    sep_from, sep_to = month_period_bounds_utc("2026-09", "Europe/Moscow")
    oct_from, oct_to = month_period_bounds_utc("2026-10", "Europe/Moscow")
    mid_oct = oct_from + timedelta(days=15)

    old_meter = _make_meter(branch_id, elec.id, installed_at=sep_from, retired_at=mid_oct)
    new_meter = _make_meter(
        branch_id, elec.id, installed_at=mid_oct, replacement_of_id=old_meter.id
    )
    archived_elec = replace(elec, archived_at=NOW, active=False)
    updated_types = tuple(
        archived_elec if rt.id == elec.id else rt for rt in snap.resource_types
    )
    populated = replace(
        snap,
        resource_types=updated_types,
        meters=(old_meter, new_meter),
        meter_readings=(
            _make_reading(old_meter.id, sep_from, Decimal("100")),
            _make_reading(old_meter.id, sep_to, Decimal("200")),
            _make_reading(old_meter.id, mid_oct, Decimal("250")),
            _make_reading(new_meter.id, mid_oct, Decimal("0")),
            _make_reading(new_meter.id, oct_to, Decimal("60")),
        ),
        tariffs=(_make_tariff(branch_id, elec.id, sep_from, None, Decimal("5")),),
    )

    sep_report = build_consumption_report(
        populated, _base_scope(), month="2026-09", branch_id=branch_id
    )
    assert sep_report.rows[0].quantity == Decimal("100")
    assert sep_report.total_cost_rub == Decimal("500.00")

    oct_report = build_consumption_report(
        populated, _base_scope(), month="2026-10", branch_id=branch_id
    )
    assert oct_report.rows[0].quantity == Decimal("110")
    assert oct_report.total_cost_rub == Decimal("550.00")
