import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from types import MappingProxyType, SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for

from app.domain.access_scope import build_access_scope
from app.domain.calculations import build_consumption_report
from app.domain.clock import FixedClock
from app.domain.common import NotFoundError, RoleCode, ServiceRequestRecord, TaskStatus
from app.main import create_app
from app.schemas.network_map import MapNode
from app.seed.generator import build_seed_snapshot
from app.services.auth import AuthenticatedContext, SlidingWindowRateLimiter
from app.services.benefit import latest_benefit_period
from app.services.network_map import NetworkMapService, consumption_severity
from app.services.recommendations import PeerBaselineResult, compute_peer_baselines
from app.storage.json_uow import JsonUnitOfWork

ROOT = "/api/v1/network-map"
NOW = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.fixture
def map_app(test_settings):
    snapshot, _ = build_seed_snapshot()
    owner = next(u for u in snapshot.users if u.role_code == RoleCode.NETWORK_OWNER)
    employee = next(u for u in snapshot.users if u.role_code == RoleCode.EMPLOYEE)
    branches = [b for b in snapshot.branches if b.network_id == owner.network_id]
    engineer = replace(
        owner, id=uuid4(), role_code=RoleCode.ENGINEER, branch_ids=(branches[0].id, branches[1].id)
    )
    other_network = replace(snapshot.networks[0], id=uuid4(), name="Чужая сеть")
    hidden = replace(branches[-1], network_id=other_network.id, address="СЕКРЕТНЫЙ АДРЕС")
    task = replace(
        snapshot.maintenance_tasks[0],
        branch_id=branches[0].id,
        assigned_user_id=engineer.id,
        status=TaskStatus.IN_PROGRESS,
        archived_at=None,
    )
    snapshot = replace(
        snapshot,
        users=(*snapshot.users, engineer),
        networks=(*snapshot.networks, other_network),
        branches=tuple(hidden if b.id == hidden.id else b for b in snapshot.branches),
        maintenance_tasks=(task, *snapshot.maintenance_tasks[1:]),
    )
    uow = JsonUnitOfWork(test_settings.state_file)
    uow.write_initial_snapshot(snapshot)
    test_settings.data_dir.joinpath("branch-coordinates.json").write_text(
        json.dumps(
            {
                "branches": {
                    str(b.id): {
                        "latitude": 56.85,
                        "longitude": 35.91,
                        "source": "Тест, центр города",
                        "precision": "city_centroid",
                    }
                    for b in branches[:2]
                }
            }
        ),
        encoding="utf-8",
    )
    app = create_app(test_settings)
    app.state.clock = FixedClock(NOW)
    app.state.login_limiter = SlidingWindowRateLimiter(app.state.clock, 1000)
    return app, uow, owner, employee, engineer, branches, hidden


def login(client, user):
    client.headers["Origin"] = "http://127.0.0.1:5173"
    result = login_for(client, str(user.id))
    assert result.status_code == 200, result.text


def data(client, **query):
    response = client.get(ROOT, params={"month": "2025-12", **query})
    assert response.status_code == 200, response.text
    return response.json()


def test_owner_hierarchy_filters_and_no_leak(map_app):
    app, _, owner, _, _, branches, hidden = map_app
    with TestClient(app) as client:
        assert client.get(ROOT, params={"month": "2025-12"}).status_code == 401
        login(client, owner)
        top = client.get(ROOT + "/top", params={"month": "2025-12"})
        assert top.status_code == 200
        assert len(top.json()) <= 5
        assert all(n["kind"] == "branch" and n["id"] != str(hidden.id) for n in top.json())
        country = data(client)
        assert country["branch_count"] == len(branches) - 1
        assert sum(country["counts"].values()) == country["branch_count"]
        region = country["nodes"][0]
        navigation = client.get(
            ROOT + "/branches", params={"month": "2025-12", "region_id": region["id"]}
        )
        assert navigation.status_code == 200
        assert all(
            n["kind"] == "branch" and n["region_id"] == region["id"] and n["id"] != str(hidden.id)
            for n in navigation.json()
        )
        assert [n["name"] for n in navigation.json()] == sorted(
            n["name"] for n in navigation.json()
        )
        assert "50%" in country["status_note"] and "20%" in country["status_note"]
        cities = data(client, region_id=region["id"])
        assert all(n["kind"] == "settlement" for n in cities["nodes"])
        city = cities["nodes"][0]
        local = data(client, region_id=region["id"], settlement_id=city["id"])
        assert all(n["kind"] == "branch" for n in local["nodes"])
        assert sum(n["branch_count"] for n in cities["nodes"]) == cities["branch_count"]
        assert (
            client.get(ROOT, params={"month": "2025-12", "branch_id": str(hidden.id)}).status_code
            == 404
        )
        result = client.get(ROOT + "/search", params={"month": "2025-12", "q": "СЕКРЕТНЫЙ"})
        assert result.json() == []
        assert str(hidden.id) not in str(country)
        assert data(client, status="critical")["counts"]["normal"] == 0
        assert data(client, mode="networks")["nodes"][0]["kind"] == "network"


def test_employee_only_own_branch_and_missing_coordinates(map_app):
    app, _, _, employee, _, branches, _ = map_app
    with TestClient(app) as client:
        login(client, employee)
        view = data(client)
        assert view["branch_count"] == 1
        assert view["nodes"][0]["id"] == str(employee.primary_branch_id)
        assert view["nodes"][0]["rank"] is None
        navigation = client.get(ROOT + "/branches", params={"month": "2025-12"})
        assert [node["id"] for node in navigation.json()] == [str(employee.primary_branch_id)]
        other = next(b for b in branches if b.id != employee.primary_branch_id)
        assert (
            client.get(ROOT, params={"month": "2025-12", "branch_id": str(other.id)}).status_code
            == 404
        )
        search = client.get(ROOT + "/search", params={"month": "2025-12", "q": "ОПС"})
        assert all(n["id"] == str(employee.primary_branch_id) for n in search.json())
        assert client.get(f"/api/v1/branches/{other.id}").status_code == 404
        route = "/api/v1/analytics/consumption"
        assert client.get(
            route, params={"month": "2025-12", "branch_id": str(other.id)}
        ).status_code == 404
        consumption = client.get(route, params={"month": "2025-12"})
        assert consumption.status_code == 200
        rows = consumption.json()["items"]
        assert rows and {row["branch_id"] for row in rows} == {str(employee.primary_branch_id)}
        assert any(row["expected"] is not None and row["deviation_pct"] is not None for row in rows)
        assert all(
            row.keys() <= {
                "branch_id", "resource_id", "month", "quantity", "cost_rub", "intensity_area",
                "intensity_visitors", "expected", "deviation_pct", "quality", "reason",
                "comparison_reason",
            }
            for row in rows
        )


def test_employee_uses_own_network_peers_without_exposing_their_branches(map_app):
    app, _, owner, employee, _, _, hidden = map_app
    with TestClient(app) as owner_client, TestClient(app) as employee_client:
        login(owner_client, owner)
        login(employee_client, employee)
        owner_node = data(owner_client, branch_id=str(employee.primary_branch_id))["selected"]
        employee_view = data(employee_client)
        own_node = employee_view["nodes"][0]
        assert own_node["status"] == owner_node["status"]
        assert own_node["score"] == owner_node["score"]
        assert own_node["assessment_note"] == owner_node["assessment_note"]
        assert own_node["status"] != "unknown"
        assert "Фактические данные:" in own_node["assessment_note"]
        assert employee_view["branch_count"] == 1
        assert str(hidden.id) not in json.dumps(employee_view)
        assert employee_client.get(ROOT + "/top", params={"month": "2025-12"}).status_code == 403


def test_employee_benefit_period_facts_and_comparison_match_owner(map_app):
    app, _, owner, employee, _, branches, _ = map_app
    branch_id = str(employee.primary_branch_id)
    with TestClient(app) as employee_client, TestClient(app) as owner_client:
        login(employee_client, employee)
        login(owner_client, owner)
        period = employee_client.get(
            "/api/v1/analytics/benefit-period", params={"branch_id": branch_id}
        )
        assert period.status_code == 200
        assert period.json() == {"month": "2026-10", "has_actual": True}
        params = {"branch_id": branch_id, "month": "2025-12"}
        own = employee_client.get("/api/v1/analytics/benefit", params=params)
        reference = owner_client.get("/api/v1/analytics/benefit", params=params)
        assert own.status_code == reference.status_code == 200
        own_items = {item["resource"]: item for item in own.json()["items"]}
        reference_items = {item["resource"]: item for item in reference.json()["items"]}
        assert own_items and any(item["expected"] is not None for item in own_items.values())
        for resource, item in own_items.items():
            assert item["quantity"] is not None
            assert item["leader_label"] in (None, item["branch_label"])
            for field in ("quantity", "expected", "excess", "tariff", "amount_rub", "saving_rub"):
                assert item[field] == reference_items[resource][field]
        other = str(
            next(branch.id for branch in branches if branch.id != employee.primary_branch_id)
        )
        for path in ("benefit", "benefit-period"):
            assert (
                employee_client.get(
                    f"/api/v1/analytics/{path}", params={"branch_id": other, "month": "2025-12"}
                ).status_code
                == 404
            )


def test_benefit_period_without_own_facts_does_not_borrow_another_branch(map_app):
    _, uow, _, employee, _, _, _ = map_app
    snapshot = uow.read_snapshot()
    own_meters = {
        meter.id for meter in snapshot.meters if meter.branch_id == employee.primary_branch_id
    }
    snapshot = replace(
        snapshot,
        meter_readings=tuple(
            reading for reading in snapshot.meter_readings if reading.meter_id not in own_meters
        ),
        monthly_receipts=tuple(
            receipt
            for receipt in snapshot.monthly_receipts
            if receipt.branch_id != employee.primary_branch_id
        ),
    )
    auth = AuthenticatedContext(employee, build_access_scope(employee, snapshot), None, snapshot)
    assert latest_benefit_period(auth, employee.primary_branch_id, NOW).model_dump() == {
        "month": "2026-11",
        "has_actual": False,
    }


def test_top_ranks_current_geography_and_never_fills_with_unrated_branches(
    map_app, tmp_path, monkeypatch
):
    _, uow, owner, _, _, _, _ = map_app
    snapshot = uow.read_snapshot()
    auth = AuthenticatedContext(owner, build_access_scope(owner, snapshot), None, snapshot)
    service = NetworkMapService(uow, tmp_path)
    local, elsewhere = uuid4(), uuid4()
    nodes = [
        MapNode(
            id=uuid4(),
            kind="branch",
            name=name,
            region_id=region,
            network_id=owner.network_id,
            branch_count=1,
            status="normal",
            score=score,
            scored_count=int(score is not None),
            ranking_reason="Нет ориентира" if score is None else None,
        )
        for name, region, score in [
            ("100000", elsewhere, "10"),
            ("100001", elsewhere, "20"),
            ("901795", local, "80"),
            ("971431", local, "90"),
            ("901748", local, None),
            ("901749", local, None),
        ]
    ]
    source = [
        (node, Decimal(node.score) if node.score is not None else None, Decimal("100"))
        for node in nodes
    ]
    monkeypatch.setattr(service, "branches", lambda *args: (auth.scope, source))
    best = service.top(auth, "2025-12", NOW, region_id=local)
    assert [(node.name, node.rank, node.score) for node in best] == [
        ("901795", 1, "80"),
        ("971431", 2, "90"),
    ]
    worst = service.top(auth, "2025-12", NOW, region_id=local, direction="attention")
    assert [(node.name, node.rank) for node in worst] == [("971431", 2), ("901795", 1)]
    filtered = service.top(auth, "2025-12", NOW, region_id=elsewhere)
    assert [node.rank for node in filtered] == [1, 2]
    view = service.view(auth, "2025-12", NOW, region_id=local, force_branches=True)
    assert len(view.nodes) == 4
    assert sum(node.rank is None for node in view.nodes) == 2


def test_engineer_work_only_and_assignment_change(map_app):
    app, uow, _, _, engineer, branches, _ = map_app
    with TestClient(app) as client:
        login(client, engineer)
        result = data(client)
        assert result["branch_count"] == 1
        assert result["nodes"][0]["id"] == str(branches[0].id)
        assert result["nodes"][0]["status"] == "critical"
        app.state.clock = FixedClock(NOW + timedelta(seconds=31))
        assert data(client)["nodes"] == result["nodes"]
        assert len(client.get(ROOT + "/branches", params={"month": "2025-12"}).json()) == 1
        assert (
            client.get(
                ROOT, params={"month": "2025-12", "branch_id": str(branches[1].id)}
            ).status_code
            == 404
        )
        snapshot = uow.read_snapshot()
        completed = replace(snapshot.maintenance_tasks[0], status=TaskStatus.COMPLETED)
        with uow.transaction() as tx:
            tx.maintenance_tasks.update(
                completed,
                build_access_scope(engineer, snapshot),
                expected_version=completed.version,
            )
            tx.commit()
        assert data(client)["branch_count"] == 0
        assert client.get(ROOT + "/branches", params={"month": "2025-12"}).json() == []


def test_map_validation_and_same_coordinates(map_app):
    app, _, owner, _, _, branches, _ = map_app
    with TestClient(app) as client:
        login(client, owner)
        automatic = client.get(ROOT)
        assert automatic.status_code == 200
        assert automatic.json()["month"] == "2026-10"
        for query in (
            {"month": "2025-99"},
            {"month": "2099-01"},
            {"month": "2025-12", "status": "bad"},
        ):
            assert client.get(ROOT, params=query).status_code == 422
        for branch in branches[:2]:
            result = data(client, branch_id=str(branch.id))
            assert result["selected"]["coordinate"]["precision"] == "city_centroid"
            assert result["selected"]["coordinate"]["latitude"] == 56.85


def test_branch_without_coordinates_remains_searchable(map_app, tmp_path):
    _, uow, owner, _, _, branches, _ = map_app
    snapshot = uow.read_snapshot()
    original = next(s for s in snapshot.settlements if s.id == branches[0].settlement_id)
    settlement = replace(original, id=uuid4(), code="unmapped", name="Новый населённый пункт")
    branch = replace(
        branches[0],
        id=uuid4(),
        settlement_id=settlement.id,
        postal_code="999999",
        dataset_code=None,
    )
    snapshot = replace(
        snapshot,
        branches=(*snapshot.branches, branch),
        settlements=(*snapshot.settlements, settlement),
    )
    auth = AuthenticatedContext(owner, build_access_scope(owner, snapshot), None, snapshot)
    service = NetworkMapService(uow, tmp_path)
    view = service.view(auth, "2025-12", NOW, branch_id=branch.id)
    assert view.selected.coordinate is None
    assert view.selected.status == "unknown"
    found = service.search(auth, "2025-12", NOW, "999999")
    assert [n.id for n in found] == [branch.id]


@pytest.mark.parametrize(
    "deviation,expected",
    [
        ("20", "normal"),
        ("20.01", "warning"),
        ("49.99", "warning"),
        ("50", "critical"),
        ("150", "critical"),
    ],
)
def test_consumption_status_thresholds(deviation, expected):
    row = SimpleNamespace(quantity=Decimal("150"), is_estimated=False)
    baseline = PeerBaselineResult(Decimal("100"), Decimal(deviation), True, 5, None)
    assert consumption_severity(row, baseline) == expected


@pytest.mark.parametrize("change", ["estimated", "missing", "peers", "expected", "wider", "reason"])
def test_unreliable_consumption_cannot_become_red(change):
    row = SimpleNamespace(
        quantity=None if change == "missing" else Decimal("200"), is_estimated=change == "estimated"
    )
    baseline = PeerBaselineResult(
        None if change == "expected" else Decimal("100"),
        Decimal("100"),
        True,
        4 if change == "peers" else 5,
        "insufficient_peers" if change == "reason" else None,
        wider_area_band=change == "wider",
    )
    assert consumption_severity(row, baseline) == "unknown"


def test_critical_consumption_reaches_branch_and_aggregates(map_app, tmp_path, monkeypatch):
    _, uow, owner, _, _, branches, hidden = map_app
    snapshot = replace(uow.read_snapshot(), maintenance_tasks=(), service_requests=())
    target = next(branch for branch in branches if branch.id != hidden.id)

    def severe_baselines(rows, state):
        result = compute_peer_baselines(rows, state)
        for row in rows:
            if (
                row.branch_id == target.id
                and row.quantity is not None
                and row.quantity > 0
                and not row.is_estimated
            ):
                result[(row.branch_id, row.resource_type_id)] = PeerBaselineResult(
                    row.quantity / 2, Decimal("100"), True, 5, None
                )
        return result

    monkeypatch.setattr("app.services.network_map.compute_peer_baselines", severe_baselines)
    auth = AuthenticatedContext(owner, build_access_scope(owner, snapshot), None, snapshot)
    service = NetworkMapService(uow, tmp_path)
    view = service.view(auth, "2025-12", NOW, branch_id=target.id)
    assert view.selected.status == "critical"
    assert any(
        "Критический перерасход" in problem and "+100.0%" in problem
        for problem in view.selected.problems
    )
    assert view.counts["critical"] > 0
    assert any(node.counts["critical"] > 0 for node in view.nodes)


def test_work_problems_are_critical_without_meter_readings(map_app, tmp_path):
    _, uow, owner, _, _, branches, _ = map_app
    snapshot = uow.read_snapshot()
    overdue_branch, emergency_branch, other_branch = branches[:3]
    overdue = replace(
        snapshot.maintenance_tasks[0],
        branch_id=overdue_branch.id,
        due_at=NOW - timedelta(days=1),
        status=TaskStatus.PLANNED,
    )
    emergency = ServiceRequestRecord(
        id=uuid4(), version=1, created_at=NOW, updated_at=NOW, archived_at=None,
        branch_id=emergency_branch.id, author_id=owner.id, title="Проверка аварийного статуса",
        equipment_id=None, data=MappingProxyType({"priority": "emergency", "status": "new"}),
    )
    snapshot = replace(
        snapshot, meter_readings=(), maintenance_tasks=(overdue,), service_requests=(emergency,),
    )
    scope = build_access_scope(owner, snapshot)
    auth = AuthenticatedContext(owner, scope, None, snapshot)
    service = NetworkMapService(uow, tmp_path)
    nodes = {
        node.id: node
        for node, _, _ in service.build_branches(auth, scope, "2025-12", NOW)
    }

    assert nodes[overdue_branch.id].status == "critical"
    assert nodes[overdue_branch.id].problems == ["Просрочена назначенная работа"]
    assert nodes[emergency_branch.id].status == "critical"
    assert nodes[emergency_branch.id].problems == ["Активная аварийная заявка"]
    assert nodes[other_branch.id].status == "unknown"
    assert "нет фактических показаний" in nodes[other_branch.id].assessment_note


def test_monthly_results_reused_across_concurrent_requests_and_status_refresh(
    map_app, tmp_path, monkeypatch
):
    _, uow, owner, _, _, branches, _ = map_app
    target = branches[0]
    snapshot = replace(uow.read_snapshot(), maintenance_tasks=(), service_requests=())
    auth = AuthenticatedContext(owner, build_access_scope(owner, snapshot), None, snapshot)
    calls = []

    def measured_report(*args, **kwargs):
        calls.append(kwargs["month"])
        return build_consumption_report(*args, **kwargs)

    incident = {
        "branch_id": str(target.id), "simulated": False, "rule": "boiler:lockout",
        "severity": "critical", "title": "Проверка обновления инцидента",
    }
    active_incidents = []
    telemetry = SimpleNamespace(
        connection=lambda: nullcontext(object()),
        incident_rows=lambda *_args: active_incidents,
    )
    monkeypatch.setattr("app.services.network_map.build_consumption_report", measured_report)
    service = NetworkMapService(uow, tmp_path, telemetry_store=telemetry)
    barrier = Barrier(4)

    def request():
        barrier.wait(timeout=10)
        return service.view(auth, "2025-12", NOW, branch_id=target.id)

    with ThreadPoolExecutor(max_workers=4) as pool:
        first = [pool.submit(request) for _ in range(4)]
        results = [request.result(timeout=15) for request in first]
    assert all(result == results[0] for result in results)
    assert calls == ["2025-12"]

    active_incidents.append(incident)
    poll = service.view(auth, "2025-12", NOW + timedelta(seconds=31), branch_id=target.id)
    assert "Оборудование: Проверка обновления инцидента" in poll.selected.problems
    assert poll.selected.status == "critical"
    assert calls == ["2025-12"]
    assert service.view(auth, "2025-11", NOW, branch_id=target.id).month == "2025-11"
    assert calls == ["2025-12", "2025-11"]


@pytest.mark.parametrize(
    ("field", "value_field"),
    [("meter_readings", "value"), ("tariffs", "price_per_unit")],
)
def test_monthly_cache_recalculates_changed_inputs(
    map_app, tmp_path, monkeypatch, field, value_field
):
    _, uow, owner, _, _, _, _ = map_app
    snapshot = uow.read_snapshot()
    calls = []

    def measured_report(state, scope, **kwargs):
        calls.append(getattr(state, field))
        return build_consumption_report(state, scope, **kwargs)

    monkeypatch.setattr("app.services.network_map.build_consumption_report", measured_report)
    service = NetworkMapService(uow, tmp_path)
    auth = AuthenticatedContext(owner, build_access_scope(owner, snapshot), None, snapshot)
    service.view(auth, "2025-12", NOW)
    records = getattr(snapshot, field)
    changed = replace(records[0], **{value_field: getattr(records[0], value_field) + 1})
    updated = replace(snapshot, revision=snapshot.revision + 1, **{field: (changed, *records[1:])})
    service.view(replace(auth, snapshot=updated), "2025-12", NOW)
    assert len(calls) == 2
    assert calls[0][0] == records[0]
    assert calls[1][0] == changed


def test_warm_map_respects_revoked_assignment(map_app, tmp_path):
    _, uow, _, _, engineer, branches, _ = map_app
    snapshot = uow.read_snapshot()
    target = branches[0]
    auth = AuthenticatedContext(engineer, build_access_scope(engineer, snapshot), None, snapshot)
    service = NetworkMapService(uow, tmp_path)
    assert service.view(auth, "2025-12", NOW, branch_id=target.id).selected.id == target.id
    revoked = replace(engineer, version=engineer.version + 1, branch_ids=(branches[1].id,))
    updated = replace(snapshot, users=tuple(
        revoked if user.id == revoked.id else user for user in snapshot.users
    ))
    with pytest.raises(NotFoundError):
        service.view(replace(auth, snapshot=updated), "2025-12", NOW, branch_id=target.id)
    assert not service.view(replace(auth, snapshot=updated), "2025-12", NOW).nodes
