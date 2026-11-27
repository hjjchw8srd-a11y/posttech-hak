import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from legacy_seed.config import DEFAULT_AS_OF_ISO
from legacy_seed.generator import build_seed_snapshot

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.resources import router as resources_router
from app.config import Settings
from app.domain.access_scope import AccessScope
from app.domain.clock import ensure_utc
from app.domain.common import HeatingKind, NotFoundError, RoleCode
from app.main import create_app
from app.services.calculations import CalculationsService
from app.storage.json_uow import JsonUnitOfWork

pytestmark = pytest.mark.api

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OPENAPI_PATH = PROJECT_ROOT / "contracts" / "openapi.json"
ALLOWED_ORIGIN = "http://127.0.0.1:5173"


class MutableClock:
    def __init__(self, initial_time: datetime) -> None:
        self.current_time = ensure_utc(initial_time)

    def now(self) -> datetime:
        return self.current_time

    def advance(self, **kwargs: int) -> datetime:
        self.current_time = self.current_time + timedelta(**kwargs)
        return self.current_time


def _load_openapi_spec() -> dict[str, Any]:
    with OPENAPI_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def assert_matches_openapi(schema_name: str, payload: Any) -> None:
    spec = _load_openapi_spec()
    schema = {"$ref": f"#/components/schemas/{schema_name}", **spec}
    validator_cls = jsonschema.validators.validator_for(spec)
    validator_cls(schema).validate(payload)


def build_resources_test_app(
    settings: Settings,
    *,
    clock: MutableClock | None = None,
    seed_initial: bool = True,
) -> tuple[FastAPI, MutableClock, JsonUnitOfWork]:
    default_time = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))
    active_clock = clock or MutableClock(default_time)
    assert settings.state_file is not None
    uow = JsonUnitOfWork(settings.state_file, clock=active_clock)
    if seed_initial:
        snapshot, _ = build_seed_snapshot(as_of=active_clock.now())
        uow.write_initial_snapshot(snapshot)
    app = create_app(settings)
    app.state.clock = active_clock
    register_domain_exception_handlers(app)
    for router in (auth_router, branches_router, catalogs_router, resources_router):
        app.include_router(router)
    return app, active_clock, uow


def login_as_user(client: TestClient, user_id: UUID) -> None:
    resp = client.post(
        "/api/v1/auth/demo-session",
        json={"user_id": str(user_id)},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert resp.status_code == 200


def login_as_role(client: TestClient, uow: JsonUnitOfWork, role_code: RoleCode) -> UUID:
    snapshot = uow.read_snapshot()
    target = next(item for item in snapshot.users if item.role_code == role_code)
    login_as_user(client, target.id)
    return target.id


def _create_clean_branch(
    client: TestClient,
    snap: Any,
    settlement_id: UUID,
    branch_type_id: UUID,
    responsible_id: UUID,
    postal_code: str,
) -> str:
    required_def = next(
        d
        for d in snap.custom_field_definitions
        if d.entity_type.value == "branch" and d.required
    )
    resp = client.post(
        "/api/v1/branches",
        json={
            "postal_code": postal_code,
            "settlement_id": str(settlement_id),
            "branch_type_id": str(branch_type_id),
            "address": "ул. Энергетиков, д. 1",
            "area_m2": "120",
            "floors": 1,
            "weekly_open_hours": "40",
            "timezone": "Europe/Moscow",
            "schedule": [{"weekday": 1, "open": "09:00", "close": "18:00"}],
            "responsible_user_ids": [str(responsible_id)],
            "heating_kind": HeatingKind.CENTRAL.value,
            "custom_values": [{"definition_id": str(required_def.id), "value": True}],
        },
        headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_meters_crud_filters_concurrency_idempotency_and_restart(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_resources_test_app(test_settings)
    snap = uow.read_snapshot()
    settlement = snap.settlements[0]
    other_region = next(r for r in snap.regions if r.id != settlement.region_id)
    foreign_settlement = next(s for s in snap.settlements if s.region_id == other_region.id)
    branch_type = snap.branch_types[0]
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")

    with TestClient(app) as client:
        assert client.get("/api/v1/meters").status_code == 401
        assert client.get("/api/v1/readings").status_code == 401
        assert client.get("/api/v1/tariffs").status_code == 401
        assert client.get("/api/v1/visitors").status_code == 401

        login_as_role(client, uow, RoleCode.MANAGER)
        branch_id = _create_clean_branch(
            client, snap, settlement.id, branch_type.id, maint.id, "179901"
        )

        bad_sort = client.get("/api/v1/meters?sort=bad_field")
        assert bad_sort.status_code == 422
        assert_matches_openapi("Error", bad_sort.json())

        incompat = client.get(
            f"/api/v1/meters?region_id={settlement.region_id}"
            f"&settlement_id={foreign_settlement.id}"
        )
        assert incompat.status_code == 422
        assert incompat.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"

        seed_list = client.get("/api/v1/meters?resource_id=electricity&limit=5&sort=-serial_number")
        assert seed_list.status_code == 200
        assert_matches_openapi("MeterList", seed_list.json())
        assert len(seed_list.json()["items"]) == 5

        idem_key = str(uuid4())
        payload = {
            "branch_id": branch_id,
            "resource_type_id": str(elec.id),
            "serial_number": "EL-9901",
            "multiplier": "2",
            "installed_at": "2026-10-01T00:00:00Z",
            "retired_at": None,
            "initial_value": "100",
            "replacement_of_id": None,
            "equipment_id": None,
        }
        bad_num = client.post(
            "/api/v1/meters",
            json={**payload, "multiplier": 2},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_num.status_code == 422

        created = client.post(
            "/api/v1/meters",
            json=payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert created.status_code == 201
        assert created.headers["ETag"] == '"1"'
        meter_body = created.json()
        assert_matches_openapi("Meter", meter_body)
        meter_id = meter_body["id"]

        replay = client.post(
            "/api/v1/meters",
            json=payload,
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert replay.status_code == 201
        assert replay.json()["id"] == meter_id

        idem_conflict = client.post(
            "/api/v1/meters",
            json={**payload, "serial_number": "EL-OTHER"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idem_key},
        )
        assert idem_conflict.status_code == 409

        fetched = client.get(f"/api/v1/meters/{meter_id}")
        assert fetched.status_code == 200
        assert_matches_openapi("Meter", fetched.json())

        no_if_match = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"serial_number": "EL-9902"},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert no_if_match.status_code == 428

        bad_if_match = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"serial_number": "EL-9902"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": "bad"},
        )
        assert bad_if_match.status_code == 422

        stale = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"serial_number": "EL-9902"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"99"'},
        )
        assert stale.status_code == 412

        patched = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"serial_number": "EL-9902"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patched.status_code == 200
        assert patched.headers["ETag"] == '"2"'
        assert patched.json()["serial_number"] == "EL-9902"

        filtered = client.get(
            f"/api/v1/meters?branch_id={branch_id}&resource_id=electricity&q=EL-9902"
        )
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 1
        assert filtered.json()["items"][0]["id"] == meter_id

        archived_id = client.post(
            "/api/v1/meters",
            json={**payload, "serial_number": "EL-TMP"},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        ).json()["id"]
        deleted = client.delete(
            f"/api/v1/meters/{archived_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/meters/{archived_id}").status_code == 404

    restarted_app, _, restarted_uow = build_resources_test_app(
        test_settings, clock=clock, seed_initial=False
    )
    with TestClient(restarted_app) as client2:
        login_as_role(client2, restarted_uow, RoleCode.MANAGER)
        persisted = client2.get(f"/api/v1/meters/{meter_id}")
        assert persisted.status_code == 200
        assert persisted.json()["serial_number"] == "EL-9902"
        assert client2.get(f"/api/v1/meters/{archived_id}").status_code == 404


def test_readings_source_monotonic_neighbors_and_replacement_lifecycle(
    test_settings: Settings,
) -> None:
    app, _, uow = build_resources_test_app(test_settings)
    snap = uow.read_snapshot()
    settlement = snap.settlements[0]
    branch_type = snap.branch_types[0]
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.MANAGER)
        branch_id = _create_clean_branch(
            client, snap, settlement.id, branch_type.id, maint.id, "179902"
        )

        m_resp = client.post(
            "/api/v1/meters",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "serial_number": "EL-MONO",
                "multiplier": "1",
                "installed_at": "2026-10-01T00:00:00Z",
                "retired_at": None,
                "initial_value": "100",
                "replacement_of_id": None,
                "equipment_id": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert m_resp.status_code == 201
        meter_id = m_resp.json()["id"]

        for bad_source in ("seed", "import"):
            resp = client.post(
                "/api/v1/readings",
                json={
                    "meter_id": meter_id,
                    "measured_at": "2026-10-01T00:00:00Z",
                    "value": "100",
                    "source": bad_source,
                    "quality": "actual",
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            )
            assert resp.status_code == 422
            assert resp.json()["error"]["code"] == "INVALID_READING_SOURCE"

        num_val = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-01T00:00:00Z",
                "value": 100,
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert num_val.status_code == 422

        before_install = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-09-30T23:59:59Z",
                "value": "100",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert before_install.status_code == 422
        assert before_install.json()["error"]["code"] == "READING_BEFORE_INSTALL"

        below_init = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-01T00:00:00Z",
                "value": "99",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert below_init.status_code == 422
        assert below_init.json()["error"]["code"] == "READING_BELOW_INITIAL"

        r0 = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-01T00:00:00Z",
                "value": "120",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert r0.status_code == 201
        assert_matches_openapi("Reading", r0.json())

        dup_ts = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-01T00:00:00Z",
                "value": "120",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert dup_ts.status_code == 409
        assert dup_ts.json()["error"]["code"] == "DUPLICATE_READING"

        r2 = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-31T00:00:00Z",
                "value": "200",
                "source": "manual",
                "quality": "estimated",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert r2.status_code == 201
        r2_id = r2.json()["id"]

        append_decrease = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-11-01T00:00:00Z",
                "value": "199",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert append_decrease.status_code == 422
        assert append_decrease.json()["error"]["code"] == "READING_DECREASE"

        mid_too_low = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-15T00:00:00Z",
                "value": "110",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert mid_too_low.status_code == 422
        assert mid_too_low.json()["error"]["code"] == "READING_DECREASE"

        mid_too_high = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-15T00:00:00Z",
                "value": "210",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert mid_too_high.status_code == 422
        assert mid_too_high.json()["error"]["code"] == "READING_DECREASE"

        r1 = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-15T00:00:00Z",
                "value": "150",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert r1.status_code == 201
        r1_id = r1.json()["id"]

        zero_delta = client.post(
            "/api/v1/readings",
            json={
                "meter_id": meter_id,
                "measured_at": "2026-10-16T00:00:00Z",
                "value": "150",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert zero_delta.status_code == 201

        patch_bad_source = client.patch(
            f"/api/v1/readings/{r1_id}",
            json={"source": "seed"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patch_bad_source.status_code == 422
        assert patch_bad_source.json()["error"]["code"] == "INVALID_READING_SOURCE"

        patch_decrease = client.patch(
            f"/api/v1/readings/{r1_id}",
            json={"value": "115"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patch_decrease.status_code == 422
        assert patch_decrease.json()["error"]["code"] == "READING_DECREASE"

        patch_exceed_next = client.patch(
            f"/api/v1/readings/{r1_id}",
            json={"value": "151"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patch_exceed_next.status_code == 422
        assert patch_exceed_next.json()["error"]["code"] == "READING_DECREASE"

        r_list = client.get(f"/api/v1/readings?meter_id={meter_id}&sort=-measured_at")
        assert r_list.status_code == 200
        assert_matches_openapi("ReadingList", r_list.json())
        assert r_list.json()["total"] == 4

        meter_in_use = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"multiplier": "3"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert meter_in_use.status_code == 409
        assert meter_in_use.json()["error"]["code"] == "METER_IN_USE"

        delete_in_use = client.delete(
            f"/api/v1/meters/{meter_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert delete_in_use.status_code == 409

        retire_estimated = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"retired_at": "2026-10-31T00:00:00Z"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert retire_estimated.status_code == 409
        assert retire_estimated.json()["error"]["code"] == "FINAL_READING_REQUIRED"

        make_actual = client.patch(
            f"/api/v1/readings/{r2_id}",
            json={"quality": "actual"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert make_actual.status_code == 200
        assert make_actual.headers["ETag"] == '"2"'

        retire_ok = client.patch(
            f"/api/v1/meters/{meter_id}",
            json={"retired_at": "2026-10-31T00:00:00Z"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert retire_ok.status_code == 200
        assert retire_ok.json()["retired_at"] == "2026-10-31T00:00:00Z"

        del_final = client.delete(
            f"/api/v1/readings/{r2_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert del_final.status_code == 409

        del_mid = client.delete(
            f"/api/v1/readings/{r1_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert del_mid.status_code == 204
        assert client.get(f"/api/v1/readings/{r1_id}").status_code == 404

        bad_timing = client.post(
            "/api/v1/meters",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "serial_number": "EL-NEW",
                "multiplier": "1",
                "installed_at": "2026-10-31T01:00:00Z",
                "retired_at": None,
                "initial_value": "0",
                "replacement_of_id": meter_id,
                "equipment_id": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_timing.status_code == 422
        assert bad_timing.json()["error"]["code"] == "INVALID_REPLACEMENT_TIMING"

        new_meter = client.post(
            "/api/v1/meters",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "serial_number": "EL-NEW",
                "multiplier": "1",
                "installed_at": "2026-10-31T00:00:00Z",
                "retired_at": None,
                "initial_value": "0",
                "replacement_of_id": meter_id,
                "equipment_id": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert new_meter.status_code == 201
        new_meter_id = new_meter.json()["id"]

        not_retired = client.post(
            "/api/v1/meters",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "serial_number": "EL-NEW-2",
                "multiplier": "1",
                "installed_at": "2026-11-01T00:00:00Z",
                "retired_at": None,
                "initial_value": "0",
                "replacement_of_id": new_meter_id,
                "equipment_id": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert not_retired.status_code == 409
        assert not_retired.json()["error"]["code"] == "REPLACEMENT_TARGET_NOT_RETIRED"


def test_tariffs_overlap_and_visitors_uniqueness(test_settings: Settings) -> None:
    app, clock, uow = build_resources_test_app(test_settings)
    snap = uow.read_snapshot()
    settlement = snap.settlements[0]
    branch_type = snap.branch_types[0]
    maint = next(u for u in snap.users if u.role_code == RoleCode.MAINTENANCE and u.region_ids)
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.MANAGER)
        branch_id = _create_clean_branch(
            client, snap, settlement.id, branch_type.id, maint.id, "179903"
        )

        bad_range = client.post(
            "/api/v1/tariffs",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "valid_from": "2026-10-15T00:00:00Z",
                "valid_to": "2026-10-15T00:00:00Z",
                "price_per_unit": "5.50",
                "currency": "RUB",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_range.status_code == 422
        assert bad_range.json()["error"]["code"] == "INVALID_TARIFF_RANGE"

        t1 = client.post(
            "/api/v1/tariffs",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "valid_from": "2026-10-01T00:00:00Z",
                "valid_to": "2026-10-16T00:00:00Z",
                "price_per_unit": "5.50",
                "currency": "RUB",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert t1.status_code == 201
        assert_matches_openapi("Tariff", t1.json())
        t1_id = t1.json()["id"]

        overlap = client.post(
            "/api/v1/tariffs",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "valid_from": "2026-10-15T00:00:00Z",
                "valid_to": None,
                "price_per_unit": "6.50",
                "currency": "RUB",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert overlap.status_code == 422
        assert overlap.json()["error"]["code"] == "TARIFF_OVERLAP"

        t2 = client.post(
            "/api/v1/tariffs",
            json={
                "branch_id": branch_id,
                "resource_type_id": str(elec.id),
                "valid_from": "2026-10-16T00:00:00Z",
                "valid_to": None,
                "price_per_unit": "0",
                "currency": "RUB",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert t2.status_code == 201
        t2_id = t2.json()["id"]

        patch_overlap = client.patch(
            f"/api/v1/tariffs/{t1_id}",
            json={"valid_to": "2026-10-20T00:00:00Z"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patch_overlap.status_code == 422
        assert patch_overlap.json()["error"]["code"] == "TARIFF_OVERLAP"

        patch_price = client.patch(
            f"/api/v1/tariffs/{t2_id}",
            json={"price_per_unit": "6.50"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patch_price.status_code == 200
        assert patch_price.headers["ETag"] == '"2"'

        t_list = client.get(
            f"/api/v1/tariffs?branch_id={branch_id}&resource_id=electricity&sort=-valid_from"
        )
        assert t_list.status_code == 200
        assert_matches_openapi("TariffList", t_list.json())
        assert [item["id"] for item in t_list.json()["items"]] == [t2_id, t1_id]

        del_t1 = client.delete(
            f"/api/v1/tariffs/{t1_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert del_t1.status_code == 204
        assert client.get(f"/api/v1/tariffs/{t1_id}").status_code == 404

        v1 = client.post(
            "/api/v1/visitors",
            json={"branch_id": branch_id, "month": "2026-10", "visitors": 0},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert v1.status_code == 201
        assert_matches_openapi("Visitor", v1.json())
        v1_id = v1.json()["id"]

        dup_v = client.post(
            "/api/v1/visitors",
            json={"branch_id": branch_id, "month": "2026-10", "visitors": 50},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert dup_v.status_code == 409

        bad_v = client.post(
            "/api/v1/visitors",
            json={"branch_id": branch_id, "month": "2026-13", "visitors": 10},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert bad_v.status_code == 422

        patch_v = client.patch(
            f"/api/v1/visitors/{v1_id}",
            json={"visitors": 320},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert patch_v.status_code == 200
        assert patch_v.json()["visitors"] == 320

        v_list = client.get(f"/api/v1/visitors?branch_id={branch_id}&month=2026-10&sort=month")
        assert v_list.status_code == 200
        assert_matches_openapi("VisitorList", v_list.json())
        assert v_list.json()["total"] == 1

    restarted_app, _, restarted_uow = build_resources_test_app(
        test_settings, clock=clock, seed_initial=False
    )
    with TestClient(restarted_app) as client2:
        login_as_role(client2, restarted_uow, RoleCode.MANAGER)
        assert client2.get(f"/api/v1/tariffs/{t2_id}").json()["price_per_unit"] == "6.5"
        assert client2.get(f"/api/v1/visitors/{v1_id}").json()["visitors"] == 320
        del_v = client2.delete(
            f"/api/v1/visitors/{v1_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"2"'},
        )
        assert del_v.status_code == 204
        assert client2.get(f"/api/v1/visitors/{v1_id}").status_code == 404


def test_rbac_and_scope_isolation_across_roles(test_settings: Settings) -> None:
    app, _, uow = build_resources_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE and u.branch_ids)
    own_branch_id = employee.branch_ids[0]
    foreign_branch = next(b for b in snap.branches if b.id != own_branch_id)
    own_meter = next(m for m in snap.meters if m.branch_id == own_branch_id)
    foreign_meter = next(m for m in snap.meters if m.branch_id == foreign_branch.id)
    foreign_reading = next(r for r in snap.meter_readings if r.meter_id == foreign_meter.id)
    foreign_tariff = next(t for t in snap.tariffs if t.branch_id == foreign_branch.id)
    foreign_visitor = next(v for v in snap.visitor_statistics if v.branch_id == foreign_branch.id)
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")

    with TestClient(app) as client:
        login_as_user(client, employee.id)

        assert client.get(f"/api/v1/meters?branch_id={own_branch_id}").status_code == 200
        assert client.get(f"/api/v1/tariffs?branch_id={own_branch_id}").status_code == 200
        assert client.get(f"/api/v1/meters/{foreign_meter.id}").status_code == 404
        assert client.get(f"/api/v1/readings/{foreign_reading.id}").status_code == 404
        assert client.get(f"/api/v1/tariffs/{foreign_tariff.id}").status_code == 404
        assert client.get(f"/api/v1/visitors/{foreign_visitor.id}").status_code == 404

        emp_meter = client.post(
            "/api/v1/meters",
            json={
                "branch_id": str(own_branch_id),
                "resource_type_id": str(elec.id),
                "serial_number": "EMP-1",
                "multiplier": "1",
                "installed_at": "2026-11-01T00:00:00Z",
                "retired_at": None,
                "initial_value": "0",
                "replacement_of_id": None,
                "equipment_id": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_meter.status_code == 403

        emp_tariff = client.post(
            "/api/v1/tariffs",
            json={
                "branch_id": str(own_branch_id),
                "resource_type_id": str(elec.id),
                "valid_from": "2030-01-01T00:00:00Z",
                "valid_to": None,
                "price_per_unit": "7",
                "currency": "RUB",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_tariff.status_code == 403

        emp_foreign_reading = client.post(
            "/api/v1/readings",
            json={
                "meter_id": str(foreign_meter.id),
                "measured_at": "2029-01-01T00:00:00Z",
                "value": "999999",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_foreign_reading.status_code == 404

        emp_own_reading = client.post(
            "/api/v1/readings",
            json={
                "meter_id": str(own_meter.id),
                "measured_at": "2029-01-01T00:00:00Z",
                "value": "999999",
                "source": "manual",
                "quality": "actual",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_own_reading.status_code == 201
        own_reading_id = emp_own_reading.json()["id"]

        emp_patch_reading = client.patch(
            f"/api/v1/readings/{own_reading_id}",
            json={"value": "1000000"},
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
        )
        assert emp_patch_reading.status_code == 200

        emp_own_visitor = client.post(
            "/api/v1/visitors",
            json={"branch_id": str(own_branch_id), "month": "2029-01", "visitors": 400},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_own_visitor.status_code == 201

        emp_foreign_visitor = client.post(
            "/api/v1/visitors",
            json={"branch_id": str(foreign_branch.id), "month": "2029-01", "visitors": 400},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert emp_foreign_visitor.status_code == 404

        reg_mgr = next(
            u for u in snap.users if u.role_code == RoleCode.REGIONAL_MANAGER and u.region_ids
        )
        settlement_region = {s.id: s.region_id for s in snap.settlements}
        foreign_to_reg_mgr = next(
            b for b in snap.branches if settlement_region[b.settlement_id] not in reg_mgr.region_ids
        )
        in_scope_settlement = next(
            s for s in snap.settlements if s.region_id in reg_mgr.region_ids
        )
        branch_type = snap.branch_types[0]
        maint = next(
            u
            for u in snap.users
            if u.role_code == RoleCode.MAINTENANCE
            and any(rid in reg_mgr.region_ids for rid in u.region_ids)
        )
        foreign_rm_meter = next(m for m in snap.meters if m.branch_id == foreign_to_reg_mgr.id)

        login_as_role(client, uow, RoleCode.MANAGER)
        rm_branch_id = _create_clean_branch(
            client, snap, in_scope_settlement.id, branch_type.id, maint.id, "179904"
        )

        login_as_user(client, reg_mgr.id)
        assert client.get(f"/api/v1/meters/{foreign_rm_meter.id}").status_code == 404
        assert (
            client.patch(
                f"/api/v1/meters/{foreign_rm_meter.id}",
                json={"serial_number": "X"},
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/v1/tariffs",
                json={
                    "branch_id": rm_branch_id,
                    "resource_type_id": str(elec.id),
                    "valid_from": "2035-01-01T00:00:00Z",
                    "valid_to": None,
                    "price_per_unit": "8",
                    "currency": "RUB",
                },
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 201
        )


def test_archived_resource_type_regression_preserves_history_and_blocks_new_links(
    test_settings: Settings,
) -> None:
    app, clock, uow = build_resources_test_app(test_settings)
    snap = uow.read_snapshot()
    first_branch = snap.branches[0]
    elec = next(rt for rt in snap.resource_types if rt.code == "electricity")
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    first_region_id = settlement_region[first_branch.settlement_id]
    rm_user = next(
        u
        for u in snap.users
        if u.role_code == RoleCode.REGIONAL_MANAGER and first_region_id in u.region_ids
    )
    foreign_branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] not in rm_user.region_ids
    )
    admin_scope = AccessScope(
        user_id=uuid4(),
        role_code=RoleCode.ADMIN,
        scope_revision=1,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )
    before_report = CalculationsService(uow).build_consumption_report(
        admin_scope, month="2026-10", branch_id=first_branch.id
    )
    assert before_report.total_cost_rub == Decimal("45900.00")

    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.ADMIN)
        archive_resp = client.delete(
            f"/api/v1/catalogs/resource-types/{elec.id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{elec.version}"'},
        )
        assert archive_resp.status_code == 204

        catalog_list = client.get("/api/v1/catalogs/resource-types")
        assert catalog_list.status_code == 200
        assert all(item["id"] != str(elec.id) for item in catalog_list.json()["items"])

        new_meter_blocked = client.post(
            "/api/v1/meters",
            json={
                "branch_id": str(first_branch.id),
                "resource_type_id": str(elec.id),
                "serial_number": "BLOCKED-ARCH",
                "multiplier": "1",
                "installed_at": "2026-11-10T00:00:00Z",
                "retired_at": None,
                "initial_value": "0",
                "replacement_of_id": None,
                "equipment_id": None,
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert new_meter_blocked.status_code == 409
        assert new_meter_blocked.json()["error"]["code"] == "CATALOG_INACTIVE"

        new_tariff_blocked = client.post(
            "/api/v1/tariffs",
            json={
                "branch_id": str(first_branch.id),
                "resource_type_id": str(elec.id),
                "valid_from": "2035-01-01T00:00:00Z",
                "valid_to": None,
                "price_per_unit": "9.00",
                "currency": "RUB",
            },
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert new_tariff_blocked.status_code == 409
        assert new_tariff_blocked.json()["error"]["code"] == "CATALOG_INACTIVE"

        login_as_user(client, rm_user.id)
        for query_val in (str(elec.id), "electricity"):
            meters_resp = client.get(
                f"/api/v1/meters?branch_id={first_branch.id}&resource_id={query_val}"
            )
            assert meters_resp.status_code == 200
            assert meters_resp.json()["total"] >= 1

            readings_resp = client.get(
                f"/api/v1/readings?branch_id={first_branch.id}&resource_id={query_val}"
            )
            assert readings_resp.status_code == 200
            assert readings_resp.json()["total"] >= 1

            tariffs_resp = client.get(
                f"/api/v1/tariffs?branch_id={first_branch.id}&resource_id={query_val}"
            )
            assert tariffs_resp.status_code == 200
            assert tariffs_resp.json()["total"] >= 1

        foreign_resp = client.get(
            f"/api/v1/meters?branch_id={foreign_branch.id}&resource_id={elec.id}"
        )
        assert foreign_resp.status_code == 404

    restarted_app, _, restarted_uow = build_resources_test_app(
        test_settings, clock=clock, seed_initial=False
    )
    restarted_calc = CalculationsService(restarted_uow)
    after_report = restarted_calc.build_consumption_report(
        admin_scope, month="2026-10", branch_id=first_branch.id
    )
    assert after_report.rows == before_report.rows
    assert after_report.total_cost_rub == Decimal("45900.00")
    assert after_report.complete_count == 3
    assert after_report.expected_count == 3

    rm_scope = AccessScope(
        user_id=rm_user.id,
        role_code=RoleCode.REGIONAL_MANAGER,
        scope_revision=1,
        is_global=False,
        allowed_region_ids=rm_user.region_ids,
        allowed_branch_ids=frozenset(
            b.id
            for b in restarted_uow.read_snapshot().branches
            if settlement_region[b.settlement_id] in rm_user.region_ids
        ),
        primary_branch_id=None,
    )
    rm_elec_report = restarted_calc.build_consumption_report(
        rm_scope,
        month="2026-10",
        branch_id=first_branch.id,
        resource_id=str(elec.id),
    )
    assert rm_elec_report.total_cost_rub == Decimal("7980.00")

    with pytest.raises(NotFoundError):
        restarted_calc.build_consumption_report(
            rm_scope,
            month="2026-10",
            branch_id=foreign_branch.id,
            resource_id=str(elec.id),
        )

    repl_meter = next(
        m for m in restarted_uow.read_snapshot().meters if m.retired_at is not None
    )
    with TestClient(restarted_app) as client2:
        login_as_role(client2, restarted_uow, RoleCode.MANAGER)
        retired_get = client2.get(f"/api/v1/meters/{repl_meter.id}")
        assert retired_get.status_code == 200
        retired_readings = client2.get(f"/api/v1/readings?meter_id={repl_meter.id}")
        assert retired_readings.status_code == 200
        assert retired_readings.json()["total"] >= 1
