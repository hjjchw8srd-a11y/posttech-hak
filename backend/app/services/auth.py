import hashlib
import math
import secrets
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from ipaddress import ip_address
from threading import Lock
from uuid import UUID, uuid4

from app.api.errors import RateLimitExceededError, UnauthorizedError
from app.domain.access import build_scope_label
from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.clock import Clock
from app.domain.common import (
    AuditRecord,
    ForbiddenError,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    SessionRecord,
    UserRecord,
)
from app.domain.repository import UnitOfWork

LOGIN_RATE_LIMIT = 30
WRITE_RATE_LIMIT = 120
RATE_WINDOW_SECONDS = 60


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def is_loopback_client(host: str | None) -> bool:
    if not host:
        return False
    normalized = host.strip()
    if normalized in ("localhost", "testclient"):
        return True
    try:
        return ip_address(normalized).is_loopback
    except ValueError:
        return False


class SlidingWindowRateLimiter:
    def __init__(self, clock: Clock, limit: int, window_seconds: int = RATE_WINDOW_SECONDS) -> None:
        self._clock = clock
        self._limit = limit
        self._window_seconds = window_seconds
        self._buckets: dict[str, deque[datetime]] = {}
        self._lock = Lock()

    def check_and_consume(self, key: str) -> None:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=self._window_seconds)
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._limit:
                oldest = bucket[0]
                remaining = (oldest + timedelta(seconds=self._window_seconds) - now).total_seconds()
                retry_after = max(1, math.ceil(remaining))
                raise RateLimitExceededError(
                    "RATE_LIMITED",
                    "Превышено допустимое число запросов. Повторите попытку позже.",
                    retry_after_seconds=retry_after,
                )
            bucket.append(now)


@dataclass(frozen=True)
class AuthenticatedContext:
    user: UserRecord
    scope: AccessScope
    session: SessionRecord
    snapshot: ReadSnapshot


def can_sign_in(user: UserRecord, snapshot: ReadSnapshot) -> bool:
    if not user.active or user.archived_at is not None:
        return False
    if user.role_code == RoleCode.NETWORK_OWNER:
        return any(item.id == user.network_id for item in snapshot.networks)
    if user.role_code == RoleCode.ENGINEER:
        return bool(build_access_scope(user, snapshot).allowed_branch_ids)
    return user.role_code == RoleCode.EMPLOYEE and any(
        item.id == user.primary_branch_id and item.archived_at is None for item in snapshot.branches
    )


class AuthService:
    def __init__(
        self,
        uow: UnitOfWork,
        clock: Clock,
        login_limiter: SlidingWindowRateLimiter,
    ) -> None:
        self._uow = uow
        self._clock = clock
        self._login_limiter = login_limiter

    def list_demo_users(
        self,
        *,
        demo_mode: bool,
        client_host: str | None,
    ) -> list[tuple[UserRecord, str]]:
        if not demo_mode:
            raise ForbiddenError("DEMO_DISABLED", "Демонстрационный вход отключён.")
        if not is_loopback_client(client_host):
            raise ForbiddenError("LOOPBACK_ONLY", "Демо-режим доступен только с локального хоста.")
        snapshot = self._uow.read_snapshot()
        return [
            (user, build_scope_label(user, snapshot))
            for user in snapshot.users
            if can_sign_in(user, snapshot)
        ]

    def create_demo_session(
        self,
        *,
        user_id: UUID,
        demo_mode: bool,
        client_host: str | None,
        request_id: UUID,
        session_ttl_hours: int,
    ) -> tuple[str, UserRecord, datetime]:
        if not demo_mode:
            raise ForbiddenError("DEMO_DISABLED", "Демонстрационный вход отключён.")
        if not is_loopback_client(client_host):
            raise ForbiddenError("LOOPBACK_ONLY", "Демо-режим доступен только с локального хоста.")

        self._login_limiter.check_and_consume(client_host or "unknown")
        now = self._clock.now()
        expires_at = now + timedelta(hours=session_ttl_hours)
        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_session_token(raw_token)

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            user = next(
                (item for item in snap.users if item.id == user_id and can_sign_in(item, snap)),
                None,
            )
            if user is None:
                raise NotFoundError("USER_NOT_FOUND", "Демо-пользователь не найден или отключён.")

            system_scope = AccessScope(
                user_id=user.id,
                role_code=None,
                scope_revision=user.version,
                is_global=True,
                allowed_region_ids=frozenset(),
                allowed_branch_ids=frozenset(),
                primary_branch_id=None,
            )
            for existing in tx.sessions.list(system_scope):
                if existing.expires_at <= now and existing.revoked_at is None:
                    tx.sessions.update(
                        replace(existing, revoked_at=now, updated_at=now),
                        system_scope,
                        expected_version=existing.version,
                    )

            session_id = uuid4()
            session_record = SessionRecord(
                id=session_id,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                token_hash=token_hash,
                user_id=user.id,
                expires_at=expires_at,
                revoked_at=None,
            )
            tx.sessions.add(session_record, system_scope)
            tx.append_audit(
                AuditRecord(
                    id=uuid4(),
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    actor_id=user.id,
                    action="auth.demo_session.create",
                    entity_type="session",
                    entity_id=session_id,
                    before=None,
                    after={
                        "user_id": str(user.id),
                        "role_code": user.role_code.value,
                        "session_id": str(session_id),
                    },
                    request_id=request_id,
                    timestamp=now,
                )
            )
            tx.commit()

        return raw_token, user, expires_at

    def authenticate_session(self, raw_token: str | None) -> AuthenticatedContext:
        if not raw_token or not raw_token.strip():
            raise UnauthorizedError("UNAUTHORIZED", "Требуется вход в систему.")

        token_hash = hash_session_token(raw_token.strip())
        now = self._clock.now()
        snapshot = self._uow.read_snapshot()

        session = next((item for item in snapshot.sessions if item.token_hash == token_hash), None)
        if (
            session is None
            or session.archived_at is not None
            or session.revoked_at is not None
            or session.expires_at <= now
        ):
            raise UnauthorizedError("UNAUTHORIZED", "Сессия недействительна или истекла.")

        user = next((item for item in snapshot.users if item.id == session.user_id), None)
        if user is None or not can_sign_in(user, snapshot):
            raise UnauthorizedError("UNAUTHORIZED", "Учётная запись пользователя недоступна.")

        scope = build_access_scope(user, snapshot)
        return AuthenticatedContext(
            user=user,
            scope=scope,
            session=session,
            snapshot=snapshot,
        )

    def logout(self, raw_token: str | None, *, request_id: UUID) -> None:
        if not raw_token or not raw_token.strip():
            raise UnauthorizedError("UNAUTHORIZED", "Требуется вход в систему.")

        token_hash = hash_session_token(raw_token.strip())
        now = self._clock.now()

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            session = next((item for item in snap.sessions if item.token_hash == token_hash), None)
            if (
                session is None
                or session.archived_at is not None
                or session.revoked_at is not None
                or session.expires_at <= now
            ):
                raise UnauthorizedError("UNAUTHORIZED", "Сессия недействительна или истекла.")

            user = next((item for item in snap.users if item.id == session.user_id), None)
            if user is None or not can_sign_in(user, snap):
                raise UnauthorizedError("UNAUTHORIZED", "Учётная запись пользователя недоступна.")

            system_scope = AccessScope(
                user_id=user.id,
                role_code=None,
                scope_revision=user.version,
                is_global=True,
                allowed_region_ids=frozenset(),
                allowed_branch_ids=frozenset(),
                primary_branch_id=None,
            )
            tx.sessions.update(
                replace(session, revoked_at=now, updated_at=now),
                system_scope,
                expected_version=session.version,
            )
            tx.append_audit(
                AuditRecord(
                    id=uuid4(),
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    actor_id=user.id,
                    action="auth.session.revoke",
                    entity_type="session",
                    entity_id=session.id,
                    before={"revoked_at": None},
                    after={"session_id": str(session.id)},
                    request_id=request_id,
                    timestamp=now,
                )
            )
            tx.commit()
