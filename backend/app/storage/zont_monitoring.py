import json
from datetime import datetime
from uuid import uuid4

from app.domain.common import ConflictError
from app.storage.boiler_telemetry import BoilerTelemetryStore

MONITOR_SCHEMA = """
CREATE TABLE IF NOT EXISTS monitor_devices (
    device_id TEXT PRIMARY KEY REFERENCES devices(id), remote_id TEXT NOT NULL,
    source TEXT NOT NULL, capabilities TEXT NOT NULL DEFAULT '[]', rules TEXT NOT NULL,
    last_sync REAL, last_attempt REAL, last_analysis REAL, api_error TEXT,
    scenario TEXT NOT NULL DEFAULT 'normal', demo_start REAL, demo_now REAL,
    gas_start REAL, gas_end REAL,
    UNIQUE(source, remote_id)
);
CREATE TABLE IF NOT EXISTS monitor_readings (
    device_id TEXT NOT NULL, at REAL NOT NULL, metric TEXT NOT NULL,
    channel TEXT NOT NULL, value REAL, unit TEXT NOT NULL, quality TEXT NOT NULL,
    PRIMARY KEY(device_id, metric, channel, at)
);
CREATE INDEX IF NOT EXISTS monitor_readings_time ON monitor_readings(device_id, at);
CREATE TABLE IF NOT EXISTS monitor_runs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, started REAL NOT NULL, finished REAL,
    status TEXT NOT NULL, message TEXT NOT NULL DEFAULT '', device_ids TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS monitor_leases (name TEXT PRIMARY KEY, until REAL NOT NULL);
"""


class MonitoringStore(BoilerTelemetryStore):
    def initialize(self):
        with self.connection(create=True) as db:
            db.executescript(MONITOR_SCHEMA)
            columns = {r["name"] for r in db.execute("PRAGMA table_info(monitor_devices)")}
            if "last_full_analysis" not in columns:
                db.execute("ALTER TABLE monitor_devices ADD COLUMN last_full_analysis REAL")

    @staticmethod
    def devices(db):
        return [
            dict(row)
            for row in db.execute(
                "SELECT d.*,m.* FROM devices d JOIN monitor_devices m ON m.device_id=d.id"
            ).fetchall()
        ]

    def claim(self, kind: str, identifiers: list[str], now: datetime):
        run_id = str(uuid4())
        with self.connection(write=True, create=True) as db:
            stamp = now.timestamp()
            lease = db.execute("SELECT until FROM monitor_leases WHERE name='monitor'").fetchone()
            if lease and lease["until"] > stamp:
                raise ConflictError("MONITOR_RUNNING", "Синхронизация уже выполняется.")
            db.execute("INSERT OR REPLACE INTO monitor_leases VALUES('monitor',?)", (stamp + 1800,))
            db.execute(
                "INSERT INTO monitor_runs VALUES(?,?,?,NULL,'running','',?)",
                (run_id, kind, stamp, json.dumps(identifiers)),
            )
        return run_id

    def finish(self, run_id, now, status, message=""):
        with self.connection(write=True) as db:
            db.execute(
                "UPDATE monitor_runs SET finished=?,status=?,message=? WHERE id=?",
                (now.timestamp(), status, message, run_id),
            )
            db.execute("DELETE FROM monitor_leases WHERE name='monitor'")
