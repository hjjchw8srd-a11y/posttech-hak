import os
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median

import pytest

from app.domain.access_scope import build_access_scope
from app.domain.calculations import build_consumption_report
from app.domain.clock import parse_utc_datetime
from app.domain.common import (
    CustomFieldValueType,
    ReadingQuality,
    RoleCode,
    TaskStatus,
)
from app.seed.cli import execute_seed
from app.seed.config import DEFAULT_AS_OF_ISO, DEFAULT_SEED, SEED_MONTHS
from app.seed.generator import build_seed_snapshot
from app.services.recommendations import MIN_PEERS, compute_peer_baselines
from app.storage.codec import encode_snapshot_bytes
from app.storage.dataset_base import DatasetBase
from app.storage.json_uow import JsonUnitOfWork, load_and_validate_snapshot
from app.storage.validator import validate_snapshot


@pytest.mark.seed
def test_dataset_21_benchmark_coverage() -> None:
    demo_dir = os.environ.get("POSTCODE_RECEIPT_DEMO_DIR")
    if not demo_dir:
        pytest.skip("Укажите POSTCODE_RECEIPT_DEMO_DIR для проверки поставки 2.1.")

    app_dir = Path(demo_dir) / "app"
    base = DatasetBase(app_dir / "dataset-2.1.zip")
    snapshot = load_and_validate_snapshot(app_dir / "demo-state.json", base)
    owner = next(user for user in snapshot.users if user.role_code == RoleCode.NETWORK_OWNER)
    scope = build_access_scope(owner, snapshot)
    original_ids = {
        branch_id for branch_id, code in base.branch_codes.items() if not code.startswith("OPS-P")
    }
    assert len(original_ids) == 2000
    assert len(base.branch_codes) - len(original_ids) == 2019
    assert len(scope.allowed_branch_ids) == 4019

    november = list(build_consumption_report(snapshot, scope, month="2025-11").rows)
    baselines = compute_peer_baselines(november, snapshot)
    actual = [
        row for row in november
        if row.branch_id in original_ids and row.quantity is not None and not row.is_estimated
    ]
    assert Counter(row.resource_code for row in actual) == {
        "electricity": 2000, "heat": 2000, "water": 2000, "gas": 545,
    }
    assert {row.branch_id for row in actual} == original_ids
    for row in actual:
        baseline = baselines[(row.branch_id, row.resource_type_id)]
        assert baseline.expected is not None and baseline.expected > 0
        assert baseline.peer_count >= MIN_PEERS and baseline.reason is None

    assert base.holdout_month == "2025-12"
    december = list(build_consumption_report(snapshot, scope, month=base.holdout_month).rows)
    december_baselines = compute_peer_baselines(december, snapshot)
    held_out = [row for row in december if row.branch_id in original_ids]
    assert len(held_out) == len(actual)
    assert all(row.quantity is None for row in held_out)
    assert all(
        december_baselines[(row.branch_id, row.resource_type_id)].reason
        == "missing_boundary_reading"
        for row in held_out
    )


@pytest.mark.seed
def test_two_seeds_produce_byte_identical_snapshots() -> None:
    as_of = parse_utc_datetime(DEFAULT_AS_OF_ISO)
    snap1, manifest1 = build_seed_snapshot(seed=DEFAULT_SEED, as_of=as_of)
    snap2, manifest2 = build_seed_snapshot(seed=DEFAULT_SEED, as_of=as_of)

    assert manifest1.snapshot_sha256 == manifest2.snapshot_sha256
    assert manifest1.scenario_ids == manifest2.scenario_ids
    assert encode_snapshot_bytes(snap1) == encode_snapshot_bytes(snap2)


@pytest.mark.seed
def test_seed_structural_counts_and_fk_invariants() -> None:
    snap, manifest = build_seed_snapshot()
    validate_snapshot(snap)

    assert snap.schema_version == 1
    assert snap.revision == 0
    assert snap.is_demo is True
    assert len(snap.regions) == 4
    assert len(snap.settlements) == 8
    assert len(snap.branches) == 64
    assert len({b.postal_code for b in snap.branches}) == 64
    assert len(manifest.counts) > 0
    assert len({v.month for v in snap.visitor_statistics}) == 12
    assert {v.month for v in snap.visitor_statistics} == set(SEED_MONTHS)
    assert {r.code for r in snap.roles} == {
        RoleCode.EMPLOYEE,
        RoleCode.ENGINEER,
        RoleCode.NETWORK_OWNER,
    }
    assert {u.role_code for u in snap.users} == {RoleCode.EMPLOYEE, RoleCode.NETWORK_OWNER}
    assert {d.value_type for d in snap.custom_field_definitions} == set(CustomFieldValueType)
    assert snap.sessions == ()
    assert snap.import_previews == ()
    assert snap.idempotency_records == ()
    assert snap.notifications == ()
    assert snap.audit_logs == ()


@pytest.mark.seed
def test_seed_scenarios_quantitative_verification() -> None:
    as_of = parse_utc_datetime(DEFAULT_AS_OF_ISO)
    snap, manifest = build_seed_snapshot(as_of=as_of)

    expected_scenarios = {
        "electricity_spike",
        "water_leak",
        "missing_boundary",
        "estimated_reading",
        "zero_visitors",
        "tariff_change",
        "replacement_meter",
        "overdue_verification",
        "overdue_maintenance",
        "tie_scores",
        "insufficient_cohort",
        "custom_required_field",
    }
    assert expected_scenarios.issubset(set(manifest.scenario_ids.keys()))

    res_by_code = {r.code: r for r in snap.resource_types}
    elec_id = res_by_code["electricity"].id
    water_id = res_by_code["water"].id
    settlement_by_id = {s.id: s for s in snap.settlements}
    readings_by_meter: dict = {}
    for reading in snap.meter_readings:
        readings_by_meter.setdefault(reading.meter_id, []).append(reading)

    oct_start = parse_utc_datetime("2026-09-30T21:00:00Z")
    oct_end = parse_utc_datetime("2026-10-31T21:00:00Z")

    def branch_oct_consumption(branch_id, resource_type_id) -> Decimal:
        branch_meters = [
            m
            for m in snap.meters
            if m.branch_id == branch_id and m.resource_type_id == resource_type_id
        ]
        total = Decimal("0")
        for meter in branch_meters:
            pts = sorted(readings_by_meter[meter.id], key=lambda item: item.measured_at)
            assert all(p.quality == ReadingQuality.ACTUAL for p in pts)
            seg_start = max(oct_start, meter.installed_at)
            seg_end = min(oct_end, meter.retired_at) if meter.retired_at is not None else oct_end
            if seg_start >= seg_end:
                continue
            start_pt = next(p for p in pts if p.measured_at == seg_start)
            end_pt = next(p for p in pts if p.measured_at == seg_end)
            total += (end_pt.value - start_pt.value) * meter.multiplier
        return total

    tver_city = next(s for s in snap.settlements if s.code == "tver-city")
    tver_main = [
        b
        for b in snap.branches
        if b.settlement_id == tver_city.id and b.weekly_open_hours == Decimal("40")
    ]
    assert len(tver_main) == 6

    spike_branch_id = manifest.scenario_ids["electricity_spike"]
    spike_branch = next(b for b in tver_main if str(b.id) == spike_branch_id)
    spike_intensity = branch_oct_consumption(spike_branch.id, elec_id) / spike_branch.area_m2
    peer_intensities = [
        branch_oct_consumption(b.id, elec_id) / b.area_m2
        for b in tver_main
        if b.id != spike_branch.id
    ]
    assert spike_intensity == Decimal("15")
    assert median(peer_intensities) == Decimal("10")
    assert ((spike_intensity - median(peer_intensities)) / median(peer_intensities)) == Decimal(
        "0.5"
    )

    tie_a = next(b for b in tver_main if str(b.id) == manifest.scenario_ids["tie_scores"])
    tie_b = next(b for b in tver_main if str(b.id) == manifest.scenario_ids["tie_scores_peer"])
    assert (branch_oct_consumption(tie_a.id, elec_id) / tie_a.area_m2) == (
        branch_oct_consumption(tie_b.id, elec_id) / tie_b.area_m2
    )

    tariff_branch_id = manifest.scenario_ids["tariff_change"]
    oct_tariffs = [
        t
        for t in snap.tariffs
        if str(t.branch_id) == tariff_branch_id and t.resource_type_id == elec_id
    ]
    assert len(oct_tariffs) == 2
    mid_oct = parse_utc_datetime("2026-10-15T21:00:00Z")
    tariff_meter = next(
        m
        for m in snap.meters
        if str(m.branch_id) == tariff_branch_id and m.resource_type_id == elec_id
    )
    assert any(
        r.measured_at == mid_oct and r.quality == ReadingQuality.ACTUAL
        for r in readings_by_meter[tariff_meter.id]
    )

    rep_meter = next(
        m for m in snap.meters if str(m.id) == manifest.scenario_ids["replacement_meter"]
    )
    assert rep_meter.replacement_of_id is not None
    old_meter = next(m for m in snap.meters if m.id == rep_meter.replacement_of_id)
    assert old_meter.retired_at == rep_meter.installed_at

    pskov_city = next(s for s in snap.settlements if s.code == "pskov-city")
    pskov_main = [
        b
        for b in snap.branches
        if b.settlement_id == pskov_city.id and b.weekly_open_hours == Decimal("40")
    ]
    assert len(pskov_main) == 6
    leak_branch = next(b for b in pskov_main if str(b.id) == manifest.scenario_ids["water_leak"])
    visitors_oct = {
        v.branch_id: v.visitors for v in snap.visitor_statistics if v.month == "2026-10"
    }
    leak_intensity = branch_oct_consumption(leak_branch.id, water_id) / Decimal(
        visitors_oct[leak_branch.id]
    )
    water_peers = [
        branch_oct_consumption(b.id, water_id) / Decimal(visitors_oct[b.id])
        for b in pskov_main
        if b.id != leak_branch.id
    ]
    assert ((leak_intensity - median(water_peers)) / median(water_peers)) == Decimal("0.6")

    missing_branch_id = manifest.scenario_ids["missing_boundary"]
    missing_meter = next(
        m
        for m in snap.meters
        if str(m.branch_id) == missing_branch_id and m.resource_type_id == elec_id
    )
    assert not any(r.measured_at == oct_end for r in readings_by_meter[missing_meter.id])

    est_branch_id = manifest.scenario_ids["estimated_reading"]
    est_meter = next(
        m
        for m in snap.meters
        if str(m.branch_id) == est_branch_id and m.resource_type_id == elec_id
    )
    assert any(
        r.measured_at == oct_end and r.quality == ReadingQuality.ESTIMATED
        for r in readings_by_meter[est_meter.id]
    )

    zero_vis_branch_id = manifest.scenario_ids["zero_visitors"]
    assert any(
        str(v.branch_id) == zero_vis_branch_id and v.month == "2026-10" and v.visitors == 0
        for v in snap.visitor_statistics
    )

    insuff_branch = next(
        b for b in snap.branches if str(b.id) == manifest.scenario_ids["insufficient_cohort"]
    )
    cohort_peers = [
        b
        for b in snap.branches
        if b.branch_type_id == insuff_branch.branch_type_id
        and b.heating_kind == insuff_branch.heating_kind
        and b.weekly_open_hours == insuff_branch.weekly_open_hours
        and settlement_by_id[b.settlement_id].region_id is not None
    ]
    assert len(cohort_peers) == 1

    overdue_verif = next(
        t
        for t in snap.maintenance_tasks
        if str(t.id) == manifest.scenario_ids["overdue_verification"]
    )
    overdue_maint = next(
        t
        for t in snap.maintenance_tasks
        if str(t.id) == manifest.scenario_ids["overdue_maintenance"]
    )
    assert overdue_verif.due_at < as_of and overdue_verif.status == TaskStatus.PLANNED
    assert overdue_maint.due_at < as_of and overdue_maint.status == TaskStatus.IN_PROGRESS

    req_field = next(d for d in snap.custom_field_definitions if d.key == "has_smart_thermostat")
    req_branch_id = manifest.scenario_ids["custom_required_field"]
    assert not any(
        str(v.entity_id) == req_branch_id and v.definition_id == req_field.id
        for v in snap.custom_field_values
    )
    assert sum(1 for v in snap.custom_field_values if v.definition_id == req_field.id) == 63
    assert any(r.code == "solid_fuel" for r in snap.resource_types)
    assert isinstance(datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00")), datetime)


@pytest.mark.seed
def test_seed_cli_preserves_user_edits_and_requires_confirm_for_reset(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    backend_dir = str(Path(__file__).resolve().parents[2])
    env = {**os.environ, "PYTHONPATH": backend_dir}

    first = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.seed",
            "--seed",
            str(DEFAULT_SEED),
            "--as-of",
            DEFAULT_AS_OF_ISO,
            "--data-dir",
            str(data_dir),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert first.returncode == 0, first.stderr

    state_file = data_dir / "demo-state.json"
    assert state_file.exists()

    uow = JsonUnitOfWork(state_file)
    snap = uow.read_snapshot()
    admin = next(u for u in snap.users if u.role_code == RoleCode.NETWORK_OWNER)
    admin_scope = build_access_scope(admin, snap)
    target = snap.branches[0]
    with uow.transaction() as tx:
        tx.branches.update(
            replace(target, address="Пользовательское изменение"),
            admin_scope,
            expected_version=1,
        )

    second = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.seed",
            "--seed",
            str(DEFAULT_SEED),
            "--as-of",
            DEFAULT_AS_OF_ISO,
            "--data-dir",
            str(data_dir),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert second.returncode == 0, second.stderr
    assert (
        next(b for b in uow.read_snapshot().branches if b.id == target.id).address
        == "Пользовательское изменение"
    )

    state_file.unlink()
    skipped_with_backup = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.seed",
            "--seed",
            str(DEFAULT_SEED),
            "--as-of",
            DEFAULT_AS_OF_ISO,
            "--data-dir",
            str(data_dir),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert skipped_with_backup.returncode == 0
    assert not state_file.exists()

    created_again, _ = execute_seed(state_file=state_file, reset_demo=True, confirm=True)
    assert created_again is True
    assert state_file.exists()

    rejected = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.seed",
            "--reset-demo",
            "--data-dir",
            str(data_dir),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rejected.returncode != 0

    confirmed = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.seed",
            "--seed",
            str(DEFAULT_SEED),
            "--as-of",
            DEFAULT_AS_OF_ISO,
            "--reset-demo",
            "--confirm",
            "--data-dir",
            str(data_dir),
        ],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert confirmed.returncode == 0, confirmed.stderr
    assert list(data_dir.glob("demo-state.pre-reset.*.backup.json"))
