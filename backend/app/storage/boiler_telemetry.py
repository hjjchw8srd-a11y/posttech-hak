import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

from app.domain.common import ConflictError, ForbiddenError, NotFoundError, ValidationDomainError
from app.schemas.telemetry import (
    BoilerEvent,
    EventReceipt,
    GatewayCredential,
    GatewayRegistration,
    Incident,
    MonitorDevice,
    MonitoringView,
)

DAY = 86400
RAW_DAYS = 100
REPEAT_WINDOW = 3600
SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, branch_id TEXT NOT NULL, equipment_id TEXT UNIQUE NOT NULL,
    external_id TEXT NOT NULL, secret_hash TEXT NOT NULL, profile TEXT NOT NULL,
    interval INTEGER NOT NULL, simulated INTEGER NOT NULL, registered REAL NOT NULL,
    latest REAL, last_good REAL, latest_json TEXT, good_json TEXT
);
CREATE TABLE IF NOT EXISTS samples (
    device_id TEXT NOT NULL, event_id TEXT NOT NULL, observed REAL NOT NULL,
    received REAL NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(device_id, event_id)
);
CREATE INDEX IF NOT EXISTS samples_time ON samples(device_id, observed);
CREATE TABLE IF NOT EXISTS slots (
    device_id TEXT NOT NULL, bucket INTEGER NOT NULL, observed REAL NOT NULL,
    good INTEGER NOT NULL, maintenance INTEGER NOT NULL, PRIMARY KEY(device_id, bucket)
);
CREATE TABLE IF NOT EXISTS daily (
    device_id TEXT NOT NULL, day INTEGER NOT NULL, good_count INTEGER NOT NULL,
    maintenance_count INTEGER NOT NULL, PRIMARY KEY(device_id, day)
);
CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY, device_id TEXT NOT NULL, rule TEXT NOT NULL,
    code TEXT, title TEXT NOT NULL, severity TEXT NOT NULL, opened REAL NOT NULL,
    last REAL NOT NULL, recovered REAL, occurrences INTEGER NOT NULL,
    downtime INTEGER, evidence TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_rule ON incidents(device_id, rule)
    WHERE recovered IS NULL;
CREATE INDEX IF NOT EXISTS incident_time ON incidents(device_id, opened);
CREATE TABLE IF NOT EXISTS acknowledgements (
    incident_id TEXT NOT NULL, user_id TEXT NOT NULL, read REAL NOT NULL,
    PRIMARY KEY(incident_id, user_id)
);
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incident_details (
    incident_id TEXT PRIMARY KEY, detail TEXT NOT NULL
);
"""


def when(stamp: float | None) -> datetime | None:
    return datetime.fromtimestamp(stamp, UTC) if stamp is not None else None


def model(payload: str | None) -> BoilerEvent | None:
    return BoilerEvent.model_validate_json(payload) if payload else None


def evidence(samples: list[BoilerEvent]) -> str:
    return json.dumps([event.model_dump(mode="json") for event in samples], ensure_ascii=False)


def stopped_under_load(event: BoilerEvent) -> bool:
    return (
        event.mode == "heating"
        and event.heat_requested is True
        and event.burner_running is False
        and event.setpoint_c is not None
        and event.supply_c is not None
        and event.supply_c < event.setpoint_c - 3
    )


def downtime_in_window(incidents: list[Incident], start: float, stop: float) -> float:
    intervals = []
    for row in incidents:
        if row.rule == "intermittent":
            intervals.extend(
                (left.observed_at.timestamp(), right.observed_at.timestamp())
                for left, right in zip(row.evidence[::2], row.evidence[1::2], strict=True)
            )
        elif row.rule == "no_heat" or (row.code and row.severity == "critical"):
            intervals.append((row.opened_at.timestamp(), row.last_at.timestamp()))
    duration = 0.0
    boundary = start
    for left, right in sorted(intervals):
        begin, end = max(left, boundary), min(right, stop)
        if end > begin:
            duration += end - begin
            boundary = end
    return duration


class BoilerTelemetryStore:
    def __init__(self, path: Path, include_simulated=True, monitor_mode=None):
        self.path = path
        self.include_simulated = include_simulated
        self.monitor_mode = monitor_mode

    @contextmanager
    def connection(self, *, write=False, create=False) -> Iterator[sqlite3.Connection | None]:
        if not self.path.is_file() and not create:
            yield None
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            if create:
                db.executescript(SCHEMA)
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def register(
        self, branch_id: UUID, payload: GatewayRegistration, now: datetime, simulated=False
    ):
        token = token_urlsafe(36)
        identifier = str(uuid4())
        with self.connection(write=True, create=True) as db:
            prior = db.execute(
                "SELECT * FROM devices WHERE equipment_id=?",
                (str(payload.equipment_id),),
            ).fetchone()
            if prior:
                if (
                    prior["branch_id"] != str(branch_id)
                    or prior["simulated"] != simulated
                    or prior["interval"] != payload.interval_seconds
                ):
                    raise ConflictError(
                        "MONITOR_ALREADY_CONFIGURED",
                        "Устройство уже подключено с другим интервалом.",
                    )
                identifier = prior["id"]
                db.execute(
                    "UPDATE devices SET secret_hash=?, external_id=?, profile=? WHERE id=?",
                    (
                        sha256(token.encode()).hexdigest(),
                        payload.external_id,
                        payload.model_dump_json(),
                        identifier,
                    ),
                )
            else:
                db.execute(
                    """INSERT INTO devices(id, branch_id, equipment_id, external_id, secret_hash,
                       profile, interval, simulated, registered) VALUES (?, ?, ?, ?, ?, ?, ?,
                        ?, ?)""",
                    (
                        identifier,
                        str(branch_id),
                        str(payload.equipment_id),
                        payload.external_id,
                        sha256(token.encode()).hexdigest(),
                        payload.model_dump_json(),
                        payload.interval_seconds,
                        int(simulated),
                        now.timestamp(),
                    ),
                )
        return GatewayCredential(
            id=UUID(identifier),
            external_id=payload.external_id,
            token=token,
            simulated=simulated,
        )

    def ingest(self, token: str, event: BoilerEvent, now: datetime, consume=None):
        timestamp = event.observed_at.timestamp()
        arrival = now.timestamp()
        with self.connection(write=True) as db:
            if db is None or not token or len(token) > 160:
                raise ForbiddenError("INVALID_GATEWAY", "Ключ шлюза недействителен.")
            devices = db.execute(
                "SELECT * FROM devices WHERE secret_hash=? AND external_id=?",
                (sha256(token.encode()).hexdigest(), event.external_id),
            ).fetchone()
            if devices is None:
                raise ForbiddenError("INVALID_GATEWAY", "Шлюз не закреплён за этим устройством.")
            device = devices
            if not self.device_allowed(device):
                raise ForbiddenError("DEMO_DISABLED", "Демонстрационный шлюз отключён.")
            if consume:
                consume(device["id"])
            if timestamp > arrival + 10 or timestamp < arrival - RAW_DAYS * DAY:
                raise ValidationDomainError(
                    "EVENT_TIME",
                    "Время измерения вне допустимого диапазона.",
                )
            identifier = device["id"]
            body = event.model_copy(update={"observed_at": event.observed_at.astimezone(UTC)})
            encoded = body.model_dump_json()
            prior = db.execute(
                "SELECT payload FROM samples WHERE device_id=? AND event_id=?",
                (identifier, str(event.event_id)),
            ).fetchone()
            if prior:
                if prior["payload"] != encoded:
                    raise ConflictError("EVENT_EXISTS", "Событие уже принято с другим содержимым.")
                return EventReceipt(event_id=event.event_id, replayed=True)
            db.execute(
                "INSERT INTO samples VALUES (?, ?, ?, ?, ?)",
                (identifier, str(event.event_id), timestamp, arrival, encoded),
            )
            interval = device["interval"]
            good = int(event.quality == "good")
            db.execute(
                """INSERT INTO slots VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(device_id,bucket) DO UPDATE SET
                   observed=excluded.observed, good=excluded.good, maintenance=excluded.maintenance
                   WHERE excluded.good > slots.good
                   OR (excluded.good = slots.good AND excluded.observed > slots.observed)""",
                (
                    identifier,
                    int(timestamp // interval) * interval,
                    timestamp,
                    good,
                    good * int(event.mode == "maintenance"),
                ),
            )
            if timestamp < arrival - 3 * interval or timestamp <= (device["latest"] or -1):
                return EventReceipt(event_id=event.event_id, replayed=False)
            db.execute(
                "UPDATE devices SET latest=?, latest_json=? WHERE id=?",
                (timestamp, encoded, identifier),
            )
            self.recover(db, identifier, "connection", arrival)
            if good:
                db.execute(
                    "UPDATE devices SET last_good=?, good_json=? WHERE id=?",
                    (timestamp, encoded, identifier),
                )
                self.evaluate(db, device, body)
        return EventReceipt(event_id=event.event_id, replayed=False)

    @staticmethod
    def active_rule(db, device, key):
        return db.execute(
            "SELECT * FROM incidents WHERE device_id=? AND rule=? AND recovered IS NULL",
            (device, key),
        ).fetchone()

    @staticmethod
    def recover(db, device, key, time):
        db.execute(
            """UPDATE incidents SET recovered=? WHERE device_id=? AND rule=?
               AND recovered IS NULL AND opened<=?""",
            (time, device, key, time),
        )

    def record(
        self,
        db,
        device,
        rule,
        title,
        severity,
        opened,
        time,
        *,
        code=None,
        samples=(),
        occurrences=1,
        downtime=None,
    ):
        active = self.active_rule(db, device, rule)
        saved = evidence(list(samples))
        if active:
            db.execute(
                """UPDATE incidents SET last=?, evidence=?, occurrences=?, downtime=?
                   WHERE id=?""",
                (time, saved, occurrences, downtime, active["id"]),
            )
        else:
            db.execute(
                """INSERT INTO incidents(id, device_id, rule, code, title, severity,
                   opened, last, occurrences, downtime, evidence) VALUES(?, ?, ?, ?, ?, ?, ?,
                        ?, ?, ?, ?)""",
                (
                    str(uuid4()),
                    device,
                    rule,
                    code,
                    title,
                    severity,
                    opened,
                    time,
                    occurrences,
                    downtime,
                    saved,
                ),
            )

    def evaluate(self, db, device, event):
        identifier = device["id"]
        stamp = event.observed_at.timestamp()
        interval = device["interval"]
        profile = GatewayRegistration.model_validate_json(device["profile"])
        rows = db.execute(
            """SELECT payload FROM samples WHERE device_id=? AND observed>=? AND observed<=?
               ORDER BY observed, received""",
            (identifier, stamp - max(REPEAT_WINDOW, 4 * interval), stamp),
        ).fetchall()
        # A late sample can support the current hypothesis, but never changes the current packet.
        samples = [
            event for row in rows if (event := model(row["payload"])) and event.quality == "good"
        ]
        if event.active_codes is not None:
            codes = set(event.active_codes)
            for code in sorted(codes):
                fault = profile.codes.get(code)
                self.record(
                    db,
                    identifier,
                    f"controller:{code}",
                    fault.label if fault else "Сообщение контроллера с неизвестным кодом",
                    fault.severity if fault else "info",
                    stamp,
                    stamp,
                    code=code,
                    samples=[event],
                )
            previous = next(
                (sample for sample in reversed(samples) if sample.observed_at < event.observed_at),
                None,
            )
            if (
                previous
                and stamp - previous.observed_at.timestamp() <= 2 * interval
                and previous.active_codes is not None
            ):
                active = db.execute(
                    "SELECT rule,code FROM incidents WHERE device_id=? AND recovered IS NULL "
                    "AND code IS NOT NULL",
                    (identifier,),
                ).fetchall()
                for row in active:
                    if row["code"] not in codes and row["code"] not in previous.active_codes:
                        self.recover(db, identifier, row["rule"], stamp)

        if not profile.infer_heat_interruptions:
            return

        recent = []
        previous_stamp = stamp
        for sample in reversed(samples):
            sample_stamp = sample.observed_at.timestamp()
            if previous_stamp - sample_stamp > 1.5 * interval or not stopped_under_load(sample):
                break
            recent.append(sample)
            previous_stamp = sample_stamp
            if stamp - sample_stamp >= 3 * interval:
                break
        if recent and stamp - previous_stamp >= 3 * interval:
            if event.supply_c <= recent[-1].supply_c + 1:
                self.record(
                    db,
                    identifier,
                    "no_heat",
                    "Нет нагрева при запросе",
                    "warning",
                    previous_stamp,
                    stamp,
                    samples=list(reversed(recent))[:10],
                    downtime=int(stamp - previous_stamp),
                )
        elif event.mode in {"idle", "maintenance"} or event.burner_running is True:
            self.recover(db, identifier, "no_heat", stamp)

        interruptions = self.interruptions(samples, stamp, interval)
        if len(interruptions) >= 3:
            flattened = [sample for pair in interruptions for sample in pair]
            downtime = sum(
                (resumed.observed_at - halted.observed_at).total_seconds()
                for halted, resumed in interruptions
            )
            self.record(
                db,
                identifier,
                "intermittent",
                "Повторяющиеся перебои нагрева",
                "warning",
                flattened[0].observed_at.timestamp(),
                stamp,
                samples=flattened[-40:],
                occurrences=len(interruptions),
                downtime=int(downtime),
            )
        else:
            active = self.active_rule(db, identifier, "intermittent")
            if active and stamp - active["last"] >= REPEAT_WINDOW and event.burner_running is True:
                self.recover(db, identifier, "intermittent", stamp)

    @staticmethod
    def interruptions(samples, stamp, interval):
        interrupted = []
        onset = None
        previous = None
        for sample in samples:
            if stamp - sample.observed_at.timestamp() > REPEAT_WINDOW:
                continue
            if (
                previous
                and sample.observed_at.timestamp() - previous.observed_at.timestamp() > 2 * interval
            ):
                onset = None
                previous = None
            if stopped_under_load(sample):
                if onset is None and previous and previous.burner_running is True:
                    onset = sample
            elif onset:
                if sample.heat_requested is True and sample.burner_running is True:
                    interrupted.append((onset, sample))
                onset = None
            previous = sample
        return interrupted

    def tick(self, now: datetime):
        current = now.timestamp()
        with self.connection(write=True) as db:
            if db is None:
                return
            for device in db.execute(
                """SELECT id,latest,registered,interval FROM devices
                   WHERE external_id NOT LIKE 'zont:%' AND external_id NOT LIKE 'demo-zont:%'"""
            ).fetchall():
                limit = (device["latest"] or device["registered"]) + 3 * device["interval"]
                if current >= limit and not self.active_rule(db, device["id"], "connection"):
                    self.record(
                        db,
                        device["id"],
                        "connection",
                        "Нет связи с контроллером",
                        "warning",
                        limit,
                        current,
                    )
            day = int(current // DAY)
            applied = db.execute("SELECT value FROM metadata WHERE key='pruned'").fetchone()
            if applied is None or day > applied["value"]:
                cutoff_day = day - RAW_DAYS
                cutoff = cutoff_day * DAY
                db.execute(
                    """INSERT INTO daily
                       SELECT device_id, CAST(bucket / ? AS INTEGER), SUM(good), SUM(maintenance)
                       FROM slots WHERE bucket < ? GROUP BY device_id, CAST(bucket / ? AS
                        INTEGER)""",
                    (DAY, cutoff, DAY),
                )
                db.execute("DELETE FROM slots WHERE bucket < ?", (cutoff,))
                db.execute("DELETE FROM samples WHERE observed < ?", (cutoff,))
                db.execute("DELETE FROM daily WHERE day < ?", (day - 366 * 5,))
                db.execute("INSERT OR REPLACE INTO metadata VALUES('pruned',?)", (day,))

    @staticmethod
    def _incident(row, user_id: UUID, equipment, requests, db):
        seen = db.execute(
            "SELECT read FROM acknowledgements WHERE incident_id=? AND user_id=?",
            (row["id"], str(user_id)),
        ).fetchone()
        identifier = UUID(row["id"])
        has_details = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='incident_details'"
        ).fetchone()
        detail = db.execute(
            "SELECT detail FROM incident_details WHERE incident_id=?", (row["id"],)
        ).fetchone() if has_details else None
        return Incident(
            id=identifier,
            device_id=row["device_id"],
            branch_id=row["branch_id"],
            equipment=equipment[UUID(row["equipment_id"])],
            equipment_id=row["equipment_id"],
            simulated=bool(row["simulated"]),
            rule=row["rule"],
            code=row["code"],
            title=row["title"],
            severity=row["severity"],
            opened_at=when(row["opened"]),
            last_at=when(row["last"]),
            recovered_at=when(row["recovered"]),
            read_at=when(seen["read"]) if seen else None,
            request_id=requests.get(identifier),
            occurrences=row["occurrences"],
            downtime_seconds=row["downtime"],
            evidence=[BoilerEvent.model_validate(event) for event in json.loads(row["evidence"])],
            detail=json.loads(detail["detail"]) if detail else None,
        )

    def incident_rows(self, db, where="", params=()):
        rows = db.execute(
            """SELECT i.*,d.branch_id,d.equipment_id,d.simulated
               FROM incidents i JOIN devices d ON d.id=i.device_id """
            + where,
            params,
        ).fetchall()
        return [row for row in rows if self.device_allowed(row)]

    def device_allowed(self, row):
        columns = set(row.keys())
        if row["simulated"] and not self.include_simulated:
            return False
        if (self.monitor_mode is not None and "rule" in columns
                and row["rule"].startswith("monitor:")):
            return bool(row["simulated"]) == (self.monitor_mode == "demo")
        if (self.monitor_mode is not None and "external_id" in columns
                and row["external_id"].startswith(("zont:", "demo-zont:"))):
            return bool(row["simulated"]) == (self.monitor_mode == "demo")
        return True

    def get_incident(self, identifier, user_id, equipment, requests):
        with self.connection() as db:
            rows = self.incident_rows(db, "WHERE i.id=?", (str(identifier),)) if db else []
            row = next((row for row in rows if UUID(row["equipment_id"]) in equipment), None)
            if row is None:
                raise NotFoundError("NOT_FOUND", "Событие оборудования недоступно.")
            return self._incident(row, user_id, equipment, requests, db)

    def acknowledge(self, identifier, user_id, equipment, requests, now):
        with self.connection(write=True) as db:
            rows = self.incident_rows(db, "WHERE i.id=?", (str(identifier),)) if db else []
            row = next((row for row in rows if UUID(row["equipment_id"]) in equipment), None)
            if row is None:
                raise NotFoundError("NOT_FOUND", "Событие оборудования недоступно.")
            db.execute(
                "INSERT OR IGNORE INTO acknowledgements VALUES(?,?,?)",
                (row["id"], str(user_id), now.timestamp()),
            )
            return self._incident(row, user_id, equipment, requests, db)

    def notices(self, user_id, equipment, requests):
        with self.connection() as db:
            if db is None:
                return [], 0
            rows = [
                row
                for row in self.incident_rows(
                    db,
                    """LEFT JOIN acknowledgements a ON a.incident_id=i.id AND a.user_id=?
                       WHERE a.read IS NULL ORDER BY i.opened DESC""",
                    (str(user_id),),
                )
                if UUID(row["equipment_id"]) in equipment
            ]
            return [self._incident(r, user_id, equipment, requests, db) for r in rows[:12]], len(
                rows
            )

    def view(self, branch_id, user_id, equipment, requests, start, end, now):
        first, stop = (
            start.timestamp(),
            max(start.timestamp(), min(end.timestamp(), now.timestamp())),
        )
        duration = stop - first
        devices = []
        incidents = []
        samples = []
        full = maintained = 0
        truncated = False
        with self.connection() as db:
            if db:
                rows = db.execute(
                    "SELECT * FROM devices WHERE branch_id=?", (str(branch_id),)
                ).fetchall()
                for device in rows:
                    if not self.device_allowed(device):
                        continue
                    identifier = UUID(device["equipment_id"])
                    if identifier not in equipment:
                        continue
                    key = device["id"]
                    interval = device["interval"]
                    elapsed = now.timestamp() - (device["latest"] or device["registered"])
                    devices.append(
                        MonitorDevice(
                            id=key,
                            equipment_id=identifier,
                            equipment=equipment[identifier],
                            external_id=device["external_id"],
                            simulated=bool(device["simulated"]),
                            interval_seconds=interval,
                            link="offline"
                            if elapsed >= 3 * interval
                            else "connected"
                            if device["latest"]
                            else "awaiting",
                            latest=model(device["latest_json"]),
                            last_good=model(device["good_json"]),
                        )
                    )
                    observed = db.execute(
                        "SELECT SUM(good),SUM(maintenance) FROM slots WHERE device_id=? AND "
                        "bucket>=? AND bucket<?",
                        (key, first, stop),
                    ).fetchone()
                    older = db.execute(
                        """SELECT SUM(good_count),SUM(maintenance_count) FROM daily
                           WHERE device_id=? AND day*? >= ? AND (day+1)*? <= ?""",
                        (key, DAY, first, DAY, stop),
                    ).fetchone()
                    full += min(duration, ((observed[0] or 0) + (older[0] or 0)) * interval)
                    maintained += ((observed[1] or 0) + (older[1] or 0)) * interval
                    events = self.incident_rows(
                        db,
                        """WHERE i.device_id=? AND i.opened<? AND (i.recovered IS NULL OR
                        i.recovered>?)
                               ORDER BY i.opened DESC LIMIT 101""",
                        (key, stop, first),
                    )
                    truncated |= len(events) > 100
                    incidents.extend(
                        self._incident(row, user_id, equipment, requests, db)
                        for row in events[:100]
                    )
                    values = db.execute(
                        """SELECT payload FROM samples WHERE device_id=? AND observed>=? AND
                        observed<?
                           ORDER BY observed DESC LIMIT 241""",
                        (key, first, stop),
                    ).fetchall()
                    truncated |= len(values) > 240
                    samples.extend(model(v["payload"]) for v in reversed(values[:240]))
        downtime = sum(
            downtime_in_window([i for i in incidents if i.device_id == device.id], first, stop)
            for device in devices
        )
        expected = duration * len(devices)
        return MonitoringView(
            devices=devices,
            incidents=sorted(incidents, key=lambda row: row.opened_at, reverse=True),
            samples=samples,
            observed_hours=round(full / 3600, 3),
            missing_hours=round(max(0, expected - full) / 3600, 3),
            maintenance_hours=round(maintained / 3600, 3),
            window_hours=round(expected / 3600, 3),
            downtime_hours=round(downtime / 3600, 3),
            status="not_connected"
            if not devices
            else "signals"
            if incidents
            else "insufficient"
            if not expected or full / expected < 0.8
            else "clear",
            period_start=start,
            period_end=when(stop),
            truncated=truncated,
        )
