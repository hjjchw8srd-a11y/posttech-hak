from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import (
    get_app_settings,
    get_auth_service,
    get_current_auth,
    get_write_limiter,
)
from app.config import Settings
from app.domain.common import NotFoundError, UserRecord
from app.schemas.auth import (
    ChangePasswordDTO,
    DemoLoginRequestDTO,
    LoginRequestDTO,
    SessionDTO,
    UserDTO,
)
from app.seed.demo_users import DEMO_ACCOUNTS, DEMO_PASSWORD
from app.services.auth import (
    AuthenticatedContext,
    AuthService,
    SlidingWindowRateLimiter,
)

router = APIRouter(prefix="/api/v1")


def session_response(
    request: Request, response: Response, settings: Settings,
    session: tuple[str, UserRecord, datetime],
) -> SessionDTO:
    raw_token, user, expires_at = session
    response.headers["Cache-Control"] = "private, no-store"
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return SessionDTO(
        user=UserDTO.from_record(user), expires_at=expires_at,
        must_change_password=user.must_change_password,
    )


@router.post(
    "/auth/session",
    response_model=SessionDTO,
    operation_id="login",
    summary="Вход по логину и паролю",
)
def post_session(
    payload: LoginRequestDTO,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> SessionDTO:
    client_host = request.client.host if request.client else None
    session = auth_service.login(
        login=payload.login,
        password=payload.password.get_secret_value(),
        client_host=client_host,
        request_id=request.state.request_id,
        session_ttl_hours=settings.session_ttl_hours,
    )
    return session_response(request, response, settings, session)


def get_demo_login_settings(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> Settings:
    if not settings.demo_mode or settings.zont_mode != "demo":
        raise NotFoundError("DEMO_LOGIN_DISABLED", "Демонстрационный вход отключён.")
    return settings


@router.post(
    "/auth/demo-session",
    response_model=SessionDTO,
    operation_id="demoLogin",
    summary="Вход в демонстрационную роль",
)
def post_demo_session(
    payload: DemoLoginRequestDTO,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_demo_login_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> SessionDTO:
    user_id, login = next(
        (identifier, login)
        for identifier, (role, login) in DEMO_ACCOUNTS.items()
        if role == payload.role_code
    )
    session = auth_service.login_demo(
        user_id=user_id,
        role_code=payload.role_code,
        initial_login=login,
        initial_password=DEMO_PASSWORD,
        client_host=request.client.host if request.client else None,
        request_id=request.state.request_id,
        session_ttl_hours=settings.session_ttl_hours,
    )
    return session_response(request, response, settings, session)


@router.put(
    "/auth/password", response_model=SessionDTO, operation_id="changePassword",
    summary="Сменить собственный пароль",
)
def change_password(
    payload: ChangePasswordDTO,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    write_limiter: Annotated[SlidingWindowRateLimiter, Depends(get_write_limiter)],
) -> SessionDTO:
    raw_token = request.cookies.get(settings.session_cookie_name)
    auth = auth_service.authenticate_session(raw_token)
    write_limiter.check_and_consume(str(auth.user.id))
    session = auth_service.change_password(
        raw_token,
        current_password=payload.current_password.get_secret_value(),
        new_password=payload.new_password.get_secret_value(),
        request_id=request.state.request_id,
        session_ttl_hours=settings.session_ttl_hours,
    )
    return session_response(request, response, settings, session)


@router.get(
    "/auth/me",
    response_model=UserDTO,
    operation_id="currentUser",
    summary="Текущий авторизованный пользователь",
)
def get_current_user(
    response: Response,
    auth: Annotated[AuthenticatedContext, Depends(get_current_auth)],
) -> UserDTO:
    response.headers["ETag"] = f'"{auth.user.version}"'
    response.headers["Cache-Control"] = "private, no-store"
    return UserDTO.from_record(auth.user)


@router.delete(
    "/auth/session",
    status_code=204,
    operation_id="logout",
    summary="Завершение текущей сессии",
)
def delete_session(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    write_limiter: Annotated[SlidingWindowRateLimiter, Depends(get_write_limiter)],
) -> Response:
    raw_token = request.cookies.get(settings.session_cookie_name)
    auth = auth_service.authenticate_session(raw_token)
    write_limiter.check_and_consume(str(auth.user.id))
    auth_service.logout(raw_token, request_id=request.state.request_id)
    out = Response(status_code=204)
    out.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return out
