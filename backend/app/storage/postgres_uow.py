from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.domain.clock import SystemClock
from app.domain.common import ConflictError, StaleVersionError, StorageCorruptedError
from app.storage.codec import (
    COLLECTION_NAMES,
    _decode_session,
    decode_snapshot_bytes,
    snapshot_to_dict,
)
from app.storage.json_uow import JsonTransaction, JsonUnitOfWork
from app.storage.postgres_dataset import PostgresDatasetBase
from app.storage.relational import (
    MODELS,
    connection,
    encode_json,
    read_records,
    upsert_records,
)
from app.storage.validator import validate_snapshot

OPS_LOCK = 169170221


def empty_snapshot():
    return decode_snapshot_bytes(
        encode_json(
            {
                "schema_version": 1,
                "revision": 0,
                "seed_version": 1,
                "methodology_version": "1.0",
                "generated_at": datetime.now(UTC),
                "is_demo": False,
                "collections": {name: [] for name in (*COLLECTION_NAMES, "networks")},
            }
        )
    )


class PostgresUnitOfWork:
    def __init__(self, auth_dsn, ops_dsn, *, clock=None, before_ops_commit=None, allow_demo=False):
        self.auth_dsn, self.ops_dsn = auth_dsn, ops_dsn
        self._clock = clock or SystemClock()
        self.before_ops_commit = before_ops_commit
        self.allow_demo = allow_demo
        self._cached = None
        self._dataset_base = None

    @property
    def dataset_base(self):
        return self._dataset_base

    def _load(self, db):
        policy = db.execute("SELECT allow_demo FROM ops.dataset_policy WHERE singleton").fetchone()[
            0
        ]
        if policy and not self.allow_demo:
            raise ConflictError(
                "DEMO_DATABASE", "Эта база содержит демонстрационный набор. Включите DEMO_MODE."
            )
        if (
            self.allow_demo
            and not policy
            and db.execute(
                "SELECT EXISTS(SELECT 1 FROM ops.employees) "
                "OR EXISTS(SELECT 1 FROM ops.branches)"
            ).fetchone()[0]
        ):
            raise ConflictError(
                "PRODUCTION_DATABASE",
                "Эта база содержит рабочие данные. Отключите DEMO_MODE "
                "либо используйте отдельную демонстрационную базу.",
            )
        head = db.execute(
            "SELECT schema_version,revision,seed_version,methodology_version,generated_at,is_demo "
            "FROM ops.state_head WHERE singleton"
        ).fetchone()
        if not head:
            with connection(self.auth_dsn) as auth:
                auth.execute("SELECT 1 FROM auth.accounts LIMIT 1")
            return empty_snapshot()
        cached = self._cached
        if cached is not None and cached[0] == head:
            return self._refresh_auth(cached[1], db)
        if (
            head[2] == 21
            and db.execute("SELECT 1 FROM ops.dataset_metadata WHERE singleton").fetchone()
        ):
            self._dataset_base = PostgresDatasetBase(self.ops_dsn, db)
        source = dict(
            zip(
                (
                    "schema_version",
                    "revision",
                    "seed_version",
                    "methodology_version",
                    "generated_at",
                    "is_demo",
                ),
                head,
                strict=True,
            )
        )
        source["collections"] = {
            name: read_records(db, name) for name in MODELS if name != "sessions"
        }
        collections = source["collections"]
        collections["sessions"] = []
        assignments = {}
        for employee, ops_id, _position in db.execute(
            "SELECT assigned_to_employee_id,ops_id,position FROM ops.assignments "
            "WHERE state='active' ORDER BY position,id"
        ):
            assignments.setdefault(str(employee), []).append(str(ops_id))
        regions = {}
        for employee, region in db.execute(
            "SELECT employee_id,region_id FROM ops.employee_regions ORDER BY position"
        ):
            regions.setdefault(str(employee), []).append(str(region))
        for row in collections["users"]:
            row.update(
                branch_ids=assignments.get(row["id"], []),
                region_ids=regions.get(row["id"], []),
                login=None,
                password_hash=None,
                must_change_password=False,
            )
        responsibles, photos = {}, {}
        for branch, employee in db.execute(
            "SELECT ops_id,employee_id FROM ops.branch_responsibles ORDER BY position"
        ):
            responsibles.setdefault(str(branch), []).append(str(employee))
        for branch, media in db.execute(
            "SELECT ops_id,media_id FROM ops.branch_photos ORDER BY position"
        ):
            photos.setdefault(str(branch), []).append(str(media))
        for row in collections["branches"]:
            row.update(
                responsible_user_ids=responsibles.get(row["id"], []),
                photo_ids=photos.get(row["id"], []),
            )
        snapshot = decode_snapshot_bytes(encode_json(source))
        if self.dataset_base:
            snapshot = replace(snapshot, dataset_rounding=self.dataset_base.rounding)
        snapshot = self._refresh_auth(snapshot, db)
        validate_snapshot(snapshot)
        self._cached = head, snapshot
        return snapshot

    def _refresh_auth(self, snapshot, db):
        tokens = dict(db.execute("SELECT id,auth_version FROM ops.employees").fetchall())
        with connection(self.auth_dsn) as auth:
            credentials = {
                employee: (login, password, change)
                for employee, token, login, password, change in auth.execute(
                    "SELECT a.employee_id,c.id,c.login,c.password_hash,c.must_change_password "
                    "FROM auth.accounts a JOIN auth.credential_versions c "
                    "ON c.employee_id=a.employee_id"
                )
                if tokens.get(employee) == token
            }
            sessions = tuple(_decode_session(row) for row in read_records(auth, "sessions"))
        users = []
        for user in snapshot.users:
            saved = credentials.get(user.id)
            if tokens.get(user.id) and saved is None:
                raise StorageCorruptedError(
                    "AUTH_LINK_BROKEN", "Учётная запись не связана с профилем."
                )
            users.append(
                replace(
                    user,
                    login=saved[0] if saved else None,
                    password_hash=saved[1] if saved else None,
                    must_change_password=saved[2] if saved else False,
                )
            )
        return replace(snapshot, users=tuple(users), sessions=sessions)

    def read_snapshot(self):
        with connection(self.ops_dsn, lock=OPS_LOCK, shared=True) as db:
            return self._load(db)

    def check_connections(self):
        with connection(self.ops_dsn) as db:
            db.execute("SELECT revision FROM ops.state_head WHERE singleton")
        with connection(self.auth_dsn) as db:
            db.execute("SELECT 1 FROM auth.accounts LIMIT 1")

    def _stage_auth(self, source, previous, db):
        old_users = {row["id"]: row for row in previous["collections"]["users"]}
        tokens = dict(db.execute("SELECT id,auth_version FROM ops.employees").fetchall())
        live_ids = [UUID(row["id"]) for row in previous["collections"]["users"]]
        versions = {}
        with connection(self.auth_dsn) as auth:
            auth.execute(
                "DELETE FROM auth.accounts WHERE NOT (employee_id=ANY(%s::uuid[]))", (live_ids,)
            )
            for employee in old_users.values():
                if employee.get("login"):
                    auth.execute(
                        "UPDATE auth.accounts SET login=%s WHERE employee_id=%s",
                        (employee["login"], employee["id"]),
                    )
            for user in source["collections"]["users"]:
                if not user.get("login") or not user.get("password_hash"):
                    versions[user["id"]] = None
                    continue
                old = old_users.get(user["id"], {})
                unchanged = all(
                    old.get(key) == user.get(key)
                    for key in ("login", "password_hash", "must_change_password")
                )
                token = tokens.get(UUID(user["id"])) if unchanged else None
                if token is None:
                    token = uuid4()
                    auth.execute(
                        "INSERT INTO auth.accounts(id,employee_id,login) VALUES(%s,%s,%s) "
                        "ON CONFLICT(employee_id) DO UPDATE SET login=EXCLUDED.login",
                        (user["id"], user["id"], user["login"]),
                    )
                    auth.execute(
                        "INSERT INTO auth.credential_versions"
                        "(id,employee_id,password_hash,must_change_password,login) "
                        "VALUES(%s,%s,%s,%s,%s)",
                        (
                            token,
                            user["id"],
                            user["password_hash"],
                            user["must_change_password"],
                            user["login"],
                        ),
                    )
                versions[user["id"]] = token
            upsert_records(
                auth,
                "sessions",
                source["collections"]["sessions"],
                previous["collections"]["sessions"],
            )
        return versions

    def _write(self, db, candidate, previous):
        if candidate.is_demo and not self.allow_demo:
            raise ConflictError(
                "DEMO_IMPORT_FORBIDDEN", "Демонстрационные данные запрещены в рабочих БД."
            )
        policy = db.execute("SELECT allow_demo FROM ops.dataset_policy WHERE singleton").fetchone()[
            0
        ]
        if policy and not candidate.is_demo:
            raise ConflictError("DEMO_DATABASE", "Нельзя снять признак демонстрационного набора.")
        if candidate.is_demo and not policy:
            if previous.users or previous.branches:
                raise ConflictError(
                    "DEMO_TARGET_NOT_EMPTY", "Демонстрационный импорт требует пустую базу."
                )
            db.execute("UPDATE ops.dataset_policy SET allow_demo=true WHERE singleton")
        changed = {name for name in MODELS if getattr(candidate, name) != getattr(previous, name)}
        included = changed | {"users", "audit_logs", "service_requests"}
        excluded = {name: () for name in MODELS if name not in included}
        source = snapshot_to_dict(replace(candidate, **excluded))
        before = snapshot_to_dict(replace(previous, **excluded))
        versions = self._stage_auth(source, before, db)
        for name in changed:
            if name != "sessions":
                upsert_records(db, name, source["collections"][name], before["collections"][name])
        for user in source["collections"]["users"]:
            db.execute(
                "UPDATE ops.employees SET auth_version=%s WHERE id=%s",
                (versions[user["id"]], user["id"]),
            )
        self._write_links(db, source, before)
        db.execute(
            "INSERT INTO ops.state_head(schema_version,revision,seed_version,methodology_version,"
            "generated_at,is_demo) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(singleton) DO UPDATE SET "
            "revision=EXCLUDED.revision,seed_version=EXCLUDED.seed_version,"
            "methodology_version=EXCLUDED.methodology_version,generated_at=EXCLUDED.generated_at,"
            "is_demo=EXCLUDED.is_demo",
            tuple(
                source[name]
                for name in (
                    "schema_version",
                    "revision",
                    "seed_version",
                    "methodology_version",
                    "generated_at",
                    "is_demo",
                )
            ),
        )
        if self.before_ops_commit:
            self.before_ops_commit()

    def _write_links(self, db, source, before):
        from psycopg.types.json import Jsonb

        users = source["collections"]["users"]
        old_users = {row["id"]: row for row in before["collections"]["users"]}
        audits = source["collections"]["audit_logs"]
        if not old_users:
            self._restore_assignment_history(db, users, audits)
        for user in users:
            old = old_users.get(user["id"], {})
            desired = set(user["branch_ids"])
            active = {
                str(ops): (identifier, role)
                for identifier, ops, role in db.execute(
                    "SELECT id,ops_id,role_code FROM ops.assignments "
                    "WHERE assigned_to_employee_id=%s AND state='active'",
                    (user["id"],),
                )
            }
            audit = next(
                (
                    row
                    for row in reversed(audits)
                    if row["entity_id"] == user["id"]
                    and row["action"] in ("user.create", "user.update", "user.archive")
                    and row not in before["collections"]["audit_logs"]
                ),
                None,
            )
            actor = audit["actor_id"] if audit else None
            at = audit["timestamp"] if audit else None
            for ops, (identifier, role) in active.items():
                if ops not in desired or role != user["role_code"]:
                    db.execute(
                        "UPDATE ops.assignments SET state='revoked',revoked_at=%s,"
                        "revoked_by_employee_id=%s "
                        "WHERE id=%s",
                        (at or self._clock.now(), actor, identifier),
                    )
            for position, ops in enumerate(user["branch_ids"]):
                if ops not in desired:
                    continue
                if ops not in active or active[ops][1] != user["role_code"]:
                    db.execute(
                        "INSERT INTO ops.assignments(id,ops_id,assigned_to_employee_id,"
                        "assigned_by_employee_id,role_code,assigned_at,position) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                        (uuid4(), ops, user["id"], actor, user["role_code"], at, position),
                    )
                else:
                    db.execute(
                        "UPDATE ops.assignments SET position=%s WHERE id=%s",
                        (position, active[ops][0]),
                    )
            if old.get("region_ids") != user["region_ids"]:
                db.execute("DELETE FROM ops.employee_regions WHERE employee_id=%s", (user["id"],))
                for position, region in enumerate(user["region_ids"]):
                    db.execute(
                        "INSERT INTO ops.employee_regions VALUES(%s,%s,%s)",
                        (user["id"], region, position),
                    )
        for collection, link, key, field in (
            ("branches", "branch_responsibles", "employee_id", "responsible_user_ids"),
            ("branches", "branch_photos", "media_id", "photo_ids"),
        ):
            old_rows = {row["id"]: row for row in before["collections"][collection]}
            for row in source["collections"][collection]:
                if old_rows.get(row["id"], {}).get(field) == row[field]:
                    continue
                db.execute(f"DELETE FROM ops.{link} WHERE ops_id=%s", (row["id"],))
                for position, identifier in enumerate(row[field]):
                    db.execute(
                        f"INSERT INTO ops.{link}(ops_id,{key},position) VALUES(%s,%s,%s)",
                        (row["id"], identifier, position),
                    )
        for row in source["collections"]["service_requests"]:
            data = row["data"]
            db.execute(
                "UPDATE ops.service_requests SET assigned_to_employee_id=%s,status=%s,"
                "work_status=%s,"
                "incident_id=%s,task_id=%s,priority=%s,due_at=%s,quote_amount_rub=%s,"
                "actual_cost_rub=%s WHERE id=%s",
                (
                    data.get("assigned_user_id"),
                    data.get("status"),
                    data.get("work_status"),
                    data.get("telemetry_incident_id"),
                    data.get("task_id"),
                    data.get("priority"),
                    data.get("due_at"),
                    data.get("quote_amount_rub"),
                    data.get("actual_cost_rub"),
                    row["id"],
                ),
            )
            for event in data.get("events", []):
                db.execute(
                    "INSERT INTO ops.request_events(id,request_id,actor_employee_id,at,body) "
                    "VALUES(%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET body=EXCLUDED.body",
                    (event["id"], row["id"], event["actor_id"], event["at"], Jsonb(event)),
                )

    @staticmethod
    def _restore_assignment_history(db, users, audits):
        for user in users:
            events = sorted(
                (
                    audit
                    for audit in audits
                    if audit["entity_id"] == user["id"]
                    and audit["action"] in {"user.create", "user.update", "user.archive"}
                    and audit.get("after") is not None
                ),
                key=lambda item: item["timestamp"],
            )
            if not events:
                continue
            ledger = {}

            def add(
                ops_id,
                role,
                actor=None,
                at=None,
                position=0,
                employee_id=user["id"],
                assignments=ledger,
            ):
                identifier = uuid4()
                db.execute(
                    "INSERT INTO ops.assignments(id,ops_id,assigned_to_employee_id,"
                    "assigned_by_employee_id,role_code,assigned_at,position) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s)",
                    (identifier, ops_id, employee_id, actor, role, at, position),
                )
                assignments[ops_id] = (identifier, role)

            initial = events[0].get("before") or {}
            for position, ops_id in enumerate(initial.get("branch_ids", [])):
                add(ops_id, initial.get("role_code", user["role_code"]), position=position)
            for event in events:
                after = event["after"]
                desired = after.get("branch_ids", [])
                role = after.get("role_code", user["role_code"])
                for ops_id, (identifier, previous_role) in list(ledger.items()):
                    if ops_id not in desired or previous_role != role:
                        db.execute(
                            "UPDATE ops.assignments SET state='revoked',revoked_at=%s,"
                            "revoked_by_employee_id=%s WHERE id=%s",
                            (event["timestamp"], event["actor_id"], identifier),
                        )
                        del ledger[ops_id]
                for position, ops_id in enumerate(desired):
                    if ops_id not in ledger:
                        add(ops_id, role, event["actor_id"], event["timestamp"], position)
            for ops_id, (identifier, role) in list(ledger.items()):
                if ops_id not in user["branch_ids"] or role != user["role_code"]:
                    db.execute(
                        "UPDATE ops.assignments SET state='revoked' WHERE id=%s", (identifier,)
                    )
                    del ledger[ops_id]
            for position, ops_id in enumerate(user["branch_ids"]):
                if ops_id not in ledger:
                    add(ops_id, user["role_code"], position=position)

    @contextmanager
    def transaction(self, expected_revision=None, expected_versions=None):
        committed = None
        with connection(self.ops_dsn, lock=OPS_LOCK) as db:
            latest = self._load(db)
            if expected_revision is not None and latest.revision != expected_revision:
                raise StaleVersionError("STALE_REVISION", "Ревизия PostgreSQL изменилась.")
            if expected_versions:
                JsonUnitOfWork._assert_expected_versions(latest, expected_versions)
            tx = JsonTransaction(
                latest,
                self._clock,
                lambda _payload, candidate: self._write(db, candidate, latest),
                lambda candidate: self._validate_candidate(candidate),
            )
            try:
                yield tx
                if not tx._state.closed and tx._state.dirty:
                    tx.commit()
                committed = tx._committed_snapshot
            finally:
                tx._state.closed = True
        if committed is not None:
            if self.dataset_base:
                committed = replace(committed, dataset_rounding=self.dataset_base.rounding)
            self._cached = self._snapshot_key(committed), committed

    @staticmethod
    def _snapshot_key(snapshot):
        return (
            snapshot.schema_version,
            snapshot.revision,
            snapshot.seed_version,
            snapshot.methodology_version,
            snapshot.generated_at,
            snapshot.is_demo,
        )

    @staticmethod
    def _validate_candidate(candidate):
        validate_snapshot(candidate)
        return b""

    def import_snapshot(self, snapshot):
        validate_snapshot(snapshot)
        with connection(self.ops_dsn, lock=OPS_LOCK) as db:
            previous = self._load(db)
            if previous.revision and snapshot_to_dict(previous) != snapshot_to_dict(snapshot):
                raise ConflictError(
                    "IMPORT_TARGET_NOT_EMPTY", "Целевая база уже содержит другое состояние."
                )
            self._write(db, snapshot, previous)

    def check_links(self):
        with connection(self.ops_dsn, lock=OPS_LOCK, shared=True) as db:
            profiles = dict(db.execute("SELECT id,auth_version FROM ops.employees"))
            with connection(self.auth_dsn) as auth:
                accounts = auth.execute("SELECT id,employee_id FROM auth.accounts").fetchall()
                versions = set(auth.execute("SELECT employee_id,id FROM auth.credential_versions"))
            return {
                "accounts_without_profile": sum(
                    employee not in profiles for _, employee in accounts
                ),
                "profiles_without_credentials": sum(
                    token is not None and (employee, token) not in versions
                    for employee, token in profiles.items()
                ),
                "duplicate_bindings": len(accounts) - len({employee for _, employee in accounts}),
            }
