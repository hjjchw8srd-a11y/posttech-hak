import json
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.credential_helpers import login_for

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.analytics import router as analytics_router
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.leaderboard import router as leaderboard_router
from app.config import Settings
from app.domain.clock import ensure_utc
from app.domain.common import AnalyticKind, RoleCode
from app.main import create_app
from app.seed.config import DEFAULT_AS_OF_ISO
from app.seed.generator import build_seed_snapshot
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


def build_analytics_test_app(
    settings: Settings,
    *,
    clock: MutableClock | None = None,
) -> tuple[FastAPI, MutableClock, JsonUnitOfWork, dict[str, str]]:
    default_time = datetime.fromisoformat(DEFAULT_AS_OF_ISO.replace("Z", "+00:00"))
    active_clock = clock or MutableClock(default_time)
    assert settings.state_file is not None
    uow = JsonUnitOfWork(settings.state_file, clock=active_clock)
    snapshot, manifest = build_seed_snapshot(as_of=active_clock.now())
    uow.write_initial_snapshot(snapshot)
    app = create_app(settings)
    app.state.clock = active_clock
    register_domain_exception_handlers(app)
    for router in (
        auth_router,
        branches_router,
        catalogs_router,
        analytics_router,
        leaderboard_router,
    ):
        app.include_router(router)
    return app, active_clock, uow, manifest.scenario_ids


def login_as_user(client: TestClient, user_id: UUID) -> None:
    resp = login_for(client, str(user_id), {"Origin": ALLOWED_ORIGIN})
    assert resp.status_code == 200


def login_as_role(client: TestClient, uow: JsonUnitOfWork, role_code: RoleCode) -> UUID:
    snapshot = uow.read_snapshot()
    target = next(item for item in snapshot.users if item.role_code == role_code)
    login_as_user(client, target.id)
    return target.id


def test_registry_updated_sort_and_calendar_boundaries(test_settings: Settings) -> None:
    app, _, uow, _ = build_analytics_test_app(test_settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        for sort in ("updated_at", "-updated_at"):
            response = client.get("/api/v1/branches", params={"sort": sort, "limit": 100})
            assert response.status_code == 200, response.text
            timestamps = [item["updated_at"] for item in response.json()["items"]]
            assert timestamps == sorted(timestamps, reverse=sort.startswith("-"))
        dashboard = client.get("/api/v1/analytics/dashboard?month=1970-01")
        assert dashboard.status_code == 200
        assert all(item["month"] >= "1970-01" for item in dashboard.json()["dynamics"])
        for month in ("0000-01", "0001-01", "9999-12"):
            response = client.get("/api/v1/readings", params={"month": month})
            assert response.status_code == 422, response.text


def test_benefit_api_demo_and_branch_scope(test_settings: Settings) -> None:
    app, _, uow, scenarios = build_analytics_test_app(test_settings)
    route = "/api/v1/analytics/benefit"
    with TestClient(app) as client:
        query = {"demo_branch": "OPS-0056", "month": "2025-01", "fraction_pct": 50}
        assert client.get(route, params=query).status_code == 401
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        response = client.get(route, params=query)
        assert response.status_code == 200
        assert_matches_openapi("BenefitList", response.json())
        [actual] = response.json()["items"]
        assert (actual["leader_label"], actual["amount_rub"], actual["saving_rub"]) == (
            "OPS-0055",
            "5000.00",
            "2500.00",
        )

        fixed = client.get(route, params={**query, "demo_branch": "OPS-0062"})
        [item] = fixed.json()["items"]
        assert item["tariff_status"] == "fixed"
        assert item["excess"] == "4" and item["amount_rub"] == "0.00"

        forecast = client.get(
            route,
            params={
                **query,
                "mode": "forecast",
                "demo_branch": "OPS-0004",
            },
        )
        [item] = forecast.json()["items"]
        assert item["mode"] == "forecast" and item["is_demo"] is True
        assert item["quantity"] is not None and item["amount_rub"] == "327.02"

        login_as_role(client, uow, RoleCode.EMPLOYEE)
        denied = client.get(
            route,
            params={
                "month": "2026-10",
                "branch_id": scenarios["electricity_spike"],
            },
        )
        assert denied.status_code in {403, 404}


@pytest.mark.parametrize(("fixed_monthly_rub", "status"), [("0", "not_billed"), ("1200", "fixed")])
def test_actual_benefit_distinguishes_zero_rate_billing_schemes(
    test_settings: Settings, fixed_monthly_rub: str, status: str
) -> None:
    app, _, uow, scenarios = build_analytics_test_app(test_settings)
    snapshot = uow.read_snapshot()
    branch_id = UUID(scenarios["electricity_spike"])
    electricity = next(
        row for row in snapshot.resource_types if row.analytic_kind == AnalyticKind.ELECTRICITY
    )
    tariffs = tuple(
        replace(row, price_per_unit=Decimal(0), fixed_monthly_rub=Decimal(fixed_monthly_rub))
        if row.branch_id == branch_id and row.resource_type_id == electricity.id
        else row
        for row in snapshot.tariffs
    )
    uow.write_initial_snapshot(replace(snapshot, tariffs=tariffs), allow_overwrite=True)
    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        response = client.get(
            "/api/v1/analytics/benefit", params={"branch_id": branch_id, "month": "2026-10"}
        )
    assert response.status_code == 200
    assert_matches_openapi("BenefitList", response.json())
    item = next(row for row in response.json()["items"] if row["resource"] == "electricity")
    assert item["tariff_status"] == status and item["tariff"] is None
    assert Decimal(item["excess"]) > 0
    assert item["amount_rub"] == "0.00" and item["saving_rub"] == "0.00"


def test_analytics_dashboard_consumption_anomalies_recommendations_api(
    test_settings: Settings,
) -> None:
    app, _, uow, scenario_ids = build_analytics_test_app(test_settings)
    snap = uow.read_snapshot()
    spike_id = scenario_ids["electricity_spike"]
    leak_id = scenario_ids["water_leak"]
    tariff_branch_id = scenario_ids["tariff_change"]

    with TestClient(app) as client:
        assert client.get("/api/v1/analytics/dashboard?month=2026-10").status_code == 401

        login_as_role(client, uow, RoleCode.NETWORK_OWNER)

        future = client.get("/api/v1/analytics/dashboard?month=2026-12")
        assert future.status_code == 422
        assert future.json()["error"]["code"] == "FUTURE_PERIOD"

        dash = client.get("/api/v1/analytics/dashboard?month=2026-10")
        assert dash.status_code == 200
        dash_body = dash.json()
        assert_matches_openapi("Dashboard", dash_body)
        assert dash_body["branch_count"] == 64
        assert dash_body["total_cost_rub"] is None
        assert Decimal(dash_body["known_total_rub"]) > Decimal("0")
        assert len(dash_body["dynamics"]) == 6
        assert dash_body["anomalies_count"] >= 2
        assert dash_body["overdue_count"] >= 2
        assert dash_body["is_demo"] is True
        assert len(dash_body["attention"]) >= 1

        bad_sort = client.get("/api/v1/analytics/consumption?month=2026-10&sort=unknown")
        assert bad_sort.status_code == 422
        assert_matches_openapi("Error", bad_sort.json())

        cons = client.get(
            f"/api/v1/analytics/consumption?month=2026-10&branch_id={tariff_branch_id}"
        )
        assert cons.status_code == 200
        assert_matches_openapi("ConsumptionList", cons.json())
        assert cons.json()["total"] == 3

        anom = client.get("/api/v1/analytics/anomalies?month=2026-10")
        assert anom.status_code == 200
        assert_matches_openapi("AnomalyList", anom.json())
        anom_branches = {item["branch_id"] for item in anom.json()["items"]}
        assert spike_id in anom_branches
        assert leak_id in anom_branches

        recs = client.get("/api/v1/analytics/recommendations?month=2026-10")
        assert recs.status_code == 200
        assert_matches_openapi("RecommendationList", recs.json())
        assert recs.json()["total"] == anom.json()["total"]
        assert all(
            Decimal(item["potential_saving_rub"]) > Decimal("0")
            for item in recs.json()["items"]
            if item["potential_saving_rub"] is not None
        )

        other_settlement = next(s for s in snap.settlements if s.region_id != snap.regions[0].id)
        incompat = client.get(
            f"/api/v1/analytics/consumption?month=2026-10"
            f"&region_id={snap.regions[0].id}&settlement_id={other_settlement.id}"
        )
        assert incompat.status_code == 422
        assert incompat.json()["error"]["code"] == "INCOMPATIBLE_GEOGRAPHY"


def test_consumption_explains_unavailable_benchmarks(test_settings: Settings) -> None:
    snapshot, manifest = build_seed_snapshot()
    passport_id = UUID(manifest.scenario_ids["electricity_spike"])
    water_id = UUID(manifest.scenario_ids["water_leak"])
    small_cohort_id = UUID(manifest.scenario_ids["tariff_change"])
    cases = (
        (passport_id, "electricity", "missing_cohort_factors"),
        (water_id, "water", "visitors_missing"),
        (small_cohort_id, "electricity", "insufficient_peers"),
    )
    passport = next(branch for branch in snapshot.branches if branch.id == passport_id)
    settlement = next(item for item in snapshot.settlements if item.id == passport.settlement_id)
    region = next(item for item in snapshot.regions if item.id == settlement.region_id)
    incomplete_region = replace(region, id=uuid4(), code="coverage-test", climate_zone="")
    incomplete_settlement = replace(settlement, id=uuid4(), region_id=incomplete_region.id)
    updated = {
        passport_id: replace(passport, settlement_id=incomplete_settlement.id),
        small_cohort_id: replace(
            next(branch for branch in snapshot.branches if branch.id == small_cohort_id),
            weekly_open_hours=Decimal("1.25"),
        ),
    }
    snapshot = replace(
        snapshot,
        regions=(*snapshot.regions, incomplete_region),
        settlements=(*snapshot.settlements, incomplete_settlement),
        branches=tuple(updated.get(branch.id, branch) for branch in snapshot.branches),
        visitor_statistics=tuple(
            row for row in snapshot.visitor_statistics
            if (row.branch_id, row.month) != (water_id, "2026-10")
        ),
    )
    uow = JsonUnitOfWork(test_settings.state_file)
    uow.write_initial_snapshot(snapshot)
    app = create_app(test_settings)
    app.state.clock = MutableClock(datetime.fromisoformat(DEFAULT_AS_OF_ISO))
    with TestClient(app) as client:
        login_as_role(client, uow, RoleCode.NETWORK_OWNER)
        for branch_id, resource, reason in cases:
            response = client.get(
                "/api/v1/analytics/consumption",
                params={"branch_id": str(branch_id), "month": "2026-10", "resource_id": resource},
            )
            assert response.status_code == 200, response.text
            assert_matches_openapi("ConsumptionList", response.json())
            [row] = response.json()["items"]
            assert row["quantity"] is not None
            assert row["expected"] is None and row["deviation_pct"] is None
            assert row["comparison_reason"] == reason


def test_leaderboard_and_methodology_and_rbac_scope_api(test_settings: Settings) -> None:
    app, _, uow, scenario_ids = build_analytics_test_app(test_settings)
    snap = uow.read_snapshot()
    tie_id = UUID(scenario_ids["tie_scores"])
    tie_peer_id = UUID(scenario_ids["tie_scores_peer"])
    insuf_id = UUID(scenario_ids["insufficient_cohort"])
    tie_branch = next(b for b in snap.branches if b.id == tie_id)
    tie_settlement = next(s for s in snap.settlements if s.id == tie_branch.settlement_id)

    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE and u.branch_ids)
    settlement_region = {s.id: s.region_id for s in snap.settlements}
    own_branch = next(b for b in snap.branches if b.id == employee.primary_branch_id)
    own_region_id = settlement_region[own_branch.settlement_id]
    foreign_branch = next(
        b for b in snap.branches if settlement_region[b.settlement_id] != own_region_id
    )
    foreign_region_id = settlement_region[foreign_branch.settlement_id]

    with TestClient(app) as client:
        assert client.get("/api/v1/leaderboard/methodology").status_code == 401

        login_as_role(client, uow, RoleCode.NETWORK_OWNER)

        meth = client.get("/api/v1/leaderboard/methodology")
        assert meth.status_code == 200
        assert_matches_openapi("Methodology", meth.json())
        assert meth.json()["min_group_size"] == 5
        assert meth.json()["min_peers"] == 5

        bad_country = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={tie_id}&region_id={tie_settlement.region_id}"
        )
        assert bad_country.status_code == 422

        bad_city = client.get(
            f"/api/v1/leaderboard?level=city&month=2026-10&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={tie_id}&region_id={tie_settlement.region_id}"
        )
        assert bad_city.status_code == 422

        bad_metric = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id=water"
            f"&metric=intensity_area&cohort_branch_id={tie_id}"
        )
        assert bad_metric.status_code == 422
        assert bad_metric.json()["error"]["code"] == "METRIC_RESOURCE_MISMATCH"

        not_closed = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-11&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={tie_id}"
        )
        assert not_closed.status_code == 422
        assert not_closed.json()["error"]["code"] == "PERIOD_NOT_CLOSED"

        city_board = client.get(
            f"/api/v1/leaderboard?level=city&month=2026-10&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={tie_id}"
            f"&region_id={tie_settlement.region_id}&settlement_id={tie_settlement.id}"
        )
        assert city_board.status_code == 200
        city_body = city_board.json()
        assert_matches_openapi("Leaderboard", city_body)
        assert city_body["status"] == "complete"
        ranks = {item["branch_id"]: item["rank"] for item in city_body["rows"]}
        assert abs(ranks[str(tie_id)] - ranks[str(tie_peer_id)]) == 1
        assert len(set(ranks.values())) == len(ranks)

        insuf_board = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={insuf_id}"
        )
        assert insuf_board.status_code == 200
        assert_matches_openapi("Leaderboard", insuf_board.json())
        assert insuf_board.json()["status"] == "insufficient"

        login_as_user(client, employee.id)
        assert (
            client.get(
                f"/api/v1/analytics/dashboard?month=2026-10&branch_id={foreign_branch.id}"
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/leaderboard?level=region&month=2026-10&resource_id=electricity"
                f"&metric=intensity_area&cohort_branch_id={own_branch.id}&region_id={foreign_region_id}"
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/v1/leaderboard?level=country&month=2026-10&resource_id=electricity"
                f"&metric=intensity_area&cohort_branch_id={foreign_branch.id}"
            ).status_code
            == 403
        )

        emp_dash = client.get("/api/v1/analytics/dashboard?month=2026-10")
        assert emp_dash.status_code == 200
        assert emp_dash.json()["branch_count"] == 1
        assert emp_dash.json()["anomalies_count"] == 0
        emp_board = client.get(
            f"/api/v1/leaderboard?level=country&month=2026-10&resource_id=electricity"
            f"&metric=intensity_area&cohort_branch_id={employee.branch_ids[0]}"
        )
        assert emp_board.status_code == 403
        assert client.get("/api/v1/leaderboard/methodology").status_code == 403
