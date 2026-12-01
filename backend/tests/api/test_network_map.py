import json
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.domain.access_scope import build_access_scope
from app.domain.clock import FixedClock
from app.domain.common import RoleCode, TaskStatus
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.services.auth import AuthenticatedContext, SlidingWindowRateLimiter
from app.services.network_map import NetworkMapService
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
    result = client.post("/api/v1/auth/demo-session", json={"user_id": str(user.id)})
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
        country = data(client)
        assert country["branch_count"] == len(branches) - 1
        assert sum(country["counts"].values()) == country["branch_count"]
        region = country["nodes"][0]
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
        other = next(b for b in branches if b.id != employee.primary_branch_id)
        assert (
            client.get(ROOT, params={"month": "2025-12", "branch_id": str(other.id)}).status_code
            == 404
        )
        search = client.get(ROOT + "/search", params={"month": "2025-12", "q": "ОПС"})
        assert all(n["id"] == str(employee.primary_branch_id) for n in search.json())


def test_engineer_work_only_and_assignment_change(map_app):
    app, uow, _, _, engineer, branches, _ = map_app
    with TestClient(app) as client:
        login(client, engineer)
        result = data(client)
        assert result["branch_count"] == 1
        assert result["nodes"][0]["id"] == str(branches[0].id)
        assert result["nodes"][0]["status"] == "critical"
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
