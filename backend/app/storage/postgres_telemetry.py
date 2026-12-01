import re
from contextlib import contextmanager
from uuid import UUID

from app.domain.common import ConflictError
from app.storage.relational import connection
from app.storage.zont_monitoring import MonitoringStore

TELEMETRY_LOCK = 169170222
UPSERT_KEYS = {
    "slots": ("device_id,bucket", "observed,good,maintenance"),
    "metadata": ("key", "value"),
    "incident_details": ("incident_id", "detail"),
    "monitor_leases": ("name", "until"),
}


class TelemetryRow(dict):
    def __getitem__(self, key):
        return tuple(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


class TelemetryCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def fetchone(self):
        row = self.cursor.fetchone()
        if row is None:
            return None
        return TelemetryRow(
            zip(
                (column.name for column in self.cursor.description),
                (str(v) if isinstance(v, UUID) else v for v in row),
                strict=True,
            )
        )

    def fetchall(self):
        return list(self)

    def __iter__(self):
        while (row := self.fetchone()) is not None:
            yield row


class TelemetryConnection:
    def __init__(self, db):
        self.db = db

    def execute(self, statement, params=()):
        if "sqlite_master" in statement:
            statement = (
                "SELECT 1 FROM information_schema.tables WHERE table_schema='ops' "
                "AND table_name='incident_details'"
            )
        statement = statement.replace("rowid DESC", "id DESC")
        if "INSERT OR IGNORE INTO" in statement:
            statement = (
                statement.replace("INSERT OR IGNORE INTO", "INSERT INTO")
                + " ON CONFLICT DO NOTHING"
            )
        if "INSERT OR REPLACE INTO" in statement:
            match = re.search(r"INSERT OR REPLACE INTO (\w+)", statement)
            table = match.group(1)
            keys, columns = UPSERT_KEYS[table]
            statement = statement.replace("INSERT OR REPLACE INTO", "INSERT INTO")
            statement += f" ON CONFLICT({keys}) DO UPDATE SET " + ",".join(
                f"{column}=EXCLUDED.{column}" for column in columns.split(",")
            )
        statement = statement.replace("%", "%%").replace("?", "%s") if params else statement
        return TelemetryCursor(self.db.execute(statement, params or None))


class PostgresTelemetryStore(MonitoringStore):
    def __init__(self, dsn, *, monitor_mode="real", include_simulated=False):
        self.dsn = dsn
        self.include_simulated = include_simulated
        self.monitor_mode = monitor_mode

    @contextmanager
    def connection(self, *, write=False, create=False):
        with connection(self.dsn, lock=TELEMETRY_LOCK, shared=not write) as db:
            db.execute("SET LOCAL search_path=ops,public")
            yield TelemetryConnection(db)

    def initialize(self):
        with self.connection() as db:
            db.execute("SELECT 1 FROM monitor_devices LIMIT 1")

    def register(self, branch_id, payload, now, simulated=False):
        if not self.include_simulated and (
            simulated or payload.external_id.startswith(("demo:", "demo-", "synthetic:"))
        ):
            raise ConflictError(
                "DEMO_IMPORT_FORBIDDEN", "Синтетические устройства запрещены в рабочих БД."
            )
        return super().register(branch_id, payload, now, simulated=simulated)


def telemetry_store(settings):
    if settings.storage_backend == "postgres":
        return PostgresTelemetryStore(
            settings.ops_database_dsn.get_secret_value(),
            monitor_mode=settings.zont_mode,
            include_simulated=settings.demo_mode and settings.zont_mode == "demo",
        )
    return MonitoringStore(
        settings.state_file.with_suffix(".telemetry.sqlite3"),
        include_simulated=settings.demo_mode and settings.zont_mode == "demo",
        monitor_mode=settings.zont_mode,
    )
