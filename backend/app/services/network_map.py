import json
from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from threading import RLock
from uuid import UUID

from app.domain.access import PermissionAction, authorize_role_action
from app.domain.access_scope import build_access_scope
from app.domain.calculations import (
    build_consumption_report,
    format_decimal_up_to_6,
    format_money_str,
    parse_month_ym,
)
from app.domain.clock import resolve_timezone
from app.domain.common import (
    ForbiddenError,
    NotFoundError,
    RoleCode,
    TaskStatus,
    ValidationDomainError,
)
from app.domain.improvement_finance import month_at
from app.domain.service_costs import WORK_SERVICES_ID
from app.schemas.network_map import (
    CoordinateImport,
    MapCoordinate,
    MapNode,
    MapResourceUsage,
    MapResponse,
    MapUsage,
)
from app.services.recommendations import ANOMALY_THRESHOLD_PCT, MIN_PEERS, compute_peer_baselines
from app.storage.boiler_telemetry import BoilerTelemetryStore

STATUSES = ("normal", "warning", "critical", "unknown")
CRITICAL_DEVIATION_PCT = Decimal("50")


def consumption_severity(row, baseline):
    if (
        row.is_estimated
        or row.quantity is None
        or baseline is None
        or baseline.expected is None
        or baseline.expected <= 0
        or baseline.deviation_pct is None
        or baseline.peer_count < MIN_PEERS
        or baseline.reason is not None
        or baseline.wider_area_band
    ):
        return "unknown"
    if baseline.deviation_pct >= CRITICAL_DEVIATION_PCT:
        return "critical"
    return "warning" if baseline.deviation_pct > ANOMALY_THRESHOLD_PCT else "normal"


@lru_cache(maxsize=1)
def location_coordinates():
    return json.loads((Path(__file__).parents[1] / "seed/map_locations.json").read_text("utf-8"))


def location_name(value):
    return value.casefold().replace("ё", "е").removeprefix("г. ").strip()


@lru_cache(maxsize=4096)
def local_reading_month(measured_at, timezone):
    return measured_at.astimezone(resolve_timezone(timezone)).strftime("%Y-%m")


def map_scope(auth):
    snapshot = auth.snapshot
    user = next(
        (u for u in snapshot.users if u.id == auth.user.id and u.active and u.archived_at is None),
        None,
    )
    if user is None:
        raise NotFoundError("NOT_FOUND", "Учётная запись недоступна.")
    scope = build_access_scope(user, snapshot)
    authorize_role_action(scope, PermissionAction.BRANCH_READ)
    return scope


def node_counts(rows):
    counts = Counter(row.status for row in rows)
    return {state: counts[state] for state in STATUSES}


def node_status(counts):
    return next(
        (state for state in ("critical", "warning", "unknown", "normal") if counts[state]),
        "unknown",
    )


def node_bounds(rows):
    points = [r.coordinate for r in rows if r.coordinate is not None]
    if not points:
        return []
    longitudes = [p.longitude + 360 if p.longitude < 0 else p.longitude for p in points]
    return [
        [min(p.latitude for p in points), min(longitudes)],
        [max(p.latitude for p in points), max(longitudes)],
    ]


def summarize_usage(branch_summaries, visible_ids, resource_types):
    quantities: defaultdict[UUID, Decimal] = defaultdict(Decimal)
    missing_quantities = set()
    known_total = Decimal("0.00")
    complete = expected = 0
    for summary in branch_summaries:
        if summary.branch_id not in visible_ids:
            continue
        known_total += summary.known_total_rub
        complete += summary.complete_count
        expected += summary.expected_count
        for row in summary.items:
            if row.quantity is None:
                missing_quantities.add(row.resource_type_id)
            else:
                quantities[row.resource_type_id] += row.quantity
    return MapUsage(
        known_cost_rub=format_money_str(known_total) if complete else None,
        partial_cost=0 < complete < expected,
        resources=[
            MapResourceUsage(
                resource_id=resource.id,
                name=resource.name,
                unit=resource.unit,
                quantity=format_decimal_up_to_6(quantities[resource.id]),
                partial=resource.id in missing_quantities,
            )
            for resource in resource_types if resource.id in quantities
        ],
    )


class NetworkMapService:
    def __init__(self, uow, data_dir: Path, telemetry_path=None, demo_enabled=True, mode="demo",
                 telemetry_store=None):
        self.uow = uow
        self.coordinate_path = data_dir / "branch-coordinates.json"
        self.cache = {}
        self.lock = RLock()
        self.telemetry_path = telemetry_path or data_dir / "demo-state.telemetry.sqlite3"
        self.demo_enabled = demo_enabled
        self.monitoring_mode = mode
        self.telemetry_store = telemetry_store or BoilerTelemetryStore(self.telemetry_path)

    def default_month(self, auth, now):
        scope = map_scope(auth)
        timezones = {
            b.id: b.timezone for b in auth.snapshot.branches if scope.allows_branch_id(b.id)
        }
        meters = {
            m.id: timezones[m.branch_id] for m in auth.snapshot.meters if m.branch_id in timezones
        }
        current_month = now.strftime("%Y-%m")
        months = [
            r.month
            for r in auth.snapshot.monthly_receipts
            if r.branch_id in timezones and r.archived_at is None and r.month < current_month
        ]
        latest_reading_month = ""
        cutoff = None
        for reading in auth.snapshot.meter_readings:
            if reading.archived_at is not None or reading.measured_at > now:
                continue
            if cutoff is not None and reading.measured_at < cutoff:
                continue
            timezone = meters.get(reading.meter_id)
            if timezone is None:
                continue
            reading_month = local_reading_month(reading.measured_at, timezone)
            if reading_month > latest_reading_month:
                latest_reading_month = reading_month
                # The next local month cannot start before this UTC day.
                year, month = parse_month_ym(reading_month)
                cutoff = datetime(year, month, monthrange(year, month)[1], tzinfo=UTC)
        if latest_reading_month:
            months.append(month_at(latest_reading_month, -1))
        return max(months, default=month_at(current_month, -1))

    def branches(self, auth, month, now):
        parse_month_ym(month)
        if month > now.strftime("%Y-%m"):
            raise ValidationDomainError("PERIOD_NOT_CLOSED", "Выберите закрытый месяц.")
        scope = map_scope(auth)
        stamp = self.coordinate_path.stat().st_mtime_ns if self.coordinate_path.exists() else 0
        key = (
            auth.snapshot.revision,
            auth.user.id,
            tuple(sorted(scope.allowed_branch_ids)),
            month,
            int(now.timestamp()) // 30,
            stamp,
            self.telemetry_path.stat().st_mtime_ns if self.telemetry_path.is_file() else 0,
        )
        with self.lock:
            if key in self.cache:
                return scope, self.cache[key]
            result = self.build_branches(auth, scope, month, now)
            if len(self.cache) >= 8:
                self.cache.clear()
            self.cache[key] = result
            return scope, result

    def build_branches(self, auth, scope, month, now):
        snapshot = auth.snapshot
        branches = [
            b for b in snapshot.branches if b.archived_at is None and scope.allows_branch_id(b.id)
        ]
        ids = {b.id for b in branches}
        live = defaultdict(list)
        with self.telemetry_store.connection() as db:
            if db is not None:
                rows = self.telemetry_store.incident_rows(
                    db, "WHERE i.recovered IS NULL"
                )
                for incident in rows:
                    if UUID(incident["branch_id"]) not in ids:
                        continue
                    if incident["simulated"] and not self.demo_enabled:
                        continue
                    if (incident["rule"].startswith("monitor:")
                            and bool(incident["simulated"]) != (self.monitoring_mode == "demo")):
                        continue
                    live[UUID(incident["branch_id"])].append(incident)
        settlements = {s.id: s for s in snapshot.settlements}
        regions = {r.id: r for r in snapshot.regions}
        networks = {n.id: n for n in snapshot.networks}
        coordinates = (
            CoordinateImport.model_validate_json(self.coordinate_path.read_bytes()).branches
            if self.coordinate_path.exists()
            else {}
        )
        report = build_consumption_report(snapshot, scope, month=month)
        peer_scope = scope
        if scope.role_code == RoleCode.EMPLOYEE:
            own_branch = next(
                (branch for branch in branches if branch.id == scope.primary_branch_id), None
            )
            if own_branch and own_branch.network_id is not None:
                peer_scope = replace(
                    scope,
                    allowed_branch_ids=frozenset(
                        branch.id
                        for branch in snapshot.branches
                        if branch.network_id == own_branch.network_id and branch.archived_at is None
                    ),
                )
        peer_report = (
            report
            if peer_scope == scope
            else build_consumption_report(snapshot, peer_scope, month=month)
        )
        baselines = compute_peer_baselines(list(peer_report.rows), snapshot)
        consumption = {r.branch_id: r for r in report.rows if r.analytic_kind.value == "heat"}
        by_branch = defaultdict(list)
        for row in report.rows:
            if row.resource_type_id == WORK_SERVICES_ID:
                continue
            by_branch[row.branch_id].append(
                (row, baselines.get((row.branch_id, row.resource_type_id)))
            )
        active = defaultdict(list)
        for request in snapshot.service_requests:
            if request.branch_id not in ids or request.archived_at is not None:
                continue
            if (
                scope.role_code == RoleCode.ENGINEER
                and request.author_id != scope.user_id
                and str(request.data.get("assigned_user_id")) != str(scope.user_id)
            ):
                continue
            if (
                request.data.get("status") != "rejected"
                and request.data.get("work_status") != "completed"
            ):
                active[request.branch_id].append(request)
        overdue = {
            t.branch_id
            for t in snapshot.maintenance_tasks
            if t.branch_id in ids
            and t.archived_at is None
            and t.status in (TaskStatus.PLANNED, TaskStatus.IN_PROGRESS)
            and t.due_at < now
            and (scope.role_code != RoleCode.ENGINEER or t.assigned_user_id == scope.user_id)
        }
        result = []
        for branch in branches:
            settlement = settlements[branch.settlement_id]
            region = regions[settlement.region_id]
            requests = active[branch.id]
            point = coordinates.get(branch.id)
            if point is None:
                catalog = location_coordinates()
                raw = catalog["by_code"].get(settlement.code)
                if raw is None:
                    raw = catalog["by_name"].get(
                        location_name(region.name) + "|" + location_name(settlement.name)
                    )
                if raw is not None:
                    point = MapCoordinate.model_validate(raw)
            row = consumption.get(branch.id)
            baseline = baselines.get((branch.id, row.resource_type_id)) if row else None
            observations = by_branch[branch.id]
            heat_scored = row is not None and consumption_severity(row, baseline) != "unknown"
            if heat_scored:
                ranking_reason = None
            elif row is not None and row.is_estimated:
                ranking_reason = "Для рейтинга нужны фактические показания тепла"
            elif row is None or row.quantity is None:
                ranking_reason = "Нет показаний тепла за выбранный месяц"
            else:
                ranking_reason = {
                    "zero_area": "Укажите площадь ОПС для рейтинга тепла",
                    "missing_cohort_factors": "Для рейтинга нужны паспорт ОПС и климатическая зона",
                    "non_positive_expected": "Медианный удельный расход тепла равен нулю",
                }.get(
                    baseline.reason if baseline else None,
                    "Для рейтинга тепла нужно минимум пять сопоставимых ОПС с данными",
                )
            actual_count = sum(
                r.quantity is not None and not r.is_estimated for r, _ in observations
            )
            assessed_count = sum(consumption_severity(r, b) != "unknown" for r, b in observations)
            anomalies = [
                r.resource_name
                for r, reference in observations
                if consumption_severity(r, reference) == "warning"
            ]
            severe = [
                f"{r.resource_name} (+{reference.deviation_pct:.1f}% к ориентиру)"
                for r, reference in observations
                if consumption_severity(r, reference) == "critical"
            ]
            problems = []
            if branch.id in overdue:
                problems.append("Просрочена назначенная работа")
            if any(r.data.get("priority") == "emergency" for r in requests):
                problems.append("Активная аварийная заявка")
            if severe:
                problems.append("Критический перерасход: " + ", ".join(severe))
            problems.extend("Оборудование: " + r["title"] for r in live[branch.id]
                            if r["severity"] == "critical")
            state = "critical" if problems else "unknown"
            if state != "critical":
                if any(r["severity"] == "warning" for r in live[branch.id]):
                    state = "warning"
                    problems.extend("Оборудование: " + r["title"] for r in live[branch.id]
                                    if r["severity"] == "warning")
                elif anomalies:
                    state = "warning"
                    problems.append("Расход выше ориентира: " + ", ".join(anomalies))
                elif requests:
                    state = "warning"
                    problems.append("Есть активная заявка")
                elif observations and all(
                    consumption_severity(r, b) == "normal" for r, b in observations
                ):
                    state = "normal"
            node = MapNode(
                id=branch.id,
                kind="branch",
                name=branch.postal_code,
                region_id=region.id,
                region_name=region.name,
                settlement_id=settlement.id,
                settlement_name=settlement.name,
                network_id=branch.network_id,
                network_name=networks[branch.network_id].name
                if branch.network_id in networks
                else "",
                address=branch.address,
                coordinate=point,
                status=state,
                branch_count=1,
                active_requests=len(requests),
                request_ids=[r.id for r in requests],
                problems=problems,
                score=str(100 * row.quantity / baseline.expected) if heat_scored else None,
                scored_count=int(heat_scored),
                ranking_reason=ranking_reason,
                assessment_note=(
                    f"Фактические данные: {actual_count} из {len(observations)} ресурсов. "
                    if actual_count
                    else "За выбранный месяц нет фактических показаний. "
                ) + f"Сопоставимая оценка: {assessed_count} из {len(observations)} ресурсов.",
            )
            fact = row.quantity if row and not row.is_estimated else None
            expected = baseline.expected if baseline else None
            result.append((node, fact, expected))
        return result, report.branch_summaries if scope.role_code != RoleCode.ENGINEER else ()

    def view(
        self,
        auth,
        month,
        now,
        region_id=None,
        settlement_id=None,
        branch_id=None,
        network_id=None,
        status=None,
        active_only=False,
        direction="leaders",
        mode="geography",
        q="",
        force_branches=False,
        include_ranking=True,
    ):
        month = month or self.default_month(auth, now)
        scope, (source, branch_summaries) = self.branches(auth, month, now)
        if mode == "networks" and scope.role_code != RoleCode.NETWORK_OWNER:
            raise ForbiddenError("FORBIDDEN", "Рейтинг сетей доступен владельцу.")
        all_nodes = [item[0] for item in source]
        for value, field in (
            (region_id, "region_id"),
            (settlement_id, "settlement_id"),
            (branch_id, "id"),
            (network_id, "network_id"),
        ):
            if value is not None and not any(getattr(n, field) == value for n in all_nodes):
                raise NotFoundError("NOT_FOUND", "Объект не найден или недоступен.")
        if (
            settlement_id
            and region_id
            and not any(
                n.settlement_id == settlement_id and n.region_id == region_id for n in all_nodes
            )
        ):
            raise ValidationDomainError(
                "GEOGRAPHY_MISMATCH", "Населённый пункт не относится к региону."
            )
        filtered = [
            (n, fact, expected)
            for n, fact, expected in source
            if (region_id is None or n.region_id == region_id)
            and (settlement_id is None or n.settlement_id == settlement_id)
            and (network_id is None or n.network_id == network_id)
            and (status is None or n.status == status)
            and (not active_only or n.active_requests > 0)
        ]
        networks = self.aggregate(filtered, "network")
        kind = (
            "network"
            if mode == "networks"
            else "branch"
            if force_branches or settlement_id or scope.role_code != RoleCode.NETWORK_OWNER
            else "settlement"
            if region_id
            else "region"
        )
        nodes = (
            [n.model_copy(deep=True) for n, _, _ in filtered]
            if kind == "branch"
            else self.aggregate(filtered, kind)
        )
        if (
            include_ranking
            and kind == "branch"
            and nodes
            and scope.role_code == RoleCode.NETWORK_OWNER
        ):
            ranked = sorted(
                (node for node in nodes if node.score is not None),
                key=lambda node: (Decimal(node.score), node.name, str(node.id)),
            )
            for position, node in enumerate(ranked, 1):
                node.rank = position
        if q:
            query = q.casefold().replace("ё", "е")
            nodes = [
                n for n in nodes if query in f"{n.name} {n.address}".casefold().replace("ё", "е")
            ]
        nodes.sort(
            key=lambda n: (
                n.rank is None,
                (-(Decimal(n.score or 0)) if direction == "attention" else Decimal(n.score or 0))
                if include_ranking
                else Decimal(0),
                n.name,
                str(n.id),
            )
        )
        visible = [n for n, _, _ in filtered]
        selected = next((n for n in visible if n.id == branch_id), None)
        if selected:
            selected = next((n for n in nodes if n.id == branch_id), selected)
        usage = (
            summarize_usage(
                branch_summaries, {node.id for node in visible}, auth.snapshot.resource_types
            )
            if not force_branches and scope.role_code != RoleCode.ENGINEER else None
        )
        issues = sorted(
            (node for node in visible if node.problems),
            key=lambda node: (node.status != "critical", node.name, node.id),
        )[:3] if not force_branches else []
        return MapResponse(
            nodes=nodes,
            networks=networks,
            selected=selected,
            branch_count=len(visible),
            counts=node_counts(visible),
            missing_coordinates=sum(n.coordinate is None for n in visible),
            month=month,
            revision=auth.snapshot.revision,
            is_demo=auth.snapshot.is_demo,
            usage=usage,
            issues=issues,
            ranking_note=(
                "Территории и сети: 100 × сумма факта / сумма ориентиров, "
                "минимум 5 оценённых ОПС (heat_leaderboard). "
                "Отделения: 100 × фактический расход тепла / ориентир своей сопоставимой группы. "
                "Меньше — лучше; 100% соответствует ориентиру. "
                "Места рассчитываются заново в выбранной области после фильтров. "
                "Отделения без достоверного ориентира не входят в топ. "
                "Рейтинг по удельному потреблению доступен в разделе «Рейтинг»."
            ),
            status_note=(
                f"Красный цвет означает фактический перерасход от {CRITICAL_DEVIATION_PCT}% "
                "к ориентиру, аварийную заявку или просроченную работу. "
                f"Жёлтый означает перерасход свыше {ANOMALY_THRESHOLD_PCT}% "
                f"и менее {CRITICAL_DEVIATION_PCT}% либо активную заявку. "
                "Зелёный означает, что факты сопоставимы и проблем не выявлено. "
                "Серый означает, что для оценки не хватает данных. "
                "Для каждого ресурса и месяца берём медиану удельного расхода "
                "минимум пяти других сопоставимых ОПС. Учитываем тип ОПС, климат, "
                "отопление, площадь и часы работы. Для воды расход делится на посещаемость, "
                "для остальных ресурсов на площадь. Для оценки перерасхода нужны "
                "фактические показания. Заявки и сроки работ проверяются отдельно."
            ),
            bounds=node_bounds(visible),
        )

    def aggregate(self, source, kind):
        grouped = defaultdict(list)
        for item in source:
            node = item[0]
            key = (
                node.region_id
                if kind == "region"
                else node.settlement_id
                if kind == "settlement"
                else node.network_id
            )
            if key is not None:
                grouped[key].append(item)
        result = []
        for identifier, values in grouped.items():
            children = [v[0] for v in values]
            first = children[0]
            counts = node_counts(children)
            bounds = node_bounds(children)
            coordinate = (
                MapCoordinate(
                    latitude=sum(p[0] for p in bounds) / 2,
                    longitude=((sum(p[1] for p in bounds) / 2 + 180) % 360) - 180,
                    precision="city_centroid",
                    source="Центр доступных координат группы",
                )
                if bounds
                else None
            )
            valid = [
                (fact, expected)
                for _, fact, expected in values
                if fact is not None and expected is not None and expected > 0
            ]
            score = (
                str(100 * sum(v[0] for v in valid) / sum(v[1] for v in valid))
                if len(valid) >= 5
                else None
            )
            result.append(
                MapNode(
                    id=identifier,
                    kind=kind,
                    name=first.region_name
                    if kind == "region"
                    else first.settlement_name
                    if kind == "settlement"
                    else first.network_name,
                    region_id=first.region_id if kind != "network" else None,
                    region_name=first.region_name if kind != "network" else "",
                    coordinate=coordinate,
                    bounds=bounds,
                    status=node_status(counts),
                    counts=counts,
                    branch_count=len(children),
                    active_requests=sum(n.active_requests for n in children),
                    score=score,
                    scored_count=len(valid),
                    ranking_reason=None if score else "Менее 5 оценённых ОПС",
                )
            )
        ranked = sorted(
            (n for n in result if n.score is not None), key=lambda n: (Decimal(n.score), str(n.id))
        )
        prior = None
        for index, node in enumerate(ranked, 1):
            node.rank = prior.rank if prior and node.score == prior.score else index
            prior = node
        return result

    def search(self, auth, month, now, q, status=None, active_only=False, network_id=None):
        _, (source, _) = self.branches(auth, month, now)
        source = [
            (n, f, e)
            for n, f, e in source
            if (status is None or n.status == status)
            and (not active_only or n.active_requests)
            and (network_id is None or n.network_id == network_id)
        ]
        branches = [n for n, _, _ in source]
        nodes = []
        if auth.user.role_code == RoleCode.NETWORK_OWNER:
            nodes = (
                self.aggregate(source, "region")
                + self.aggregate(source, "settlement")
                + self.aggregate(source, "network")
            )
        nodes += branches
        query = q.casefold().replace("ё", "е")
        return [
            n
            for n in nodes
            if query
            in " ".join((n.name, n.address, n.region_name, n.settlement_name, n.network_name))
            .casefold()
            .replace("ё", "е")
        ][:40]

    def top(self, auth, month, now, **filters):
        if auth.user.role_code != RoleCode.NETWORK_OWNER:
            raise ForbiddenError("FORBIDDEN", "Рейтинг доступен владельцу сети.")
        result = self.view(auth, month, now, force_branches=True, **filters)
        return [node for node in result.nodes if node.rank is not None and node.score is not None][
            :5
        ]
