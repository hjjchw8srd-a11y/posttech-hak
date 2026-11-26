import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.domain.common import (
    ConflictError,
    DomainError,
    ForbiddenError,
    NotFoundError,
    SnapshotQuotaExceededError,
    StaleVersionError,
    StorageBusyError,
    StorageCorruptedError,
    ValidationDomainError,
)
from app.schemas.errors import ErrorBodyDTO, ErrorDetailDTO, ErrorEnvelopeDTO


class UnauthorizedError(DomainError):
    pass


class PreconditionRequiredError(DomainError):
    pass


class PayloadTooLargeError(DomainError):
    pass


class UnsupportedMediaTypeError(DomainError):
    pass


class RateLimitExceededError(DomainError):
    def __init__(self, code: str, message: str, retry_after_seconds: int) -> None:
        super().__init__(code, message)
        self.retry_after_seconds = max(1, retry_after_seconds)


def domain_error_status_code(exc: DomainError) -> int:
    if isinstance(exc, UnauthorizedError):
        return 401
    if isinstance(exc, ForbiddenError):
        return 403
    if isinstance(exc, NotFoundError):
        return 404
    if isinstance(exc, ConflictError):
        return 409
    if isinstance(exc, StaleVersionError):
        return 412
    if isinstance(exc, PayloadTooLargeError):
        return 413
    if isinstance(exc, UnsupportedMediaTypeError):
        return 415
    if isinstance(exc, ValidationDomainError):
        return 422
    if isinstance(exc, PreconditionRequiredError):
        return 428
    if isinstance(exc, RateLimitExceededError):
        return 429
    if isinstance(exc, StorageBusyError):
        return 503
    if isinstance(exc, SnapshotQuotaExceededError):
        return 507
    if isinstance(exc, StorageCorruptedError):
        return 500
    return 400


def build_domain_error_response(
    request: Request,
    exc: DomainError,
    details: list[ErrorDetailDTO] | None = None,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    if not isinstance(request_id, uuid.UUID):
        request_id = uuid.uuid4()
    status_code = domain_error_status_code(exc)
    payload = ErrorEnvelopeDTO(
        error=ErrorBodyDTO(
            code=exc.code,
            message=exc.message,
            details=details or [],
            request_id=request_id,
        )
    )
    headers = {"X-Request-ID": str(request_id)}
    if isinstance(exc, RateLimitExceededError):
        headers["Retry-After"] = str(exc.retry_after_seconds)
    elif isinstance(exc, StorageBusyError):
        headers["Retry-After"] = "1"
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(mode="json"),
        headers=headers,
    )


def register_domain_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def handle_domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return build_domain_error_response(request, exc)
