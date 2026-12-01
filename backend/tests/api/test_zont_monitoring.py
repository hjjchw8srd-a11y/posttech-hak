from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for

from app.domain.clock import FixedClock
from app.domain.common import RoleCode
from app.main import create_app
from app.seed.generator import build_seed_snapshot
from app.services.auth import SlidingWindowRateLimiter
from app.storage.json_uow import JsonUnitOfWork

ROOT = "/api/v1/monitoring"
ORIGIN = "http://127.0.0.1:5173"
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


@pytest.fixture
def monitor_app(test_settings):
    test_settings.zont_scheduler_enabled = False
    snapshot, _ = build_seed_snapshot()
    owner = next(u for u in snapshot.users if u.role_code == RoleCode.NETWORK_OWNER)
    branches = [
        b for b in snapshot.branches if b.network_id == owner.network_id and b.archived_at is None
    ]
    engineer = replace(
        owner,
        id=uuid4(),
        role_code=RoleCode.ENGINEER,
        display_name="Инженер мониторинга",
        branch_ids=(branches[0].id,),
        region_ids=(),
    )
    outsider = replace(engineer, id=uuid4(), branch_ids=(branches[1].id,))
    uow = JsonUnitOfWork(test_settings.state_file)
    uow.write_initial_snapshot(replace(snapshot, users=(*snapshot.users, engineer, outsider)))
    app = create_app(test_settings)
    app.state.clock = FixedClock(NOW)
    app.state.login_limiter = SlidingWindowRateLimiter(app.state.clock, 1000)
    return app, uow, owner, engineer, outsider, branches[0]


def login(client, user):
    client.headers["Origin"] = ORIGIN
    response = login_for(client, user.id)
    assert response.status_code == 200, response.text


def body(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_demo_flow_dedup_permissions_and_restoration(monitor_app):
    app, uow, owner, engineer, outsider, branch = monitor_app
    with TestClient(app) as client:
        assert client.get(ROOT).status_code == 401
        login(client, engineer)
        normal = body(client.post(f"{ROOT}/demo", json={"scenario": "normal"}))
        assert normal["statistics"]["devices"] == 2
        assert normal["statistics"]["anomalies"] == 0
        initial_requests = len(uow.read_snapshot().service_requests)
        gas = body(client.post(f"{ROOT}/demo", json={"scenario": "gas"}))
        assert gas["statistics"]["critical"] > 0
        notices = body(client.get("/api/v1/telemetry/notifications"))
        gas_notice = next(
            n
            for n in notices["items"]
            if n["detail"] and n["title"] == "Повышенный суточный расход газа"
        )
        assert gas_notice["detail"]["actual"] == 48
        assert gas_notice["detail"]["expected"] == 24
        assert gas_notice["detail"]["deviation_pct"] == 100
        assert gas_notice["request_id"]
        request_id = gas_notice["request_id"]
        request = body(client.get(f"/api/v1/service-requests/{request_id}"))
        assert request["data"]["monitoring_simulated"]
        assert request["data"]["assigned_user_id"] == str(engineer.id)
        assert request["data"]["work_status"] == "assigned"
        for action in ["start", "submit"]:
            request = body(
                client.post(
                    f"/api/v1/service-requests/{request_id}/actions",
                    headers={
                        "If-Match": f'"{request["version"]}"',
                        "Idempotency-Key": str(uuid4()),
                    },
                    json={"action": action, "result": "Проверены датчик и режим отопления"},
                )
            )
        login(client, owner)
        request = body(
            client.post(
                f"/api/v1/service-requests/{request_id}/actions",
                headers={"If-Match": f'"{request["version"]}"', "Idempotency-Key": str(uuid4())},
                json={"action": "finish"},
            )
        )
        assert request["data"]["work_status"] == "completed"
        assert body(client.get(ROOT))["statistics"]["anomalies"] > 0
        login(client, engineer)
        history = body(client.get(f"{ROOT}/devices/{gas['devices'][0]['id']}?days=7"))
        assert history["readings"] and history["analysis"]
        before = len(uow.read_snapshot().service_requests)
        for _ in range(2):
            body(client.post(f"{ROOT}/sync"))
            body(client.post(f"{ROOT}/analyze"))
        assert len(uow.read_snapshot().service_requests) == before > initial_requests
        maps = body(client.get(f"/api/v1/network-map?branch_id={branch.id}&force_branches=true"))
        assert "critical" in str(maps)
        body(client.post(f"/api/v1/telemetry/incidents/{gas_notice['id']}/read"))
        assert gas_notice["id"] not in {
            n["id"] for n in body(client.get("/api/v1/telemetry/notifications"))["items"]
        }
        login(client, outsider)
        assert not body(client.get(ROOT))["devices"]
        assert client.get(f"{ROOT}/devices/{gas['devices'][0]['id']}").status_code == 404
        assert (
            client.post(f"/api/v1/telemetry/incidents/{gas_notice['id']}/read").status_code == 404
        )
        assert (
            client.post(
                f"{ROOT}/demo", json={"scenario": "cold", "branch_id": str(branch.id)}
            ).status_code
            == 404
        )
        login(client, engineer)
        cold = body(client.post(f"{ROOT}/demo", json={"scenario": "cold"}))
        assert cold["statistics"]["anomalies"] > 0
        offline = body(client.post(f"{ROOT}/demo", json={"scenario": "offline"}))
        assert offline["statistics"]["offline"] == 2
        restored = body(client.post(f"{ROOT}/demo", json={"scenario": "restore"}))
        assert restored["statistics"]["anomalies"] == 0
        assert restored["statistics"]["offline"] == 0
        request = body(client.get(f"/api/v1/service-requests/{request_id}"))
        assert request["data"]["work_status"] == "completed"
        login(client, owner)
        assert body(client.get(ROOT))["statistics"]["devices"] == 2
        app.state.settings.zont_mode = "real"
        assert client.post(f"{ROOT}/demo", json={"scenario": "gas"}).status_code == 403
        assert not body(client.get(ROOT))["devices"]
        assert not body(client.get("/api/v1/telemetry/notifications"))["items"]


def test_missing_token_and_scheduler_lock(monitor_app):
    app, _, owner, engineer, _, _ = monitor_app
    with TestClient(app) as client:
        login(client, engineer)
        body(client.post(f"{ROOT}/demo", json={"scenario": "normal"}))
        service = app.state.zont_monitoring
        run = service.store.claim("sync", [], NOW)
        assert client.post(f"{ROOT}/sync").status_code == 409
        service.store.finish(run, NOW, "success")
        assert client.post(f"{ROOT}/connection").status_code == 403
        login(client, owner)
        app.state.settings.zont_network_id = str(owner.network_id)
        result = body(client.post(f"{ROOT}/connection"))
        assert not result["connected"] and result["message"] == "ZONT_NOT_CONFIGURED"


def test_real_adapter_failure_preserves_history_and_demo_isolation(monitor_app):
    import httpx
    from pydantic import SecretStr

    from app.services.zont_provider import ZontProvider

    app, uow, owner, engineer, outsider, branch = monitor_app
    app.state.settings.zont_mode = "real"
    app.state.settings.zont_network_id = str(owner.network_id)
    app.state.settings.zont_token = SecretStr("test-token-never-exposed")
    app.state.settings.zont_client = "test@example.org"
    failed = False
    stamp = int(NOW.timestamp())

    def handler(request):
        if failed:
            return httpx.Response(503, text="test-token-never-exposed")
        if request.url.path.endswith("devices"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "devices": [
                        {
                            "id": 17,
                            "name": "Котёл ZONT",
                            "thermometers": [
                                {
                                    "uuid": "room",
                                    "is_assigned_to_slot": True,
                                    "functions": [{"f": "control"}],
                                    "last_value_time": stamp,
                                    "last_state": "ok",
                                    "last_value": 22,
                                }
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "responses": [
                    {
                        "ok": True,
                        "device_id": 17,
                        "temperature": {"room": {"temperature": [[stamp - 60, 22], [-60, 22]]}},
                    }
                ]
            },
        )

    with TestClient(app) as client:
        login(client, owner)
        body(client.get(ROOT))
        service = app.state.zont_monitoring
        service.real = ZontProvider(
            app.state.settings, transport=httpx.MockTransport(handler), sleeper=lambda _: None
        )
        equipment = next(
            e
            for e in uow.read_snapshot().equipment
            if e.branch_id == branch.id and e.archived_at is None
        )
        binding = body(
            client.post(
                f"{ROOT}/devices",
                json={
                    "branch_id": str(branch.id),
                    "equipment_id": str(equipment.id),
                    "remote_id": 17,
                },
            ),
            201,
        )
        result = body(client.post(f"{ROOT}/sync"))
        assert result["devices"][0]["connection"] == "connected"
        assert result["devices"][0]["source"] == "zont"
        history = body(client.get(f"{ROOT}/devices/{binding['id']}"))
        assert history["readings"] and history["chart"]
        assert not history["device"]["simulated"]
        failed = True
        broken = body(client.post(f"{ROOT}/sync"))
        assert broken["devices"][0]["connection"] == "api_error"
        assert broken["runs"][0]["status"] == "error"
        assert "test-token" not in str(broken)
        assert len(body(client.get(f"{ROOT}/devices/{binding['id']}"))["readings"]) == len(
            history["readings"]
        )
        assert client.post(f"{ROOT}/demo", json={"scenario": "reset"}).status_code == 403
        login(client, outsider)
        assert not body(client.get(ROOT))["devices"]
        assert client.get(f"{ROOT}/devices/{binding['id']}").status_code == 404
        assert client.post(f"{ROOT}/connection").status_code == 403
        login(client, engineer)
        assert body(client.get(ROOT))["statistics"]["devices"] == 1
        app.state.settings.zont_mode = "demo"
        assert not body(client.get(ROOT))["devices"]
        body(client.post(f"{ROOT}/demo", json={"scenario": "gas"}))
        body(client.post(f"{ROOT}/demo", json={"scenario": "reset"}))
        app.state.settings.zont_mode = "real"
        current = body(client.get(f"{ROOT}/devices/{binding['id']}"))
        assert current["readings"] == history["readings"]
        assert all(
            not r.data.get("monitoring_simulated") or r.archived_at
            for r in uow.read_snapshot().service_requests
            if r.equipment_id != equipment.id
        )
