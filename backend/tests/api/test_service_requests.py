import csv
from dataclasses import replace
from io import BytesIO, StringIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from tests.credential_helpers import login_for

from app.domain.clock import FixedClock, parse_utc_datetime
from app.domain.common import RoleCode
from app.main import create_app
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
from app.services.auth import SlidingWindowRateLimiter
from app.storage.json_uow import JsonUnitOfWork


@pytest.fixture
def workflow_app(test_settings):
    clock = FixedClock(parse_utc_datetime(DEFAULT_AS_OF_ISO))
    snapshot, _ = build_seed_snapshot(as_of=clock.now())
    owner = next(u for u in snapshot.users if u.role_code == RoleCode.NETWORK_OWNER)
    assigned = tuple(
        b.id
        for b in snapshot.branches
        if b.network_id == owner.network_id and b.archived_at is None
    )[:2]
    engineer = replace(
        owner,
        id=uuid4(),
        role_code=RoleCode.ENGINEER,
        display_name="Инженер двух ОПС",
        branch_ids=assigned,
        region_ids=(),
    )
    snapshot = replace(snapshot, users=(*snapshot.users, engineer))
    uow = JsonUnitOfWork(test_settings.state_file, clock=clock)
    uow.write_initial_snapshot(snapshot)
    app = create_app(test_settings)
    app.state.clock = clock
    app.state.login_limiter = SlidingWindowRateLimiter(clock=clock, limit=1000)
    snapshot = uow.read_snapshot()
    owner = next(u for u in snapshot.users if u.role_code == RoleCode.NETWORK_OWNER)
    engineer = next(u for u in snapshot.users if u.display_name == "Инженер двух ОПС")
    return app, uow, owner, engineer


def login(client, user):
    client.headers["Origin"] = "http://127.0.0.1:5173"
    response = login_for(client, str(user.id))
    assert response.status_code == 200, response.text


def command(client, item, action, **fields):
    return client.post(
        f"/api/v1/service-requests/{item['id']}/actions",
        headers={"If-Match": f'"{item["version"]}"', "Idempotency-Key": str(uuid4())},
        json={"action": action, **fields},
    )


def create_request(client, branch_id, **fields):
    key = str(uuid4())
    body = {
        "branch_id": str(branch_id),
        "title": "Ремонт завесы",
        "description": "Завеса не включается",
        **fields,
    }
    response = client.post("/api/v1/service-requests", headers={"Idempotency-Key": key}, json=body)
    assert response.status_code == 201, response.text
    replay = client.post("/api/v1/service-requests", headers={"Idempotency-Key": key}, json=body)
    assert replay.status_code == 201 and replay.json()["id"] == response.json()["id"]
    return response.json()


def test_request_to_review_and_completion(workflow_app):
    app, uow, owner, engineer = workflow_app
    with TestClient(app) as client:
        login(client, engineer)
        item = create_request(client, engineer.branch_ids[0])
        assert command(client, item, "accept").status_code == 403
        login(client, owner)
        response = command(client, item, "clarify", note="Уточните симптомы")
        assert response.status_code == 200, response.text
        item = response.json()
        login(client, engineer)
        item = command(client, item, "resubmit", description="Не запускается вентилятор").json()
        login(client, owner)
        maintenance = next(t for t in uow.read_snapshot().maintenance_types if t.active)
        key = str(uuid4())
        headers = {"If-Match": f'"{item["version"]}"', "Idempotency-Key": key}
        body = {
            "action": "accept",
            "assigned_user_id": str(engineer.id),
            "maintenance_type_id": str(maintenance.id),
            "due_at": "2026-12-10T12:00:00Z",
        }
        url = f"/api/v1/service-requests/{item['id']}/actions"
        accepted = client.post(url, headers=headers, json=body)
        assert accepted.status_code == 200, accepted.text
        assert client.post(url, headers=headers, json=body).json() == accepted.json()
        stale = command(client, item, "reject", note="Ошибка")
        assert stale.status_code == 412
        item = accepted.json()
        task_id = item["data"]["task_id"]
        assert (
            len(
                [
                    r
                    for r in uow.read_snapshot().service_requests
                    if r.data.get("task_id") == task_id
                ]
            )
            == 1
        )
        login(client, engineer)
        assert command(client, item, "finish").status_code == 403
        item = command(client, item, "start").json()
        assert command(client, item, "submit").status_code == 422
        item = succeed(
            client, item, "wait", note="Нужны контакты", resume_at="2026-12-01T12:00:00Z"
        )
        assert item["data"]["work_status"] == "waiting"
        item = command(client, item, "resume").json()
        item = command(
            client,
            item,
            "submit",
            result="Заменены контакты",
            materials="Контакты — 1 комплект",
            minutes_spent=45,
        ).json()
        assert item["data"]["work_status"] == "review"
        login(client, owner)
        item = command(client, item, "return", note="Добавьте результат проверки").json()
        login(client, engineer)
        item = command(client, item, "submit", result="Контакты заменены, запуск проверен").json()
        login(client, owner)
        response = command(client, item, "finish")
        assert response.status_code == 200, response.text
        item = response.json()
        assert item["data"]["work_status"] == "completed"
        assert (
            client.get("/api/v1/service-requests", params={"view": "accepted"}).json()["total"] == 0
        )
        assert (
            client.get("/api/v1/service-requests", params={"view": "closed"}).json()["total"] == 1
        )
        snapshot = uow.read_snapshot()
        assert (
            next(t for t in snapshot.maintenance_tasks if str(t.id) == task_id).status.value
            == "completed"
        )
        assert any(
            str(log.task_id) == task_id and log.note == "Контакты заменены, запуск проверен"
            for log in snapshot.maintenance_logs
        )
        assert command(client, item, "start").status_code in (403, 409)
        login(client, engineer)
        assert any(str(engineer.id) in event["recipients"] for event in item["data"]["events"])
        read = command(client, item, "read")
        assert read.status_code == 200


def test_request_scope_legacy_storage_and_photos(workflow_app, test_settings):
    app, uow, owner, engineer = workflow_app
    with TestClient(app) as client:
        login(client, engineer)
        item = create_request(client, engineer.branch_ids[0])
        foreign = next(
            b
            for b in uow.read_snapshot().branches
            if b.id not in engineer.branch_ids and b.archived_at is None
        )
        denied = client.post(
            "/api/v1/service-requests",
            headers={"Idempotency-Key": str(uuid4())},
            json={"branch_id": str(foreign.id), "title": "Чужое ОПС", "description": "Проверка"},
        )
        assert denied.status_code == 404
        login(client, owner)
        other = create_request(client, foreign.id)
        login(client, engineer)
        assert client.get("/api/v1/service-requests/" + other["id"]).status_code == 404
        assert all(
            row["id"] != other["id"]
            for row in client.get("/api/v1/service-requests").json()["items"]
        )
        output = BytesIO()
        Image.new("RGB", (16, 16), "white").save(output, "PNG")
        url = "/api/v1/service-requests/" + item["id"] + "/photos"
        response = client.post(
            url,
            files={"file": ("before.png", output.getvalue(), "image/png")},
            headers={"If-Match": f'"{item["version"]}"', "Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 200, response.text
        photo = response.json()["data"]["photos"][0]
        assert client.get(url + "/" + photo["id"]).status_code == 200
        reloaded = JsonUnitOfWork(test_settings.state_file).read_snapshot()
        assert next(r for r in reloaded.service_requests if str(r.id) == item["id"]).data["photos"]
        employee = next(u for u in reloaded.users if u.role_code == RoleCode.EMPLOYEE)
        login(client, employee)
        assert client.get("/api/v1/service-requests").status_code == 403
        assert client.get(url + "/" + photo["id"]).status_code == 403


def test_assignment_and_filters_for_multiple_branches(workflow_app):
    app, uow, owner, engineer = workflow_app
    with TestClient(app) as client:
        login(client, engineer)
        first = create_request(client, engineer.branch_ids[0])
        second = create_request(client, engineer.branch_ids[1], title="Ремонт насоса")
        own = client.get(
            "/api/v1/service-requests", params={"branch_id": str(engineer.branch_ids[1])}
        ).json()
        assert [item["id"] for item in own["items"]] == [second["id"]]
        page = client.get("/api/v1/service-requests", params={"limit": 1, "offset": 1}).json()
        assert page["total"] == 2 and len(page["items"]) == 1
        login(client, owner)
        other_engineer = next(
            u
            for u in uow.read_snapshot().users
            if u.role_code == RoleCode.ENGINEER and u.id != engineer.id
        )
        maintenance = next(t for t in uow.read_snapshot().maintenance_types if t.active)
        accepted = command(
            client,
            first,
            "accept",
            assigned_user_id=str(other_engineer.id),
            maintenance_type_id=str(maintenance.id),
            due_at="2026-12-10T12:00:00Z",
        )
        assert accepted.status_code == 200, accepted.text
        first = accepted.json()
        task = next(
            t
            for t in uow.read_snapshot().maintenance_tasks
            if str(t.id) == first["data"]["task_id"]
        )
        legacy_complete = client.post(
            f"/api/v1/tasks/{task.id}/complete",
            headers={"If-Match": f'"{task.version}"', "Idempotency-Key": str(uuid4())},
            json={"performed_at": "2026-11-30T10:00:00Z", "note": "Обход", "outcome": "Готово"},
        )
        assert legacy_complete.status_code == 409
        login(client, engineer)
        assert command(client, first, "start").status_code == 403
        assert (
            client.get("/api/v1/service-requests", params={"work_only": True}).json()["items"] == []
        )
        assert (
            client.get("/api/v1/service-requests", params={"view": "accepted"}).json()["total"] == 1
        )
        login(client, other_engineer)
        assert command(client, first, "start").status_code == 200
        assert (
            client.get("/api/v1/service-requests", params={"unread_only": True}).json()["total"]
            >= 1
        )


def test_engineer_meter_read_is_scoped_and_does_not_grant_writes(workflow_app):
    app, uow, _owner, engineer = workflow_app
    with TestClient(app) as client:
        login(client, engineer)
        own = client.get("/api/v1/meters", params={"branch_id": str(engineer.branch_ids[0])})
        assert own.status_code == 200
        assert all(row["branch_id"] == str(engineer.branch_ids[0]) for row in own.json()["items"])
        foreign = next(
            b
            for b in uow.read_snapshot().branches
            if b.id not in engineer.branch_ids and b.archived_at is None
        )
        assert (
            client.get("/api/v1/meters", params={"branch_id": str(foreign.id)}).status_code == 404
        )
        resource = next(r for r in uow.read_snapshot().resource_types if r.active)
        denied = client.post(
            "/api/v1/meters",
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "branch_id": str(engineer.branch_ids[0]),
                "resource_type_id": str(resource.id),
                "serial_number": "DENIED-WRITE",
                "multiplier": "1",
                "installed_at": "2026-11-30T10:00:00Z",
                "retired_at": None,
                "initial_value": "0",
                "replacement_of_id": None,
                "equipment_id": None,
            },
        )
        assert denied.status_code == 403
        assert client.get("/api/v1/analytics/dashboard?month=2026-10").status_code == 403


def direct_work(client, uow, engineer, **overrides):
    maintenance = next(t for t in uow.read_snapshot().maintenance_types if t.active)
    body = {
        "branch_id": str(engineer.branch_ids[0]),
        "maintenance_type_id": str(maintenance.id),
        "title": "Плановый ремонт",
        "assigned_user_id": str(engineer.id),
        "contractor_id": None,
        "due_at": "2026-12-10T12:00:00Z",
        "status": "planned",
        "recurrence_days": None,
        "custom_values": [],
        **overrides,
    }
    key = str(uuid4())
    response = client.post("/api/v1/tasks", headers={"Idempotency-Key": key}, json=body)
    assert response.status_code == 201, response.text
    assert (
        client.post("/api/v1/tasks", headers={"Idempotency-Key": key}, json=body).json()
        == response.json()
    )
    task = response.json()
    assert task["workflow_request_id"]
    assert (
        client.get("/api/v1/tasks/" + task["id"]).json()["workflow_request_id"]
        == task["workflow_request_id"]
    )
    return client.get("/api/v1/service-requests/" + task["workflow_request_id"]).json()


def succeed(client, item, action, **fields):
    response = command(client, item, action, **fields)
    assert response.status_code == 200, response.text
    return response.json()


def test_direct_assignment_cost_approval_receipt_and_analytics(workflow_app, test_settings):
    from decimal import Decimal

    from app.domain.service_costs import WORK_SERVICES_ID

    app, uow, owner, engineer = workflow_app
    with TestClient(app) as client:
        login(client, owner)
        item = direct_work(client, uow, engineer)
        assert client.get("/api/v1/service-requests").json()["total"] == 0
        assert (
            client.get("/api/v1/service-requests", params={"work_only": True}).json()["total"] == 1
        )
        params = {"month": "2026-10", "branch_id": item["branch_id"]}
        before = client.get("/api/v1/analytics/dashboard", params=params).json()
        assert command(client, item, "propose_cost", amount_rub="1500").status_code == 403
        login(client, engineer)
        item = succeed(client, item, "propose_cost", amount_rub="1800", note="Работа и материалы")
        assert command(client, item, "approve_cost").status_code == 403
        assert command(client, item, "propose_cost", amount_rub="-1").status_code == 422
        assert command(client, item, "propose_cost", amount_rub="1.999").status_code == 422
        login(client, owner)
        assert command(client, item, "reject_cost").status_code == 422
        item = succeed(client, item, "reject_cost", note="Слишком дорого")
        assert item["data"]["quote_status"] == "rejected"
        assert (
            command(
                client, item, "record_payment", document_number="R-1", paid_on="2026-10-15"
            ).status_code
            == 409
        )
        login(client, engineer)
        item = succeed(client, item, "propose_cost", amount_rub="1500.50")
        login(client, owner)
        item = succeed(client, item, "approve_cost")
        assert (
            command(
                client, item, "record_payment", document_number="R-1", paid_on="2026-10-15"
            ).status_code
            == 409
        )
        unbilled = client.get("/api/v1/analytics/dashboard", params=params).json()
        assert unbilled["known_total_rub"] == before["known_total_rub"]
        login(client, engineer)
        summary = client.get("/api/v1/service-requests/summary").json()
        assert summary["branch_count"] == 2 and summary["active_works"] == 1
        item = succeed(client, item, "start")
        item = succeed(client, item, "submit", result="Ремонт выполнен")
        login(client, owner)
        item = succeed(client, item, "finish")
        assert (
            command(
                client, item, "record_payment", document_number="R-1", paid_on="2099-01-01"
            ).status_code
            == 422
        )
        login(client, engineer)
        assert (
            command(
                client, item, "record_payment", document_number="R-1", paid_on="2026-10-15"
            ).status_code
            == 403
        )
        login(client, owner)
        url = f"/api/v1/service-requests/{item['id']}/actions"
        headers = {"If-Match": f'"{item["version"]}"', "Idempotency-Key": str(uuid4())}
        payload = {
            "action": "record_payment",
            "document_number": "R-1",
            "paid_on": "2026-10-15",
            "amount_rub": "1",
        }
        paid = client.post(url, headers=headers, json=payload)
        assert paid.status_code == 200, paid.text
        assert client.post(url, headers=headers, json=payload).json() == paid.json()
        item = paid.json()
        assert item["data"]["expense"]["amount_rub"] == "1500.50"
        assert (
            command(
                client, item, "record_payment", document_number="R-2", paid_on="2026-10-15"
            ).status_code
            == 409
        )
        assert command(client, item, "propose_cost", amount_rub="100").status_code == 409
        after = client.get("/api/v1/analytics/dashboard", params=params)
        assert after.status_code == 200, after.text
        assert Decimal(after.json()["known_total_rub"]) - Decimal(
            before["known_total_rub"]
        ) == Decimal("1500.50")
        expenses = client.get(
            "/api/v1/analytics/dashboard", params={**params, "resource_id": str(WORK_SERVICES_ID)}
        )
        assert expenses.status_code == 200, expenses.text
        assert expenses.json()["known_total_rub"] == "1500.50"
        exported = client.get(
            "/api/v1/exports/consumption",
            params={**params, "format": "csv", "resource_id": str(WORK_SERVICES_ID)},
        )
        assert exported.status_code == 200, exported.text
        export_rows = list(csv.reader(StringIO(exported.content.decode("utf-8-sig"))))
        assert len(export_rows) == 2 and Decimal(export_rows[1][5]) == Decimal("1500.50")
        reserved_url = f"/api/v1/catalogs/resource-types/{WORK_SERVICES_ID}"
        assert (
            client.patch(
                reserved_url, headers={"If-Match": '"1"'}, json={"active": False}
            ).status_code
            == 403
        )
        assert client.delete(reserved_url, headers={"If-Match": '"1"'}).status_code == 403
        other_month = client.get(
            "/api/v1/analytics/dashboard",
            params={**params, "month": "2026-09", "resource_id": str(WORK_SERVICES_ID)},
        )
        assert other_month.json()["known_total_rub"] == "0.00"
        other_branch = client.get(
            "/api/v1/analytics/dashboard",
            params={
                **params,
                "branch_id": str(engineer.branch_ids[1]),
                "resource_id": str(WORK_SERVICES_ID),
            },
        )
        assert other_branch.json()["known_total_rub"] == "0.00"
        reloaded = JsonUnitOfWork(test_settings.state_file).read_snapshot()
        stored = next(r for r in reloaded.service_requests if str(r.id) == item["id"])
        assert stored.data["expense"]["amount_rub"] == "1500.50"


def test_direct_assignment_scope_and_recurrence(workflow_app):
    app, uow, owner, engineer = workflow_app
    with TestClient(app) as client:
        login(client, owner)
        foreign = next(
            b
            for b in uow.read_snapshot().branches
            if b.id not in engineer.branch_ids
            and b.network_id == owner.network_id
            and b.archived_at is None
        )
        mt = next(t for t in uow.read_snapshot().maintenance_types if t.active)
        denied = client.post(
            "/api/v1/tasks",
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "branch_id": str(foreign.id),
                "maintenance_type_id": str(mt.id),
                "title": "Чужое ОПС",
                "assigned_user_id": str(engineer.id),
                "due_at": "2026-12-10T12:00:00Z",
                "status": "planned",
                "recurrence_days": None,
                "custom_values": [],
            },
        )
        assert denied.status_code == 422
        item = direct_work(client, uow, engineer, recurrence_days=30)
        login(client, engineer)
        item = succeed(client, item, "start")
        item = succeed(client, item, "submit", result="Проверено")
        login(client, owner)
        item = succeed(client, item, "finish")
        works = client.get("/api/v1/service-requests", params={"work_only": True}).json()["items"]
        assert len(works) == 2
        assert sum(r["data"]["work_status"] == "assigned" for r in works) == 1
        assert command(client, item, "finish").status_code == 409
