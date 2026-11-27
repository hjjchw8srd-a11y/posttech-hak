from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request

from app.config import Settings
from app.domain.access import PermissionAction, authorize_role_action
from app.domain.clock import Clock, SystemClock
from app.domain.common import ForbiddenError, NotFoundError
from app.services.auth import (
    LOGIN_RATE_LIMIT,
    WRITE_RATE_LIMIT,
    AuthenticatedContext,
    AuthService,
    SlidingWindowRateLimiter,
)
from app.storage.json_uow import JsonUnitOfWork

ML_WRITE_ROUTES = {
    "/api/v1/branches/{branch_id}/source-data/readings/{reading_id}",
    "/api/v1/branches/{branch_id}/heat-operations/{month}/tasks",
    "/api/v1/branches/{branch_id}/heat-operations/{month}/claims/{episode_id}",
    "/api/v1/maintenance/source-heat/{task_id}/complete",
}


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_clock(request: Request) -> Clock:
    configured = getattr(request.app.state, "clock", None)
    if configured is not None:
        return configured
    return SystemClock()


def get_uow(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> JsonUnitOfWork:
    configured = getattr(request.app.state, "uow", None)
    if configured is not None:
        return configured
    assert settings.state_file is not None
    return JsonUnitOfWork(settings.state_file, clock=clock)


def get_login_limiter(
    request: Request,
    clock: Annotated[Clock, Depends(get_clock)],
) -> SlidingWindowRateLimiter:
    limiter = getattr(request.app.state, "login_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter(clock=clock, limit=LOGIN_RATE_LIMIT)
        request.app.state.login_limiter = limiter
    return limiter


def get_write_limiter(
    request: Request,
    clock: Annotated[Clock, Depends(get_clock)],
) -> SlidingWindowRateLimiter:
    limiter = getattr(request.app.state, "write_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter(clock=clock, limit=WRITE_RATE_LIMIT)
        request.app.state.write_limiter = limiter
    return limiter


def get_auth_service(
    uow: Annotated[JsonUnitOfWork, Depends(get_uow)],
    clock: Annotated[Clock, Depends(get_clock)],
    login_limiter: Annotated[SlidingWindowRateLimiter, Depends(get_login_limiter)],
) -> AuthService:
    return AuthService(uow=uow, clock=clock, login_limiter=login_limiter)


def get_current_auth(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> AuthenticatedContext:
    raw_token = request.cookies.get(settings.session_cookie_name)
    context = auth_service.authenticate_session(raw_token)
    request.state.auth = context
    if context.snapshot.ml_dataset is not None and request.method in {
        "POST", "PATCH", "PUT", "DELETE",
    } and getattr(request.scope.get("route"), "path", None) not in ML_WRITE_ROUTES:
        raise ForbiddenError("ML_SOURCE_READ_ONLY", "Данные исходного архива доступны для чтения.")
    if context.snapshot.ml_dataset is not None and (
        request.url.path in {"/api/v1/leaderboard", "/api/v1/leaderboard/methodology"}
        or request.url.path.startswith("/api/v1/exports/")
        or (
            request.url.path.startswith("/api/v1/analytics/")
            and request.url.path not in {
                "/api/v1/analytics/source-heat",
                "/api/v1/analytics/source-resource",
                "/api/v1/analytics/source-resource/export",
                "/api/v1/analytics/source-heat-finance",
            }
        )
    ):
        raise NotFoundError("SOURCE_DATA_UNAVAILABLE", "Для этих показателей архивных данных нет.")
    return context


def require_permission(action: PermissionAction) -> Callable[..., AuthenticatedContext]:
    def dependency(
        auth: Annotated[AuthenticatedContext, Depends(get_current_auth)],
    ) -> AuthenticatedContext:
        authorize_role_action(auth.scope, action)
        return auth

    return dependency


def enforce_write_rate_limit(
    auth: Annotated[AuthenticatedContext, Depends(get_current_auth)],
    write_limiter: Annotated[SlidingWindowRateLimiter, Depends(get_write_limiter)],
) -> AuthenticatedContext:
    write_limiter.check_and_consume(str(auth.user.id))
    return auth
