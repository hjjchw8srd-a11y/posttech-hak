import hashlib
import math
import secrets
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import Lock
from uuid import UUID, uuid4

from app.api.errors import RateLimitExceededError, UnauthorizedError
from app.domain.access import invalidate_user_sessions_and_previews
from app.domain.access_scope import AccessScope, build_access_scope
from app.domain.clock import Clock
from app.domain.common import (
    AuditRecord,
    NotFoundError,
    ReadSnapshot,
    RoleCode,
    SessionRecord,
    UserRecord,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork, UnitOfWorkTransaction
from app.services.passwords import hash_password, normalize_login, verify_password

LOGIN_RATE_LIMIT = 30
WRITE_RATE_LIMIT = 120
RATE_WINDOW_SECONDS = 60


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def internal_user_scope(user: UserRecord) -> AccessScope:
    return AccessScope(
        user_id=user.id,
        role_code=None,
        scope_revision=user.version,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )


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

    def login(
        self,
        *,
        login: str,
        password: str,
        client_host: str | None,
        request_id: UUID,
        session_ttl_hours: int,
    ) -> tuple[str, UserRecord, datetime]:
        self._login_limiter.check_and_consume(client_host or "unknown")
        normalized = normalize_login(login)
        snapshot = self._uow.read_snapshot()
        candidate = next((user for user in snapshot.users if user.login == normalized), None)
        expected_hash = candidate.password_hash if candidate else None
        denied = UnauthorizedError("INVALID_CREDENTIALS", "Неверный логин или пароль.")
        if not verify_password(password, expected_hash) or candidate is None:
            raise denied

        with self._uow.transaction() as tx:
            snap = tx.snapshot()
            user = tx.users.get(candidate.id, internal_user_scope(candidate))
            if (
                user is None or user.login != normalized or user.password_hash != expected_hash
                or not can_sign_in(user, snap)
            ):
                raise denied
            result = self._issue_session(
                tx, user, self._clock.now(), request_id, session_ttl_hours
            )
            tx.commit()
        return result

    def login_demo(
        self,
        *,
        user_id: UUID,
        role_code: RoleCode,
        initial_login: str,
        initial_password: str,
        client_host: str | None,
        request_id: UUID,
        session_ttl_hours: int,
    ) -> tuple[str, UserRecord, datetime]:
        self._login_limiter.check_and_consume(client_host or "unknown")
        with self._uow.transaction() as tx:
            snapshot = tx.snapshot()
            if not snapshot.is_demo:
                raise NotFoundError("DEMO_LOGIN_DISABLED", "Демонстрационный вход отключён.")
            user = next((item for item in snapshot.users if item.id == user_id), None)
            unavailable = NotFoundError(
                "DEMO_ROLE_UNAVAILABLE", "Демонстрационная роль недоступна."
            )
            if (
                user is None or user.role_code != role_code
                or user.must_change_password or not can_sign_in(user, snapshot)
            ):
                raise unavailable
            if not user.password_hash:
                if user.login or any(item.login == initial_login for item in snapshot.users):
                    raise unavailable
                user = tx.users.update(
                    replace(
                        user, login=initial_login, password_hash=hash_password(initial_password),
                    ),
                    internal_user_scope(user),
                    expected_version=user.version,
                )
            result = self._issue_session(
                tx, user, self._clock.now(), request_id, session_ttl_hours
            )
            tx.commit()
        return result

    def _issue_session(
        self,
        tx: UnitOfWorkTransaction,
        user: UserRecord,
        now: datetime,
        request_id: UUID,
        session_ttl_hours: int,
    ) -> tuple[str, UserRecord, datetime]:
        expires_at = now + timedelta(hours=session_ttl_hours)
        raw_token = secrets.token_urlsafe(32)
        system_scope = internal_user_scope(user)
        for existing in tx.sessions.list(system_scope):
            if existing.expires_at <= now and existing.revoked_at is None:
                tx.sessions.update(
                    replace(existing, revoked_at=now, updated_at=now),
                    system_scope,
                    expected_version=existing.version,
                )

        session = SessionRecord(
            id=uuid4(), version=1, created_at=now, updated_at=now, archived_at=None,
            token_hash=hash_session_token(raw_token), user_id=user.id,
            expires_at=expires_at, revoked_at=None, password_verified=True,
        )
        tx.sessions.add(session, system_scope)
        tx.append_audit(
            AuditRecord(
                id=uuid4(), version=1, created_at=now, updated_at=now, archived_at=None,
                actor_id=user.id, action="auth.session.create", entity_type="session",
                entity_id=session.id, before=None,
                after={"user_id": str(user.id), "role_code": user.role_code.value,
                       "session_id": str(session.id)},
                request_id=request_id, timestamp=now,
            )
        )
        return raw_token, user, expires_at

    def authenticate_session(self, raw_token: str | None) -> AuthenticatedContext:
        if not raw_token:
            raise UnauthorizedError("UNAUTHORIZED", "Требуется вход в систему.")
        return self._authenticate(raw_token, self._uow.read_snapshot(), self._clock.now())

    @staticmethod
    def _authenticate(
        raw_token: str | None, snapshot: ReadSnapshot, now: datetime,
    ) -> AuthenticatedContext:
        if not raw_token or not raw_token.strip():
            raise UnauthorizedError("UNAUTHORIZED", "Требуется вход в систему.")

        token_hash = hash_session_token(raw_token.strip())

        session = next((item for item in snapshot.sessions if item.token_hash == token_hash), None)
        if (
            session is None
            or not session.password_verified
            or session.archived_at is not None
            or session.revoked_at is not None
            or session.expires_at <= now
        ):
            raise UnauthorizedError("UNAUTHORIZED", "Сессия недействительна или истекла.")

        user = next((item for item in snapshot.users if item.id == session.user_id), None)
        if user is None or not user.password_hash or not can_sign_in(user, snapshot):
            raise UnauthorizedError("UNAUTHORIZED", "Учётная запись пользователя недоступна.")

        scope = build_access_scope(user, snapshot)
        return AuthenticatedContext(
            user=user,
            scope=scope,
            session=session,
            snapshot=snapshot,
        )

    def change_password(
        self,
        raw_token: str | None,
        *,
        current_password: str,
        new_password: str,
        request_id: UUID,
        session_ttl_hours: int,
    ) -> tuple[str, UserRecord, datetime]:
        auth = self.authenticate_session(raw_token)
        expected_hash = auth.user.password_hash
        if not verify_password(current_password, expected_hash):
            raise ValidationDomainError("INCORRECT_PASSWORD", "Неверный текущий пароль.")
        if new_password == current_password:
            raise ValidationDomainError("PASSWORD_UNCHANGED", "Укажите новый пароль.")
        new_hash = hash_password(new_password)

        with self._uow.transaction() as tx:
            now = self._clock.now()
            current = self._authenticate(raw_token, tx.snapshot(), now).user
            if current.password_hash != expected_hash:
                raise UnauthorizedError("UNAUTHORIZED", "Сессия недействительна или истекла.")
            updated = tx.users.update(
                replace(
                    current, password_hash=new_hash, must_change_password=False, updated_at=now,
                ),
                internal_user_scope(current),
                expected_version=current.version,
            )
            invalidate_user_sessions_and_previews(tx, current.id, now)
            tx.append_audit(
                AuditRecord(
                    id=uuid4(), version=1, created_at=now, updated_at=now, archived_at=None,
                    actor_id=current.id, action="auth.password.change", entity_type="user",
                    entity_id=current.id, before=None, after=None,
                    request_id=request_id, timestamp=now,
                )
            )
            result = self._issue_session(tx, updated, now, request_id, session_ttl_hours)
            tx.commit()
        return result

    def logout(self, raw_token: str | None, *, request_id: UUID) -> None:
        now = self._clock.now()

        with self._uow.transaction() as tx:
            auth = self._authenticate(raw_token, tx.snapshot(), now)
            user, session = auth.user, auth.session
            tx.sessions.update(
                replace(session, revoked_at=now, updated_at=now),
                internal_user_scope(user),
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
