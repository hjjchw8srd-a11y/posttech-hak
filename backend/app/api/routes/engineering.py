from contextlib import suppress
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, File, Header, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse

from app.api.dependencies import (
    enforce_write_rate_limit,
    get_app_settings,
    get_clock,
    get_uow,
    require_permission,
)
from app.api.routes.catalogs import require_if_match
from app.config import Settings
from app.domain.access import PermissionAction
from app.domain.clock import Clock
from app.domain.common import ConflictError, ForbiddenError, NotFoundError, RoleCode, thaw_value
from app.schemas.engineering import (
    EngineeringBranchList,
    EngineeringDiagnosis,
    InspectionInput,
    InspectionView,
    PlanInput,
    PlanView,
    ProfileView,
    RecommendationSet,
    TechnicalProfile,
    VerifiedPlanEffect,
)
from app.schemas.improvements import (
    ClosureInput,
    ClosureResult,
    Estimate,
    EstimateInput,
    ImprovementCatalog,
    Money,
    Month,
)
from app.seed.improvement_catalog import CATALOG_VERSION, improvement_catalog
from app.services.auth import AuthenticatedContext
from app.services.engineering_closure import assess_closure
from app.services.engineering_plans import EngineeringPlansService
from app.services.media import (
    MAX_PHOTO_BYTES,
    MediaService,
    decode_and_reencode_jpeg,
    write_media_file_durably,
)
from app.services.technical_condition import (
    INSPECTION,
    TechnicalConditionService,
    engineering_branch,
    engineering_scope,
    write_record,
)
from app.storage.json_uow import JsonUnitOfWork

router = APIRouter(prefix="/api/v1/engineering", tags=["Техническое состояние"])
ReadAuth = Annotated[
    AuthenticatedContext,
    Depends(require_permission(PermissionAction.ENGINEERING_READ)),
]
WriteAuth = Annotated[
    AuthenticatedContext,
    Depends(require_permission(PermissionAction.ENGINEERING_WRITE)),
]
Uow = Annotated[JsonUnitOfWork, Depends(get_uow)]
ClockDep = Annotated[Clock, Depends(get_clock)]
WriteLimit = Annotated[AuthenticatedContext, Depends(enforce_write_rate_limit)]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]
Version = Annotated[str | None, Header(alias="If-Match")]
AppSettings = Annotated[Settings, Depends(get_app_settings)]


@router.get("/catalog", response_model=ImprovementCatalog, operation_id="improvementCatalog")
def catalog(_auth: ReadAuth):
    return ImprovementCatalog(version=CATALOG_VERSION, items=list(improvement_catalog().values()))


@router.get("/branches", response_model=EngineeringBranchList, operation_id="engineeringBranches")
def branches(
    auth: ReadAuth,
    uow: Uow,
    clock: ClockDep,
    q: Annotated[str, Query(max_length=120)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 12,
):
    return TechnicalConditionService(uow, uow.dataset_base).branches(
        auth, clock.now(), q, offset, limit
    )


@router.get(
    "/branches/{branch_id}/diagnosis",
    response_model=EngineeringDiagnosis,
    operation_id="engineeringDiagnosis",
)
def diagnosis(branch_id: UUID, month: Month, auth: ReadAuth, uow: Uow, clock: ClockDep):
    return TechnicalConditionService(uow, uow.dataset_base).diagnose(
        auth, branch_id, month, clock.now()
    )


@router.put(
    "/branches/{branch_id}/profile",
    response_model=ProfileView,
    operation_id="saveTechnicalProfile",
)
def profile(
    branch_id: UUID,
    payload: TechnicalProfile,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    response: Response,
    _: WriteLimit,
    version: Version = None,
):
    expected = 0 if version == '"0"' else require_if_match(version)
    view = TechnicalConditionService(uow, uow.dataset_base).save_profile(
        auth,
        branch_id,
        payload,
        expected,
        clock.now(),
    )
    response.headers["ETag"] = f'"{view.version}"'
    return view


@router.post(
    "/branches/{branch_id}/inspections",
    response_model=InspectionView,
    status_code=201,
    operation_id="saveEquipmentInspection",
)
def inspection(
    branch_id: UUID,
    payload: InspectionInput,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
):
    return TechnicalConditionService(uow, uow.dataset_base).save_inspection(
        auth,
        branch_id,
        payload,
        clock.now(),
        key,
    )


@router.post(
    "/branches/{branch_id}/inspections/{inspection_id}/photo",
    response_model=InspectionView,
    operation_id="attachInspectionPhoto",
)
def inspect_photo(
    branch_id: UUID,
    inspection_id: UUID,
    file: Annotated[UploadFile, File()],
    auth: WriteAuth,
    uow: Uow,
    settings: AppSettings,
    clock: ClockDep,
    _: WriteLimit,
):
    photo_id = uuid5(inspection_id, "photo")
    media_dir = settings.media_dir / "inspections"
    content = decode_and_reencode_jpeg(file.file.read(MAX_PHOTO_BYTES + 1))
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        scope = engineering_scope(auth, snapshot, PermissionAction.ENGINEERING_WRITE)
        branch = engineering_branch(snapshot, scope, branch_id)
        row = tx.engineering_records.get(inspection_id, scope, include_archived=False)
        if row is None or row.branch_id != branch.id or row.kind != INSPECTION:
            raise NotFoundError("NOT_FOUND", "Осмотр недоступен.")
        if row.author_id != scope.user_id and scope.role_code != RoleCode.NETWORK_OWNER:
            raise ForbiddenError(
                "FORBIDDEN", "Добавить фото может автор осмотра или владелец сети."
            )
        model = InspectionInput.model_validate(thaw_value(row.data))
        filename = f"{photo_id}.jpg"
        path = media_dir / filename
        if model.photo_id:
            if model.photo_id != photo_id or (path.is_file() and path.read_bytes() != content):
                raise ConflictError("INSPECTION_PHOTO_EXISTS", "К осмотру уже прикреплено фото.")
            if not path.is_file():
                write_media_file_durably(media_dir, filename, content)
            return InspectionView(id=row.id, inspection=model)
        path = write_media_file_durably(media_dir, filename, content)
        try:
            model.photo_id = photo_id
            write_record(
                tx, scope, branch, INSPECTION, model.model_dump(mode="json"), clock.now(), row
            )
            tx.commit()
        except Exception:
            with suppress(OSError):
                path.unlink()
            raise
        return InspectionView(id=row.id, inspection=model)


@router.get(
    "/branches/{branch_id}/inspections/{inspection_id}/photo",
    response_class=FileResponse,
    operation_id="getInspectionPhoto",
    responses={
        200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def read_inspect_photo(
    branch_id: UUID, inspection_id: UUID, auth: ReadAuth, uow: Uow, settings: AppSettings
):
    scope = engineering_scope(auth, auth.snapshot, PermissionAction.ENGINEERING_READ)
    engineering_branch(auth.snapshot, scope, branch_id)
    row = next(
        (
            r
            for r in auth.snapshot.engineering_records
            if r.id == inspection_id
            and r.branch_id == branch_id
            and r.kind == INSPECTION
            and r.archived_at is None
        ),
        None,
    )
    if row is None or not row.data.get("photo_id"):
        raise NotFoundError("NOT_FOUND", "Фото осмотра недоступно.")
    photo_id = UUID(row.data["photo_id"])
    if photo_id != uuid5(inspection_id, "photo"):
        content = MediaService(uow, settings.media_dir).get_photo_bytes(auth, photo_id)
        return Response(
            content, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"}
        )
    path = settings.media_dir / "inspections" / f"{photo_id}.jpg"
    if not path.is_file():
        raise NotFoundError("NOT_FOUND", "Фото осмотра недоступно.")
    return FileResponse(
        path, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"}
    )


@router.post(
    "/branches/{branch_id}/estimate",
    response_model=Estimate,
    operation_id="estimateImprovements",
)
def estimate(
    branch_id: UUID,
    month: Month,
    payload: EstimateInput,
    auth: ReadAuth,
    uow: Uow,
    _: WriteLimit,
):
    return TechnicalConditionService(uow, uow.dataset_base).estimate(
        auth, branch_id, payload, month
    )


@router.get(
    "/branches/{branch_id}/recommendations",
    response_model=RecommendationSet,
    operation_id="listImprovementRecommendations",
)
def recommendations(
    branch_id: UUID,
    month: Month,
    auth: ReadAuth,
    uow: Uow,
    clock: ClockDep,
    budget_rub: Money | None = None,
):
    return TechnicalConditionService(uow, uow.dataset_base).recommend(
        auth,
        branch_id,
        month,
        clock.now(),
        budget_rub,
    )


@router.get(
    "/branches/{branch_id}/plans",
    response_model=list[PlanView],
    operation_id="listEngineeringPlans",
)
def plans(branch_id: UUID, auth: ReadAuth, uow: Uow):
    return EngineeringPlansService(uow, uow.dataset_base).list(auth, branch_id)


@router.post(
    "/branches/{branch_id}/plans",
    response_model=PlanView,
    status_code=201,
    operation_id="createEngineeringPlan",
)
def create_plan(
    branch_id: UUID,
    payload: PlanInput,
    request: Request,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
):
    return EngineeringPlansService(uow, uow.dataset_base).save(
        auth,
        branch_id,
        payload,
        clock.now(),
        key,
        request.state.request_id,
    )


@router.put(
    "/branches/{branch_id}/plans/{plan_id}",
    response_model=PlanView,
    operation_id="updateEngineeringPlan",
)
def update_plan(
    branch_id: UUID,
    plan_id: UUID,
    payload: PlanInput,
    request: Request,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
    version: Version = None,
):
    return EngineeringPlansService(uow, uow.dataset_base).save(
        auth,
        branch_id,
        payload,
        clock.now(),
        key,
        request.state.request_id,
        plan_id,
        require_if_match(version),
    )


@router.post(
    "/branches/{branch_id}/plans/{plan_id}/submit",
    response_model=PlanView,
    operation_id="submitEngineeringPlan",
)
def submit_plan(
    branch_id: UUID,
    plan_id: UUID,
    request: Request,
    auth: WriteAuth,
    uow: Uow,
    clock: ClockDep,
    key: Key,
    _: WriteLimit,
    version: Version = None,
):
    return EngineeringPlansService(uow, uow.dataset_base).submit(
        auth,
        branch_id,
        plan_id,
        clock.now(),
        key,
        request.state.request_id,
        require_if_match(version),
    )


@router.get(
    "/branches/{branch_id}/plans/{plan_id}/effect",
    response_model=VerifiedPlanEffect,
    operation_id="engineeringPlanEffect",
)
def effect(branch_id: UUID, plan_id: UUID, auth: ReadAuth, uow: Uow, clock: ClockDep):
    return EngineeringPlansService(uow, uow.dataset_base).effect(
        auth, branch_id, plan_id, clock.now()
    )


@router.post(
    "/branches/{branch_id}/closure-assessment",
    response_model=ClosureResult,
    operation_id="engineeringClosureAssessment",
)
def closure(
    branch_id: UUID,
    payload: ClosureInput,
    auth: ReadAuth,
    uow: Uow,
    clock: ClockDep,
    _: WriteLimit,
):
    return assess_closure(auth, branch_id, payload, clock.now(), uow.dataset_base)
