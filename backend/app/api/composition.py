from fastapi import FastAPI

from app.api.auth import router as auth_router
from app.api.errors import register_domain_exception_handlers
from app.api.routes.analytics import router as analytics_router
from app.api.routes.branches import router as branches_router
from app.api.routes.catalogs import router as catalogs_router
from app.api.routes.custom_fields import router as custom_fields_router
from app.api.routes.engineering import router as engineering_router
from app.api.routes.exports import router as exports_router
from app.api.routes.imports import router as imports_router
from app.api.routes.leaderboard import router as leaderboard_router
from app.api.routes.maintenance import router as maintenance_router
from app.api.routes.media import router as media_router
from app.api.routes.network_map import router as network_map_router
from app.api.routes.receipts import router as receipts_router
from app.api.routes.resources import router as resources_router
from app.api.routes.service_requests import router as service_requests_router
from app.api.routes.telemetry import router as telemetry_router
from app.api.routes.users import router as users_router
from app.api.routes.zont import router as zont_router
from app.config import Settings
from app.domain.clock import Clock, SystemClock
from app.seed.demo_users import ensure_demo_engineer, sync_demo_credentials
from app.seed.equipment_types import ensure_equipment_types
from app.services.leaderboard import AnalyticsReportingService
from app.storage.codec import decode_snapshot_bytes
from app.storage.dataset_base import DATASET_ARCHIVE_NAME, DATASET_SEED_VERSION, DatasetBase
from app.storage.json_uow import JsonUnitOfWork
from app.storage.ops_metadata_runtime import OpsMetadataRuntime
from app.storage.postgres_credentials import PostgresCredentialStore
from app.storage.postgres_uow import PostgresUnitOfWork

API_V1_ROUTERS = (
    zont_router,
    network_map_router,
    auth_router,
    service_requests_router,
    engineering_router,
    telemetry_router,
    users_router,
    branches_router,
    catalogs_router,
    custom_fields_router,
    media_router,
    resources_router,
    maintenance_router,
    imports_router,
    receipts_router,
    exports_router,
    analytics_router,
    leaderboard_router,
)


def storage_for(settings: Settings, clock: Clock) -> JsonUnitOfWork:
    if settings.storage_backend == "postgres":
        return PostgresUnitOfWork(
            settings.auth_database_dsn.get_secret_value(),
            settings.ops_database_dsn.get_secret_value(), clock=clock,
            allow_demo=settings.demo_mode,
        )
    assert settings.state_file is not None
    dataset_index = settings.dataset_index
    if dataset_index is None:
        adjacent_index = settings.state_file.with_name(DATASET_ARCHIVE_NAME)
        if adjacent_index.is_file():
            if settings.ops_metadata_runtime:
                dataset_index = adjacent_index
            elif settings.state_file.is_file():
                stored = decode_snapshot_bytes(settings.state_file.read_bytes())
                if stored.seed_version == DATASET_SEED_VERSION:
                    dataset_index = adjacent_index
    runtime = None
    if settings.ops_metadata_runtime:
        assert settings.ops_metadata_dsn is not None
        runtime = OpsMetadataRuntime(
            settings.ops_metadata_dsn.get_secret_value(),
            settings.state_file,
        )
    return JsonUnitOfWork(
        settings.state_file,
        clock=clock,
        dataset_base=DatasetBase(dataset_index) if dataset_index else None,
        ops_metadata=runtime,
        credentials=PostgresCredentialStore(
            settings.auth_database_dsn.get_secret_value(), settings.state_file
        )
        if settings.auth_database_dsn else None,
    )


def compose_application(application: FastAPI, settings: Settings) -> None:
    if settings.media_dir is not None:
        settings.media_dir.mkdir(parents=True, exist_ok=True)

    if getattr(application.state, "clock", None) is None:
        application.state.clock = SystemClock()
    uow = storage_for(settings, application.state.clock)
    if settings.storage_backend == "postgres":
        if settings.demo_mode:
            sync_demo_credentials(uow)
        else:
            uow.read_snapshot()
        application.state.uow = uow
        if getattr(application.state, "reporting_service", None) is None:
            application.state.reporting_service = AnalyticsReportingService()
        register_domain_exception_handlers(application)
        for router in API_V1_ROUTERS:
            application.include_router(router)
        return
    if settings.auth_database_dsn:
        uow.migrate_credentials()
    if settings.ops_metadata_runtime:
        uow.read_snapshot()
    if uow.dataset_base is not None or settings.ops_metadata_runtime or settings.auth_database_dsn:
        application.state.uow = uow
    if settings.state_file is not None and settings.state_file.is_file():
        seed_uow = getattr(application.state, "uow", None) or JsonUnitOfWork(settings.state_file)
        now = application.state.clock.now()
        ensure_equipment_types(seed_uow, now)
        if settings.demo_mode:
            ensure_demo_engineer(seed_uow, now)
            sync_demo_credentials(seed_uow)
    if getattr(application.state, "reporting_service", None) is None:
        application.state.reporting_service = AnalyticsReportingService()

    register_domain_exception_handlers(application)
    for router in API_V1_ROUTERS:
        application.include_router(router)
