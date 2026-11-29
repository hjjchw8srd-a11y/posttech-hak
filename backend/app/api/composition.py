from fastapi import FastAPI

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.analytics import router as analytics_router
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.custom_fields import router as custom_fields_router
from app.api.routes.exports import router as exports_router
from app.api.routes.imports import router as imports_router
from app.api.routes.leaderboard import router as leaderboard_router
from app.api.routes.maintenance import router as maintenance_router
from app.api.routes.media import router as media_router
from app.api.routes.resources import router as resources_router
from app.api.routes.users import router as users_router
from app.config import Settings
from app.domain.clock import SystemClock
from app.services.leaderboard import AnalyticsReportingService
from app.storage.dataset_base import DatasetBase
from app.storage.json_uow import JsonUnitOfWork

API_V1_ROUTERS = (
    auth_router,
    users_router,
    branches_router,
    catalogs_router,
    custom_fields_router,
    media_router,
    resources_router,
    maintenance_router,
    imports_router,
    exports_router,
    analytics_router,
    leaderboard_router,
)


def compose_application(application: FastAPI, settings: Settings) -> None:
    if settings.media_dir is not None:
        settings.media_dir.mkdir(parents=True, exist_ok=True)

    if getattr(application.state, "clock", None) is None:
        application.state.clock = SystemClock()
    if settings.dataset_index is not None:
        assert settings.state_file is not None
        application.state.uow = JsonUnitOfWork(
            settings.state_file,
            clock=application.state.clock,
            dataset_base=DatasetBase(settings.dataset_index),
        )
    if getattr(application.state, "reporting_service", None) is None:
        application.state.reporting_service = AnalyticsReportingService()

    register_domain_exception_handlers(application)
    for router in API_V1_ROUTERS:
        application.include_router(router)
