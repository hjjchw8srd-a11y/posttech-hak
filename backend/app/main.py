import asyncio
import logging
import uuid
from contextlib import asynccontextmanager, suppress
from typing import Literal

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.composition import compose_application, storage_for
from app.api.routes.telemetry import INGRESS_PATH, store_for
from app.config import Settings, build_settings
from app.services.zont_monitoring import MonitoringService

UNSAFE_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
LOGGER = logging.getLogger(__name__)
TELEMETRY_TICK_SECONDS = 10


@asynccontextmanager
async def lifespan(application: FastAPI):
    store = store_for(application.state.settings)
    settings = application.state.settings
    if getattr(application.state, "uow", None) is None:
        application.state.uow = storage_for(settings, application.state.clock)

    def tick():
        store.tick(application.state.clock.now())
        if settings.zont_scheduler_enabled and (
            settings.storage_backend == "postgres" or settings.state_file.is_file()
        ):
            if not hasattr(application.state, "zont_monitoring"):
                application.state.zont_monitoring = MonitoringService(
                    settings, application.state.uow, application.state.clock,
                )
            application.state.zont_monitoring.run(scheduled=True)
            application.state.zont_monitoring.run(kind="analysis", scheduled=True)

    async def monitor():
        while True:
            try:
                await run_in_threadpool(tick)
            except Exception:
                LOGGER.exception("Не удалось обновить состояние телеметрии")
            await asyncio.sleep(TELEMETRY_TICK_SECONDS)

    worker = asyncio.create_task(monitor())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    message: str


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: list[ErrorDetail]
    request_id: uuid.UUID


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorBody


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    is_demo: bool


def resolve_request_id(raw_value: str | None) -> uuid.UUID:
    if raw_value:
        try:
            return uuid.UUID(raw_value)
        except ValueError:
            return uuid.uuid4()
    return uuid.uuid4()


def build_error_response(
    status_code: int,
    code: str,
    message: str,
    request_id: uuid.UUID,
    details: list[ErrorDetail] | None = None,
) -> JSONResponse:
    payload = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=message,
            details=details or [],
            request_id=request_id,
        )
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers={"X-Request-ID": str(request_id)},
    )


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    active_settings = custom_settings if custom_settings is not None else build_settings()

    application = FastAPI(
        title="Почта. Энергоконтроль",
        version="1.0.0",
        description="Локальный REST API для учёта ресурсов и энергоэффективности отделений.",
        lifespan=lifespan,
    )
    application.state.settings = active_settings

    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "If-Match",
            "Idempotency-Key",
            "X-Request-ID",
            "Authorization",
        ],
        expose_headers=["ETag", "X-Request-ID", "Retry-After"],
    )

    @application.middleware("http")
    async def request_context_and_origin_guard(
        request: Request,
        call_next,
    ) -> Response:
        request_id = resolve_request_id(request.headers.get("X-Request-ID"))
        request.state.request_id = request_id

        if request.method in UNSAFE_HTTP_METHODS:
            origin = request.headers.get("Origin")
            normalized_origin = origin.rstrip("/") if origin else None
            machine_ingress = (
                request.method == "POST" and request.url.path == INGRESS_PATH and origin is None
            )
            if (
                not machine_ingress
                and normalized_origin not in request.app.state.settings.allowed_origins
            ):
                return build_error_response(
                    status_code=403,
                    code="ORIGIN_FORBIDDEN",
                    message="Запрос отклонен: недопустимый источник Origin.",
                    request_id=request_id,
                )

        response = await call_next(request)
        response.headers["X-Request-ID"] = str(request_id)
        return response

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", uuid.uuid4())
        details = [
            ErrorDetail(
                field=".".join(str(part) for part in item.get("loc", ())) or "body",
                message="Некорректное значение параметра.",
            )
            for item in exc.errors()
        ]
        return build_error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Ошибка проверки входных данных.",
            request_id=request_id,
            details=details,
        )

    @application.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", uuid.uuid4())
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        message = (
            "Запрашиваемый ресурс не найден."
            if exc.status_code == 404
            else "Ошибка выполнения запроса."
        )
        return build_error_response(
            status_code=exc.status_code,
            code=code,
            message=message,
            request_id=request_id,
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_exception(
        request: Request,
        _exc: Exception,
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", uuid.uuid4())
        return build_error_response(
            status_code=500,
            code="INTERNAL_ERROR",
            message="Внутренняя ошибка сервера.",
            request_id=request_id,
        )

    api_v1_router = APIRouter(prefix="/api/v1")

    @api_v1_router.get(
        "/health",
        response_model=HealthResponse,
        operation_id="health",
        summary="Проверка состояния сервиса",
    )
    def get_health(request: Request) -> HealthResponse:
        if request.app.state.settings.storage_backend == "postgres":
            request.app.state.uow.check_connections()
        return HealthResponse(
            status="ok",
            is_demo=request.app.state.settings.demo_mode,
        )

    application.include_router(api_v1_router)
    compose_application(application, active_settings)
    return application


app = create_app()
