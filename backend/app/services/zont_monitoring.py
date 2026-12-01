import json
from dataclasses import replace
from datetime import UTC, timedelta
from uuid import UUID, uuid5

from app.domain.access import authorize_branch_access
from app.domain.access_scope import build_access_scope
from app.domain.clock import resolve_timezone
from app.domain.common import (
    ConflictError,
    EquipmentRecord,
    ForbiddenError,
    NotFoundError,
    RoleCode,
    freeze_mapping,
    thaw_value,
)
from app.domain.monitoring_analysis import analyze_readings, daily_consumption, observation_from_row
from app.schemas.service_requests import RequestCommandDTO, RequestCreateDTO, RequestData
from app.schemas.telemetry import GatewayRegistration
from app.schemas.zont import (
    ConnectionCheck,
    FindingDetail,
    MonitorChartPoint,
    MonitorDeviceView,
    MonitorHistory,
    MonitorOverview,
    MonitorRules,
    MonitorRun,
)
from app.services.service_requests import ServiceRequestsService
from app.services.zont_provider import DemoProvider, ZontError, ZontProvider
from app.storage.boiler_telemetry import when
from app.storage.postgres_telemetry import telemetry_store


class MonitoringService:
    def __init__(self, settings, uow, clock, provider=None):
        self.settings, self.uow, self.clock = settings, uow, clock
        self.store = telemetry_store(settings)
        self.store.initialize()
        self.real = provider or ZontProvider(settings)
        self.demo = DemoProvider()

    @property
    def demo_enabled(self):
        return self.settings.demo_mode and self.settings.zont_mode == "demo"

    def scope(self, auth, snapshot=None):
        snapshot = snapshot or self.uow.read_snapshot()
        user = next(
            (
                u
                for u in snapshot.users
                if u.id == auth.user.id and u.active and u.archived_at is None
            ),
            None,
        )
        if user is None:
            raise ForbiddenError("FORBIDDEN", "Учётная запись недоступна.")
        return build_access_scope(user, snapshot)

    def visible(self, auth):
        snapshot = self.uow.read_snapshot()
        scope = self.scope(auth, snapshot)
        assets = {
            str(e.id)
            for e in snapshot.equipment
            if e.archived_at is None and scope.allows_branch_id(e.branch_id)
        }
        branches = {
            str(b.id)
            for b in snapshot.branches
            if b.archived_at is None and scope.allows_branch_id(b.id)
        }
        with self.store.connection() as db:
            devices = [
                d
                for d in self.store.devices(db)
                if d["equipment_id"] in assets
                and d["branch_id"] in branches
                and self.source_enabled(d, snapshot)
            ]
        return snapshot, scope, devices

    def source_enabled(self, device, snapshot=None):
        if device["source"] == "zont" and snapshot is not None:
            branch = next((b for b in snapshot.branches if str(b.id) == device["branch_id"]), None)
            if branch is None or str(branch.network_id) != self.settings.zont_network_id:
                return False
        return (
            device["source"] == "zont"
            if self.settings.zont_mode == "real"
            else (self.demo_enabled and device["source"] == "demo")
        )

    def require_writer(self, auth):
        scope = self.scope(auth)
        if scope.role_code not in {RoleCode.ENGINEER, RoleCode.NETWORK_OWNER}:
            raise ForbiddenError("FORBIDDEN", "Управление мониторингом недоступно.")
        return scope

    def require_account_owner(self, auth):
        scope = self.require_writer(auth)
        if (
            scope.role_code != RoleCode.NETWORK_OWNER
            or not self.settings.zont_network_id
            or str(scope.network_id) != self.settings.zont_network_id
        ):
            raise ForbiddenError("FORBIDDEN", "Аккаунт ZONT не подключён к вашей сети.")
        return scope

    def connection_check(self, auth):
        self.require_account_owner(auth)
        try:
            rows = self.real.devices()
            return ConnectionCheck(
                connected=True,
                devices=[self.real.describe(r) for r in rows],
                message="Соединение с ZONT установлено. Доступ только для чтения.",
            )
        except ZontError as exc:
            return ConnectionCheck(connected=False, devices=[], message=exc.code)

    def bind(self, auth, payload):
        scope = self.require_account_owner(auth)
        snapshot = self.uow.read_snapshot()
        authorize_branch_access(scope, payload.branch_id)
        equipment = next(
            (
                e
                for e in snapshot.equipment
                if e.id == payload.equipment_id
                and e.branch_id == payload.branch_id
                and e.archived_at is None
            ),
            None,
        )
        if equipment is None:
            raise NotFoundError("NOT_FOUND", "Оборудование недоступно.")
        remote = next(
            (r for r in self.real.devices() if self.real.describe(r).id == payload.remote_id), None
        )
        if remote is None:
            raise NotFoundError("NOT_FOUND", "Устройство отсутствует в подключённом аккаунте.")
        with self.store.connection() as db:
            prior = db.execute(
                "SELECT device_id FROM monitor_devices WHERE source='zont' AND remote_id=?",
                (str(payload.remote_id),),
            ).fetchone()
            if prior and db.execute(
                "SELECT equipment_id FROM devices WHERE id=?", (prior["device_id"],)
            ).fetchone()["equipment_id"] != str(payload.equipment_id):
                raise ConflictError(
                    "DEVICE_ALREADY_BOUND", "Устройство уже связано с другим оборудованием."
                )
            registered = db.execute(
                "SELECT external_id FROM devices WHERE equipment_id=?", (str(payload.equipment_id),)
            ).fetchone()
            if registered and registered["external_id"] != f"zont:{payload.remote_id}":
                raise ConflictError(
                    "DEVICE_ALREADY_BOUND", "Для оборудования уже настроен другой источник."
                )
        device = self.store.register(
            payload.branch_id,
            GatewayRegistration(
                equipment_id=payload.equipment_id,
                external_id=f"zont:{payload.remote_id}",
                interval_seconds=min(3600, self.settings.zont_sync_seconds),
            ),
            self.clock.now(),
        )
        with self.store.connection(write=True) as db:
            db.execute(
                """INSERT INTO monitor_devices(device_id,remote_id,source,rules,capabilities)
                VALUES(?,?,'zont',?,?) ON CONFLICT(device_id) DO UPDATE SET rules=excluded.rules,
                capabilities=excluded.capabilities""",
                (
                    str(device.id),
                    str(payload.remote_id),
                    payload.rules.model_dump_json(),
                    json.dumps(self.real.describe(remote).capabilities),
                ),
            )
        return self.history(auth, device.id, 1).device

    def overview(self, auth):
        snapshot, scope, devices = self.visible(auth)
        with self.store.connection() as db:
            views = [self.device_view(db, row, snapshot) for row in devices]
            ids = {str(d.id) for d in views}
            runs = []
            for row in db.execute(
                "SELECT * FROM monitor_runs ORDER BY started DESC,rowid DESC LIMIT 100"
            ):
                visible_ids = ids.intersection(json.loads(row["device_ids"]))
                if visible_ids:
                    runs.append(
                        MonitorRun(
                            id=row["id"],
                            kind=row["kind"],
                            started_at=when(row["started"]),
                            finished_at=when(row["finished"]),
                            status=row["status"],
                            message=row["message"]
                            if visible_ids == set(json.loads(row["device_ids"]))
                            else "Запуск в доступной области",
                            device_count=len(visible_ids),
                        )
                    )
            critical = sum(v.status == "critical" for v in views)
            stats = {
                "branches": len(
                    {
                        b.id
                        for b in snapshot.branches
                        if b.archived_at is None and scope.allows_branch_id(b.id)
                    }
                ),
                "devices": len(views),
                "normal": sum(v.status == "normal" for v in views),
                "anomalies": sum(v.active_problems for v in views),
                "critical": critical,
                "offline": sum(v.connection == "offline" for v in views),
            }
        return MonitorOverview(
            devices=views,
            statistics=stats,
            runs=runs[:20],
            demo_enabled=self.demo_enabled,
            mode=self.settings.zont_mode,
            sync_seconds=self.settings.zont_sync_seconds,
            analysis_seconds=self.settings.zont_analysis_seconds,
        )

    def device_view(self, db, device, snapshot):
        branch = next(b for b in snapshot.branches if str(b.id) == device["branch_id"])
        asset = next(e for e in snapshot.equipment if str(e.id) == device["equipment_id"])
        town = next(s for s in snapshot.settlements if s.id == branch.settlement_id)
        region = next(r for r in snapshot.regions if r.id == town.region_id)
        kind = next(t for t in snapshot.equipment_types if t.id == asset.equipment_type_id)
        rows = db.execute(
            """SELECT r.* FROM monitor_readings r JOIN (
            SELECT metric,channel,MAX(at) AS at FROM monitor_readings WHERE device_id=?
            GROUP BY metric,channel) last ON r.metric=last.metric AND r.channel=last.channel
            AND r.at=last.at WHERE r.device_id=?""",
            (device["id"], device["id"]),
        ).fetchall()
        current = [observation_from_row(r) for r in rows]
        incidents = db.execute(
            "SELECT severity FROM incidents WHERE device_id=? AND recovered IS NULL",
            (device["id"],),
        ).fetchall()
        now = when(device["demo_now"]) if device["source"] == "demo" else self.clock.now()
        rules = MonitorRules.model_validate_json(device["rules"])
        age = now.timestamp() - (device["latest"] or device["registered"])
        connection = (
            "api_error"
            if device["api_error"]
            else "offline"
            if age > rules.stale_seconds
            else ("connected" if device["latest"] is not None else "unknown")
        )
        severity = {r["severity"] for r in incidents}
        status = (
            "critical"
            if "critical" in severity
            else "warning"
            if incidents
            else ("normal" if connection == "connected" else "unknown")
        )
        return MonitorDeviceView(
            id=device["id"],
            branch_id=branch.id,
            equipment_id=asset.id,
            postal_code=branch.postal_code,
            address=branch.address,
            region=region.name,
            city=town.name,
            name=asset.name,
            equipment_type=kind.name,
            remote_id=device["remote_id"],
            source=device["source"],
            simulated=bool(device["simulated"]),
            capabilities=json.loads(device["capabilities"]),
            connection=connection,
            status=status,
            last_sync=when(device["last_sync"]),
            last_reading=when(device["latest"]),
            last_analysis=when(device["last_analysis"]),
            active_problems=len(incidents),
            current=current,
            rules=rules,
        )

    def history(self, auth, identifier, days):
        snapshot, _, devices = self.visible(auth)
        device = next((d for d in devices if d["id"] == str(identifier)), None)
        if device is None:
            raise NotFoundError("NOT_FOUND", "Устройство не найдено или недоступно.")
        now = when(device["demo_now"]) if device["source"] == "demo" else self.clock.now()
        with self.store.connection() as db:
            rows = db.execute(
                """SELECT * FROM monitor_readings WHERE device_id=? AND at>=?
                AND at<=? ORDER BY at DESC LIMIT 20001""",
                (device["id"], (now - timedelta(days=days)).timestamp(), now.timestamp()),
            ).fetchall()
            details = db.execute(
                """SELECT detail FROM incident_details d JOIN incidents i
                ON i.id=d.incident_id WHERE i.device_id=? AND i.last>=?""",
                (device["id"], (now - timedelta(days=days)).timestamp()),
            ).fetchall()
            return MonitorHistory(
                device=self.device_view(db, device, snapshot),
                readings=[observation_from_row(r) for r in reversed(rows[:20000])],
                analysis=[FindingDetail.model_validate_json(r["detail"]) for r in details],
                chart=self.chart_points(db, device, snapshot, now, days),
                truncated=len(rows) > 20000,
            )

    def chart_points(self, db, device, snapshot, now, days):
        from collections import defaultdict
        from statistics import median

        branch = next(b for b in snapshot.branches if str(b.id) == device["branch_id"])
        rules = MonitorRules.model_validate_json(device["rules"])
        groups = defaultdict(list)
        for row in db.execute(
            "SELECT * FROM monitor_readings WHERE device_id=? AND at>=? ORDER BY at",
            (device["id"], (now - timedelta(days=32)).timestamp()),
        ):
            point = observation_from_row(row)
            groups[(point.metric, point.channel)].append(point)
        chart = []
        cutoff = now - timedelta(days=days)
        for (metric, channel), readings in groups.items():
            if metric == "gas_total":
                totals = daily_consumption(readings, branch.timezone)
                for index, (_, actual, at) in enumerate(totals):
                    if at < cutoff:
                        continue
                    expected = (
                        median(t for _, t, _ in totals[max(0, index - 14) : index])
                        if index >= 3
                        else None
                    )
                    upper = (
                        expected * (1 + rules.warning_pct / 100)
                        if expected and expected > 0
                        else None
                    )
                    chart.append(
                        MonitorChartPoint(
                            at=at,
                            metric=metric,
                            channel=channel,
                            actual=actual,
                            expected=expected,
                            upper=upper,
                            unit="м³/сут",
                            anomaly=upper is not None and actual > upper,
                        )
                    )
            else:
                for point in readings:
                    if point.at < cutoff:
                        continue
                    lower = rules.room_min if metric == "room_c" else None
                    upper = (
                        rules.room_max
                        if metric == "room_c"
                        else rules.supply_max
                        if metric == "supply_c"
                        else None
                    )
                    targets = [
                        p
                        for p in groups.get(("target_c", ""), [])
                        if p.at <= point.at and p.value is not None
                    ]
                    expected = targets[-1].value if metric == "room_c" and targets else None
                    chart.append(
                        MonitorChartPoint(
                            at=point.at,
                            metric=metric,
                            channel=channel,
                            actual=point.value if point.quality == "good" else None,
                            expected=expected,
                            lower=lower,
                            upper=upper,
                            unit=point.unit,
                            anomaly=point.value is not None
                            and (
                                (lower is not None and point.value < lower)
                                or (upper is not None and point.value > upper)
                            ),
                        )
                    )
        return chart

    def incidents(self, auth):
        from app.schemas.telemetry import TelemetryNotices

        snapshot, scope, devices = self.visible(auth)
        ids = {d["id"] for d in devices}
        assets = {e.id: e.name for e in snapshot.equipment if scope.allows_branch_id(e.branch_id)}
        links = {
            UUID(r.data["telemetry_incident_id"]): r.id
            for r in snapshot.service_requests
            if r.archived_at is None
            and r.data.get("telemetry_incident_id")
            and scope.allows_branch_id(r.branch_id)
        }
        with self.store.connection() as db:
            rows = [
                r
                for r in self.store.incident_rows(
                    db, "ORDER BY (i.recovered IS NULL) DESC,i.opened DESC"
                )
                if r["device_id"] in ids
            ]
            return TelemetryNotices(
                items=[
                    self.store._incident(r, scope.user_id, assets, links, db) for r in rows[:100]
                ],
                total=len(rows),
            )

    def run(self, auth=None, kind="sync", selected=None, scheduled=False, lease=None):
        if auth is not None:
            self.require_writer(auth)
            _, _, devices = self.visible(auth)
        else:
            with self.store.connection() as db:
                devices = [d for d in self.store.devices(db) if self.source_enabled(d)]
        if selected is not None:
            devices = [d for d in devices if d["id"] in selected]
        now = self.clock.now()
        if scheduled:
            field = "last_full_analysis" if kind == "analysis" else "last_attempt"
            interval = (
                self.settings.zont_analysis_seconds
                if kind == "analysis"
                else self.settings.zont_sync_seconds
            )
            devices = [
                d for d in devices if d[field] is None or now.timestamp() - d[field] >= interval
            ]
        if not devices:
            return
        if auth is None:
            snapshot = self.uow.read_snapshot()
            assets = {str(e.id) for e in snapshot.equipment if e.archived_at is None}
            branches = {str(b.id) for b in snapshot.branches if b.archived_at is None}
            devices = [d for d in devices if self.source_enabled(d, snapshot)
                       and d["equipment_id"] in assets and d["branch_id"] in branches]
            if not devices:
                return
        run_id = lease or self.store.claim(kind, [d["id"] for d in devices], now)
        if lease:
            with self.store.connection(write=True) as db:
                db.execute(
                    "UPDATE monitor_runs SET device_ids=? WHERE id=?",
                    (json.dumps([d["id"] for d in devices]), lease),
                )
        errors = []
        try:
            remote = None
            if kind == "sync" and any(d["source"] == "zont" for d in devices):
                try:
                    remote = {str(r.get("id", r.get("device_id"))): r for r in self.real.devices()}
                except ZontError as exc:
                    errors.append(exc.code)
                    remote = {}
            for device in devices:
                with self.store.connection(write=True) as db:
                    db.execute(
                        "UPDATE monitor_leases SET until=? WHERE name='monitor'",
                        (self.clock.now().timestamp() + 1800,),
                    )
                logical = when(device["demo_now"]) if device["source"] == "demo" else now
                if kind == "sync":
                    try:
                        since = when(device["latest"]) or logical - timedelta(days=8)
                        if device["source"] == "demo":
                            batch = self.demo.fetch(device, since, logical)
                        else:
                            raw = remote.get(device["remote_id"])
                            if raw is None:
                                raise ZontError(errors[0] if errors else "ZONT_DEVICE_UNAVAILABLE")
                            batch = self.real.fetch_raw(device, since, logical, raw)
                        self.save_batch(device, batch, now, logical)
                    except ZontError as exc:
                        errors.append(exc.code)
                        with self.store.connection(write=True) as db:
                            db.execute(
                                "UPDATE monitor_devices SET api_error=?,last_attempt=? "
                                "WHERE device_id=?",
                                (exc.code, now.timestamp(), device["id"]),
                            )
                self.analyze(device["id"], logical, now)
                if kind == "analysis" and device["source"] == "zont":
                    self.analyze_resources(device, now)
                if kind == "analysis":
                    with self.store.connection(write=True) as db:
                        db.execute(
                            "UPDATE monitor_devices SET last_full_analysis=? WHERE device_id=?",
                            (now.timestamp(), device["id"]),
                        )
            self.publish_incidents({d["id"] for d in devices})
        except Exception:
            self.store.finish(run_id, self.clock.now(), "error", "MONITOR_FAILED")
            raise
        self.store.finish(
            run_id,
            self.clock.now(),
            "error" if errors else "success",
            ", ".join(sorted(set(errors))),
        )

    def save_batch(self, device, batch, now, logical):
        with self.store.connection(write=True) as db:
            latest = device["latest"]
            capabilities = set(json.loads(device["capabilities"]))
            for row in batch.readings:
                if row.at > logical or row.at < logical - timedelta(days=32):
                    continue
                db.execute(
                    "INSERT OR IGNORE INTO monitor_readings VALUES(?,?,?,?,?,?,?)",
                    (
                        device["id"],
                        row.at.timestamp(),
                        row.metric,
                        row.channel,
                        row.value,
                        row.unit,
                        row.quality,
                    ),
                )
                capabilities.add(row.metric)
                latest = max(latest or row.at.timestamp(), row.at.timestamp())
            db.execute("UPDATE devices SET latest=? WHERE id=?", (latest, device["id"]))
            db.execute(
                """UPDATE monitor_devices SET last_sync=?,last_attempt=?,api_error=NULL,
                capabilities=? WHERE device_id=?""",
                (now.timestamp(), now.timestamp(), json.dumps(sorted(capabilities)), device["id"]),
            )
            db.execute(
                "DELETE FROM monitor_readings WHERE device_id=? AND at<?",
                (device["id"], (logical - timedelta(days=100)).timestamp()),
            )

    def analyze(self, identifier, logical, wall_now):
        snapshot = self.uow.read_snapshot()
        with self.store.connection(write=True) as db:
            device = next(d for d in self.store.devices(db) if d["id"] == identifier)
            branch = next(b for b in snapshot.branches if str(b.id) == device["branch_id"])
            readings = [
                observation_from_row(r)
                for r in db.execute(
                    "SELECT * FROM monitor_readings WHERE device_id=? AND at>=? ORDER BY at",
                    (identifier, (logical - timedelta(days=32)).timestamp()),
                )
            ]
            findings, evaluated = analyze_readings(
                readings,
                MonitorRules.model_validate_json(device["rules"]),
                branch.timezone,
                logical,
                device["latest"],
                device["registered"],
                branch.schedule,
            )
            for key, (title, severity, detail) in findings.items():
                self.store.record(
                    db, identifier, key, title, severity, logical.timestamp(), logical.timestamp()
                )
                active = self.store.active_rule(db, identifier, key)
                db.execute("UPDATE incidents SET severity=? WHERE id=?", (severity, active["id"]))
                db.execute(
                    "INSERT OR REPLACE INTO incident_details VALUES(?,?)",
                    (active["id"], detail.model_dump_json()),
                )
            for key in evaluated - findings.keys():
                self.store.recover(db, identifier, key, logical.timestamp())
            db.execute(
                "UPDATE monitor_devices SET last_analysis=? WHERE device_id=?",
                (wall_now.timestamp(), identifier),
            )

    def publish_incidents(self, identifiers):
        with self.store.connection() as db:
            incidents = [
                dict(r)
                for r in db.execute("""SELECT i.*,d.branch_id,d.equipment_id,d.simulated,
                detail.detail FROM incidents i JOIN devices d ON d.id=i.device_id
                JOIN monitor_devices m ON m.device_id=d.id LEFT JOIN incident_details detail
                ON detail.incident_id=i.id WHERE i.recovered IS NULL AND i.severity='critical'""")
            ]
        for incident in incidents:
            if incident["device_id"] not in identifiers:
                continue
            with self.uow.transaction() as tx:
                snapshot = tx.snapshot()
                branch = next(
                    (
                        b
                        for b in snapshot.branches
                        if str(b.id) == incident["branch_id"] and b.archived_at is None
                    ),
                    None,
                )
                if branch is None:
                    continue
                owner = next(
                    (
                        u
                        for u in snapshot.users
                        if u.role_code == RoleCode.NETWORK_OWNER
                        and u.network_id == branch.network_id
                        and u.active
                        and u.archived_at is None
                    ),
                    None,
                )
                if owner is None:
                    continue
                scope = build_access_scope(owner, snapshot)
                identifier = uuid5(UUID(incident["id"]), "service-request")
                if any(r.id == identifier for r in snapshot.service_requests):
                    continue
                detail = (
                    FindingDetail.model_validate_json(incident["detail"])
                    if incident["detail"]
                    else None
                )
                text = f"ОПС {branch.postal_code}, {branch.address}. {incident['title']}."
                if detail:
                    text += (
                        f" Факт: {detail.actual} {detail.unit}; ожидание: {detail.expected}; "
                        f"границы: {detail.lower}…{detail.upper}. "
                        f"{detail.possible_cause} {detail.recommendation}"
                    )
                payload = RequestCreateDTO(
                    branch_id=branch.id,
                    equipment_id=incident["equipment_id"],
                    title=("[Демо] " if incident["simulated"] else "") + incident["title"],
                    description=text,
                    priority="emergency",
                    urgency_reason=incident["title"],
                )
                record = ServiceRequestsService.create_in_tx(
                    tx,
                    snapshot,
                    scope,
                    payload,
                    self.clock.now(),
                    record_id=identifier,
                    incident_id=UUID(incident["id"]),
                )
                data = dict(thaw_value(record.data))
                data["monitoring_simulated"] = bool(incident["simulated"])
                data = RequestData.model_validate(data)
                engineer = next(
                    (
                        u
                        for u in snapshot.users
                        if u.role_code == RoleCode.ENGINEER
                        and u.network_id == branch.network_id
                        and branch.id in u.branch_ids
                        and u.active
                        and u.archived_at is None
                    ),
                    None,
                )
                maintenance = next(
                    (m for m in snapshot.maintenance_types if m.active and m.archived_at is None),
                    None,
                )
                required = any(
                    f.required and f.archived_at is None and f.entity_type.value == "task"
                    for f in snapshot.custom_field_definitions
                )
                if engineer and maintenance and not required:
                    ServiceRequestsService(self.uow).accept(
                        tx,
                        snapshot,
                        scope,
                        record,
                        data,
                        RequestCommandDTO(
                            action="accept",
                            assigned_user_id=engineer.id,
                            maintenance_type_id=maintenance.id,
                            due_at=(self.clock.now() + timedelta(days=1)).isoformat(),
                        ),
                        self.clock.now(),
                    )
                    data = ServiceRequestsService.event(
                        data,
                        snapshot,
                        scope,
                        branch.id,
                        owner.id,
                        "Критический сигнал: работа назначена автоматически",
                        self.clock.now(),
                        engineer.id,
                    )
                tx.service_requests.update(
                    replace(record, data=freeze_mapping(data.model_dump(mode="json"))),
                    scope,
                    expected_version=record.version,
                )
                tx.commit()

    def demo_command(self, auth, command):
        if not self.demo_enabled or not self.uow.read_snapshot().is_demo:
            raise ForbiddenError("DEMO_DISABLED", "Демонстрационные API отключены.")
        scope = self.require_writer(auth)
        snapshot = self.uow.read_snapshot()
        branch = next(
            (
                b
                for b in snapshot.branches
                if b.archived_at is None
                and scope.allows_branch_id(b.id)
                and b.created_by_user_id is None
                and (command.branch_id is None or b.id == command.branch_id)
            ),
            None,
        )
        if branch is None:
            raise NotFoundError("NOT_FOUND", "Демонстрационное ОПС недоступно.")
        lease = self.store.claim("demo", [], self.clock.now())
        try:
            return self.apply_demo(auth, command, branch, scope, snapshot, lease)
        except Exception:
            self.store.finish(lease, self.clock.now(), "error", "DEMO_FAILED")
            raise

    def apply_demo(self, auth, command, branch, scope, snapshot, lease):
        identifiers = self.ensure_demo(branch, scope, snapshot)
        with self.store.connection(write=True) as db:
            for device in [d for d in self.store.devices(db) if d["id"] in identifiers]:
                logical = when(device["demo_now"])
                if command.scenario == "gas":
                    start = logical.astimezone(resolve_timezone(branch.timezone)).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    )
                    end = start + timedelta(days=1)
                    logical = end.astimezone(UTC)
                    db.execute(
                        "UPDATE monitor_devices SET gas_start=?,gas_end=? WHERE device_id=?",
                        (start.timestamp(), end.timestamp(), device["id"]),
                    )
                elif command.scenario == "offline":
                    logical += timedelta(hours=3)
                else:
                    logical += (
                        timedelta(days=1)
                        if command.scenario in {"restore", "reset", "normal"}
                        else timedelta(hours=1)
                    )
                db.execute(
                    "UPDATE monitor_devices SET scenario=?,demo_now=? WHERE device_id=?",
                    (command.scenario, logical.timestamp(), device["id"]),
                )
                if command.scenario == "reset":
                    self.reset_demo(db, device, logical)
        self.run(auth, selected=set(identifiers), lease=lease)
        if command.scenario == "reset":
            self.archive_demo_work(scope, identifiers)
        return self.overview(auth)

    def archive_demo_work(self, scope, identifiers):
        with self.store.connection() as db:
            asset_ids = {
                UUID(d["equipment_id"])
                for d in self.store.devices(db)
                if d["id"] in identifiers and d["simulated"]
            }
        with self.uow.transaction() as tx:
            snapshot = tx.snapshot()
            changed = False
            for record in snapshot.service_requests:
                if (
                    record.archived_at is None
                    and record.equipment_id in asset_ids
                    and record.data.get("monitoring_simulated")
                    and scope.allows_branch_id(record.branch_id)
                ):
                    tx.service_requests.archive(
                        record.id,
                        scope,
                        expected_version=record.version,
                        archived_at=self.clock.now(),
                    )
                    task_id = record.data.get("task_id")
                    task = next(
                        (
                            t
                            for t in snapshot.maintenance_tasks
                            if str(t.id) == str(task_id) and t.archived_at is None
                        ),
                        None,
                    )
                    if task:
                        tx.maintenance_tasks.archive(
                            task.id,
                            scope,
                            expected_version=task.version,
                            archived_at=self.clock.now(),
                        )
                    changed = True
            if changed:
                tx.commit()

    def analyze_resources(self, device, now):
        from app.domain.calculations import build_consumption_report
        from app.domain.improvement_finance import month_at
        from app.services.recommendations import compute_peer_baselines

        snapshot = self.uow.read_snapshot()
        with self.store.connection() as db:
            first = min(
                d["id"]
                for d in self.store.devices(db)
                if d["branch_id"] == device["branch_id"] and d["source"] == "zont"
            )
        if device["id"] != first:
            return
        branch = next(b for b in snapshot.branches if str(b.id) == device["branch_id"])
        owner = next(
            (
                u
                for u in snapshot.users
                if u.role_code == RoleCode.NETWORK_OWNER
                and u.network_id == branch.network_id
                and u.active
                and u.archived_at is None
            ),
            None,
        )
        if owner is None:
            return
        month = month_at(now.astimezone(resolve_timezone(branch.timezone)).strftime("%Y-%m"), -1)
        scope = build_access_scope(owner, snapshot)
        report = build_consumption_report(snapshot, scope, month=month)
        baselines = compute_peer_baselines(list(report.rows), snapshot)
        rules = MonitorRules.model_validate_json(device["rules"])
        with self.store.connection(write=True) as db:
            for row in report.rows:
                if row.branch_id != branch.id or row.is_estimated or row.quantity is None:
                    continue
                baseline = baselines.get((row.branch_id, row.resource_type_id))
                if (
                    baseline is None
                    or baseline.expected is None
                    or baseline.expected <= 0
                    or baseline.reason
                    or baseline.deviation_pct is None
                    or baseline.peer_count < 5
                    or baseline.wider_area_band
                ):
                    continue
                key = f"monitor:resource:{row.resource_type_id}:{month}"
                deviation = float(baseline.deviation_pct)
                if deviation <= rules.warning_pct:
                    self.store.recover(db, device["id"], key, now.timestamp())
                    continue
                title = f"{row.resource_name}: расход выше ориентира за {month}"
                severity = "critical" if deviation > rules.critical_pct else "warning"
                self.store.record(
                    db, device["id"], key, title, severity, now.timestamp(), now.timestamp()
                )
                active = self.store.active_rule(db, device["id"], key)
                detail = FindingDetail(
                    metric=row.analytic_kind.value,
                    actual=float(row.quantity),
                    expected=float(baseline.expected),
                    deviation_pct=deviation,
                    unit=row.unit.value,
                    possible_cause=("Возможно изменение нагрузки или режима; "
                                    "причина требует проверки."),
                    recommendation="Сверьте квитанции, показания и режим работы ОПС.",
                    method="Существующий ориентир сопоставимой группы; закрытый месяц",
                    analysis_at=now,
                )
                db.execute("UPDATE incidents SET severity=? WHERE id=?", (severity, active["id"]))
                db.execute(
                    "INSERT OR REPLACE INTO incident_details VALUES(?,?)",
                    (active["id"], detail.model_dump_json()),
                )

    def ensure_demo(self, branch, scope, snapshot):
        with self.store.connection() as db:
            existing = [row["id"] for row in self.store.devices(db)
                        if row["branch_id"] == str(branch.id) and row["source"] == "demo"
                        and row["simulated"]]
        if len(existing) >= 2:
            return existing
        now = self.clock.now()
        start = now.astimezone(resolve_timezone(branch.timezone)).replace(
            hour=0, minute=0, second=0, microsecond=0
        ) - timedelta(days=8)
        identifiers = []
        for index in range(2):
            equipment_id = uuid5(branch.id, f"zont-demo-{index}")
            if not any(e.id == equipment_id for e in snapshot.equipment):
                equipment_type = next(
                    (t for t in snapshot.equipment_types if t.code == "boiler"),
                    snapshot.equipment_types[0],
                )
                with self.uow.transaction() as tx:
                    if not any(e.id == equipment_id for e in tx.snapshot().equipment):
                        tx.equipment.add(
                            EquipmentRecord(
                                equipment_id,
                                1,
                                now,
                                now,
                                None,
                                branch.id,
                                f"Демо ZONT · {'отопление' if index == 0 else 'датчики'}",
                                equipment_type.id,
                                None,
                                None,
                            ),
                            scope,
                        )
                        tx.commit()
            with self.store.connection() as db:
                existing = db.execute(
                    "SELECT id FROM devices WHERE equipment_id=?", (str(equipment_id),)
                ).fetchone()
            if existing:
                identifiers.append(existing["id"])
                continue
            device = self.store.register(
                branch.id,
                GatewayRegistration(
                    equipment_id=equipment_id,
                    external_id=f"demo-zont:{equipment_id}",
                    interval_seconds=900,
                ),
                now,
                simulated=True,
            )
            identifiers.append(str(device.id))
            with self.store.connection(write=True) as db:
                db.execute(
                    """INSERT INTO monitor_devices(device_id,remote_id,source,rules,
                    demo_start,demo_now)
                    VALUES(?,?,'demo',?,?,?)""",
                    (
                        str(device.id),
                        f"demo-{equipment_id}",
                        MonitorRules().model_dump_json(),
                        start.timestamp(),
                        (start + timedelta(days=8)).timestamp(),
                    ),
                )
        return identifiers

    def reset_demo(self, db, device, logical):
        if not device["simulated"] or device["source"] != "demo":
            raise ForbiddenError("FORBIDDEN", "Сброс доступен только демонстрационным устройствам.")
        db.execute("DELETE FROM monitor_readings WHERE device_id=?", (device["id"],))
        db.execute(
            "UPDATE monitor_devices SET demo_start=?,gas_start=NULL,gas_end=NULL,"
            "scenario='normal' WHERE device_id=?",
            ((logical - timedelta(days=8)).timestamp(), device["id"]),
        )
        db.execute("UPDATE devices SET latest=NULL WHERE id=?", (device["id"],))
