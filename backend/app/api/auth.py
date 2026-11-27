from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import (
    get_app_settings,
    get_auth_service,
    get_current_auth,
    get_write_limiter,
)
from app.config import Settings
from app.schemas.auth import (
    DemoUserDTO,
    DemoUsersDTO,
    LoginRequestDTO,
    SessionDTO,
    UserDTO,
)
from app.services.auth import (
    AuthenticatedContext,
    AuthService,
    SlidingWindowRateLimiter,
)

router = APIRouter(prefix="/api/v1")


@router.get(
    "/auth/demo-users",
    response_model=DemoUsersDTO,
    operation_id="demoUsers",
    summary="Список демонстрационных учётных записей",
)
def get_demo_users(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> DemoUsersDTO:
    client_host = request.client.host if request.client else None
    items = auth_service.list_demo_users(
        demo_mode=settings.demo_mode,
        client_host=client_host,
    )
    return DemoUsersDTO(
        items=[
            DemoUserDTO(
                id=user.id,
                display_name=user.display_name,
                role_code=user.role_code,
                scope_label=scope_label,
            )
            for user, scope_label in items
        ]
    )


@router.post(
    "/auth/demo-session",
    response_model=SessionDTO,
    operation_id="demoLogin",
    summary="Вход под выбранным демо-пользователем",
)
def post_demo_session(
    payload: LoginRequestDTO,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_app_settings)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
) -> SessionDTO:
    client_host = request.client.host if request.client else None
    raw_token, user, expires_at = auth_service.create_demo_session(
        user_id=payload.user_id,
        demo_mode=settings.demo_mode,
        client_host=client_host,
        request_id=request.state.request_id,
        session_ttl_hours=settings.session_ttl_hours,
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    return SessionDTO(user=UserDTO.from_record(user), expires_at=expires_at)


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
    )
    return out
