import csv
import io
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import openpyxl
from openpyxl.cell.cell import Cell

from app.domain.access import (
    PermissionAction,
    authorize_role_action,
    resolve_scoped_branch_ids,
)
from app.domain.calculations import parse_month_ym
from app.domain.clock import format_utc_datetime
from app.domain.common import (
    StorageBusyError,
    TaskStatus,
    ValidationDomainError,
)
from app.domain.reporting import (
    ReportColumn,
    ReportColumnKind,
    ReportingService,
    ReportQuery,
    ReportTable,
)
from app.domain.repository import UnitOfWork
from app.services.auth import AuthenticatedContext
from app.services.branches import BranchesService
from app.services.maintenance import MaintenanceService
from app.services.resources import ResourcesService

ExportDataset = Literal["branches", "readings", "tasks", "consumption", "leaderboard"]
ExportFormat = Literal["csv", "xlsx"]
LeaderboardLevel = Literal["country", "region", "city"]
LeaderboardMetric = Literal[
    "intensity_area",
    "intensity_visitors",
    "reduction_pct",
    "deviation_pct",
]
LeaderboardDirection = Literal["leaders", "attention"]

EXPORT_MAX_ROWS = 10_000
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")
SAFE_ASCII_RE = re.compile(r"[^A-Za-z0-9._-]+")
DATASET_LABELS_RU: dict[ExportDataset, str] = {
    "branches": "отделения",
    "readings": "показания",
    "tasks": "работы",
    "consumption": "потребление",
    "leaderboard": "рейтинг",
}


@dataclass(frozen=True)
class ExportPayload:
    content: bytes
    media_type: str
    content_disposition: str


def _sanitize_text_cell(value: str) -> str:
    if value.startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def _format_decimal_plain(value: object) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    rendered = format(dec, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered == "-0":
        rendered = "0"
    return rendered


def _format_csv_cell(value: object, kind: ReportColumnKind) -> str:
    if value is None:
        return ""
    if kind == "decimal":
        plain = _format_decimal_plain(value)
        if plain is not None:
            return plain
        return _sanitize_text_cell(str(value))
    if kind == "integer":
        if not isinstance(value, bool):
            try:
                int_val = value if isinstance(value, int) else int(str(value).strip())
                return str(int_val)
            except ValueError:
                pass
        return _sanitize_text_cell(str(value))
    if kind == "boolean":
        if isinstance(value, bool):
            return "true" if value else "false"
        return _sanitize_text_cell(str(value))
    return _sanitize_text_cell(str(value))


def _render_csv(table: ReportTable) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=",", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    writer.writerow([_sanitize_text_cell(col.label) for col in table.columns])
    for row in table.rows:
        writer.writerow([_format_csv_cell(row.get(col.key), col.kind) for col in table.columns])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def _write_xlsx_cell(cell: Cell, value: object, kind: ReportColumnKind) -> None:
    if value is None:
        cell.value = None
        return
    if kind == "decimal" and not isinstance(value, bool):
        try:
            dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
            if dec.is_finite():
                cell.value = dec
                return
        except InvalidOperation:
            pass
    if kind == "integer" and not isinstance(value, bool):
        try:
            cell.value = value if isinstance(value, int) else int(str(value).strip())
            return
        except ValueError:
            pass
    if kind == "boolean":
        if isinstance(value, bool):
            cell.value = value
            return
        lowered = str(value).strip().lower()
        if lowered in ("true", "false"):
            cell.value = lowered == "true"
            return

    cell.value = _sanitize_text_cell(str(value))
    cell.data_type = "s"
    cell.number_format = "@"


def _render_xlsx(table: ReportTable, sheet_title: str) -> bytes:
    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        assert ws is not None
        ws.title = sheet_title[:31]
        for col_idx, col in enumerate(table.columns, start=1):
            header_cell = ws.cell(row=1, column=col_idx)
            header_cell.value = _sanitize_text_cell(col.label)
            header_cell.data_type = "s"
            header_cell.number_format = "@"

        for row_idx, row in enumerate(table.rows, start=2):
            for col_idx, col in enumerate(table.columns, start=1):
                cell = ws.cell(row=row_idx, column=col_idx)
                _write_xlsx_cell(cell, row.get(col.key), col.kind)

        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    finally:
        wb.close()


def _build_content_disposition(dataset: ExportDataset, fmt: ExportFormat, month: str | None) -> str:
    suffix = f"-{month}" if month else ""
    ascii_stem = SAFE_ASCII_RE.sub("_", f"pochta-{dataset}{suffix}").strip("._-") or "export"
    ascii_filename = f"{ascii_stem}.{fmt}"
    ru_label = DATASET_LABELS_RU[dataset]
    utf8_filename = f"почта-{ru_label}{suffix}.{fmt}"
    quoted_utf8 = quote(utf8_filename, safe="")
    return f'attachment; filename="{ascii_filename}"; filename*=UTF-8\'\'{quoted_utf8}'


def _assert_row_limit(total_rows: int) -> None:
    if total_rows > EXPORT_MAX_ROWS:
        raise ValidationDomainError(
            "EXPORT_LIMIT",
            f"Размер выгрузки превышает максимум ({EXPORT_MAX_ROWS} строк).",
        )


class ExportsService:
    def __init__(self, uow: UnitOfWork, reporting_service: ReportingService | None = None) -> None:
        self._uow = uow
        self._reporting_service = reporting_service

    def export_dataset(
        self,
        auth: AuthenticatedContext,
        *,
        dataset: ExportDataset,
        fmt: ExportFormat,
        month: str | None = None,
        resource_id: str | None = None,
        level: LeaderboardLevel | None = None,
        metric: LeaderboardMetric | None = None,
        cohort_branch_id: UUID | None = None,
        direction: LeaderboardDirection | None = None,
        q: str | None = None,
        sort: str | None = None,
        meter_id: UUID | None = None,
        status: TaskStatus | None = None,
        branch_id: UUID | None = None,
        region_id: UUID | None = None,
        settlement_id: UUID | None = None,
    ) -> ExportPayload:
        authorize_role_action(auth.scope, PermissionAction.EXPORT_READ)
        table = self._build_table(
            auth,
            dataset=dataset,
            month=month,
            resource_id=resource_id,
            level=level,
            metric=metric,
            cohort_branch_id=cohort_branch_id,
            direction=direction,
            q=q,
            sort=sort,
            meter_id=meter_id,
            status=status,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
        )
        _assert_row_limit(len(table.rows))

        if fmt == "csv":
            content = _render_csv(table)
            media_type = "text/csv; charset=utf-8"
        else:
            content = _render_xlsx(table, DATASET_LABELS_RU[dataset])
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

        return ExportPayload(
            content=content,
            media_type=media_type,
            content_disposition=_build_content_disposition(dataset, fmt, month),
        )

    def _build_table(
        self,
        auth: AuthenticatedContext,
        *,
        dataset: ExportDataset,
        month: str | None,
        resource_id: str | None,
        level: LeaderboardLevel | None,
        metric: LeaderboardMetric | None,
        cohort_branch_id: UUID | None,
        direction: LeaderboardDirection | None,
        q: str | None,
        sort: str | None,
        meter_id: UUID | None,
        status: TaskStatus | None,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
    ) -> ReportTable:
        if dataset == "branches":
            return self._build_branches_table(
                auth,
                region_id=region_id,
                settlement_id=settlement_id,
                branch_id=branch_id,
                q=q,
                sort=sort,
            )
        if dataset == "readings":
            return self._build_readings_table(
                auth,
                branch_id=branch_id,
                region_id=region_id,
                settlement_id=settlement_id,
                resource_id=resource_id,
                meter_id=meter_id,
                month=month,
                q=q,
                sort=sort,
            )
        if dataset == "tasks":
            return self._build_tasks_table(
                auth,
                branch_id=branch_id,
                region_id=region_id,
                settlement_id=settlement_id,
                status=status,
                q=q,
                sort=sort,
            )
        return self._build_reporting_table(
            auth,
            dataset=dataset,
            month=month,
            resource_id=resource_id,
            level=level,
            metric=metric,
            cohort_branch_id=cohort_branch_id,
            direction=direction,
            q=q,
            sort=sort,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
        )

    def _build_branches_table(
        self,
        auth: AuthenticatedContext,
        *,
        region_id: UUID | None,
        settlement_id: UUID | None,
        branch_id: UUID | None,
        q: str | None,
        sort: str | None,
    ) -> ReportTable:
        page = BranchesService(self._uow).list_branches(
            auth,
            region_id=region_id,
            settlement_id=settlement_id,
            branch_id=branch_id,
            q=q,
            sort=sort,
            limit=EXPORT_MAX_ROWS + 1,
            offset=0,
        )
        _assert_row_limit(page.total)
        snap = auth.snapshot
        regions_by_id = {r.id: r.name for r in snap.regions}
        settlements_by_id = {s.id: s for s in snap.settlements}
        branch_types_by_id = {bt.id: bt.name for bt in snap.branch_types}

        columns = [
            ReportColumn(key="id", label="ID", kind="text"),
            ReportColumn(key="postal_code", label="Индекс", kind="text"),
            ReportColumn(key="address", label="Адрес", kind="text"),
            ReportColumn(key="region_name", label="Регион", kind="text"),
            ReportColumn(key="settlement_name", label="Населённый пункт", kind="text"),
            ReportColumn(key="branch_type_name", label="Тип отделения", kind="text"),
            ReportColumn(key="timezone", label="Часовой пояс", kind="text"),
            ReportColumn(key="area_m2", label="Площадь, м2", kind="decimal"),
            ReportColumn(key="floors", label="Этажей", kind="integer"),
            ReportColumn(key="heating_kind", label="Отопление", kind="text"),
            ReportColumn(key="weekly_open_hours", label="Часы работы в неделю", kind="decimal"),
        ]
        rows: list[dict[str, str | int | bool | None]] = []
        for item in page.items:
            settlement = settlements_by_id.get(item.settlement_id)
            region_name = (
                regions_by_id.get(settlement.region_id) if settlement is not None else None
            )
            rows.append(
                {
                    "id": str(item.id),
                    "postal_code": item.postal_code,
                    "address": item.address,
                    "region_name": region_name,
                    "settlement_name": settlement.name if settlement is not None else None,
                    "branch_type_name": branch_types_by_id.get(item.branch_type_id),
                    "timezone": item.timezone,
                    "area_m2": _format_decimal_plain(item.area_m2),
                    "floors": item.floors,
                    "heating_kind": item.heating_kind.value,
                    "weekly_open_hours": _format_decimal_plain(item.weekly_open_hours),
                }
            )
        return ReportTable(
            columns=columns,
            rows=rows,
            source_revision=snap.revision,
            metadata={"dataset": "branches"},
        )

    def _build_readings_table(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        resource_id: str | None,
        meter_id: UUID | None,
        month: str | None,
        q: str | None,
        sort: str | None,
    ) -> ReportTable:
        page = ResourcesService(self._uow).list_readings(
            auth,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            resource_id=resource_id,
            meter_id=meter_id,
            month=month,
            q=q,
            sort=sort,
            limit=EXPORT_MAX_ROWS + 1,
            offset=0,
        )
        _assert_row_limit(page.total)
        snap = auth.snapshot
        meters_by_id = {m.id: m for m in snap.meters}
        branches_by_id = {b.id: b for b in snap.branches}
        resources_by_id = {rt.id: rt for rt in snap.resource_types}

        columns = [
            ReportColumn(key="id", label="ID показания", kind="text"),
            ReportColumn(key="meter_id", label="ID прибора", kind="text"),
            ReportColumn(key="meter_serial_number", label="Серийный номер", kind="text"),
            ReportColumn(key="branch_id", label="ID отделения", kind="text"),
            ReportColumn(key="branch_postal_code", label="Индекс отделения", kind="text"),
            ReportColumn(key="resource_code", label="Ресурс", kind="text"),
            ReportColumn(key="measured_at", label="Дата и время (UTC)", kind="text"),
            ReportColumn(key="value", label="Показание", kind="decimal"),
            ReportColumn(key="source", label="Источник", kind="text"),
            ReportColumn(key="quality", label="Качество", kind="text"),
        ]
        rows: list[dict[str, str | int | bool | None]] = []
        for item in page.items:
            meter = meters_by_id.get(item.meter_id)
            branch = branches_by_id.get(meter.branch_id) if meter is not None else None
            res = resources_by_id.get(meter.resource_type_id) if meter is not None else None
            rows.append(
                {
                    "id": str(item.id),
                    "meter_id": str(item.meter_id),
                    "meter_serial_number": meter.serial_number if meter is not None else None,
                    "branch_id": str(branch.id) if branch is not None else None,
                    "branch_postal_code": branch.postal_code if branch is not None else None,
                    "resource_code": res.code if res is not None else None,
                    "measured_at": format_utc_datetime(item.measured_at),
                    "value": _format_decimal_plain(item.value),
                    "source": item.source.value,
                    "quality": item.quality.value,
                }
            )
        return ReportTable(
            columns=columns,
            rows=rows,
            source_revision=snap.revision,
            metadata={"dataset": "readings"},
        )

    def _build_tasks_table(
        self,
        auth: AuthenticatedContext,
        *,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
        status: TaskStatus | None,
        q: str | None,
        sort: str | None,
    ) -> ReportTable:
        page = MaintenanceService(self._uow).list_tasks(
            auth,
            branch_id=branch_id,
            region_id=region_id,
            settlement_id=settlement_id,
            status=status,
            from_at=None,
            to_at=None,
            assigned_user_id=None,
            contractor_id=None,
            q=q,
            sort=sort,
            limit=EXPORT_MAX_ROWS + 1,
            offset=0,
        )
        _assert_row_limit(page.total)
        snap = auth.snapshot
        branches_by_id = {b.id: b for b in snap.branches}
        mt_by_id = {mt.id: mt.name for mt in snap.maintenance_types}
        users_by_id = {u.id: u.display_name for u in snap.users}
        contractors_by_id = {c.id: c.name for c in snap.contractors}

        columns = [
            ReportColumn(key="id", label="ID работы", kind="text"),
            ReportColumn(key="branch_id", label="ID отделения", kind="text"),
            ReportColumn(key="branch_postal_code", label="Индекс отделения", kind="text"),
            ReportColumn(key="title", label="Название", kind="text"),
            ReportColumn(key="maintenance_type_name", label="Тип работы", kind="text"),
            ReportColumn(key="status", label="Статус", kind="text"),
            ReportColumn(key="due_at", label="Срок (UTC)", kind="text"),
            ReportColumn(key="occurrence_date", label="Дата плановая", kind="text"),
            ReportColumn(key="recurrence_days", label="Периодичность, дн.", kind="integer"),
            ReportColumn(key="assigned_user_name", label="Исполнитель", kind="text"),
            ReportColumn(key="contractor_name", label="Подрядчик", kind="text"),
        ]
        rows: list[dict[str, str | int | bool | None]] = []
        for item in page.items:
            branch = branches_by_id.get(item.branch_id)
            rows.append(
                {
                    "id": str(item.id),
                    "branch_id": str(item.branch_id),
                    "branch_postal_code": branch.postal_code if branch is not None else None,
                    "title": item.title,
                    "maintenance_type_name": mt_by_id.get(item.maintenance_type_id),
                    "status": item.status.value,
                    "due_at": format_utc_datetime(item.due_at),
                    "occurrence_date": item.occurrence_date.isoformat(),
                    "recurrence_days": item.recurrence_days,
                    "assigned_user_name": users_by_id.get(item.assigned_user_id),
                    "contractor_name": (
                        contractors_by_id.get(item.contractor_id)
                        if item.contractor_id is not None
                        else None
                    ),
                }
            )
        return ReportTable(
            columns=columns,
            rows=rows,
            source_revision=snap.revision,
            metadata={"dataset": "tasks"},
        )

    def _build_reporting_table(
        self,
        auth: AuthenticatedContext,
        *,
        dataset: Literal["consumption", "leaderboard"],
        month: str | None,
        resource_id: str | None,
        level: LeaderboardLevel | None,
        metric: LeaderboardMetric | None,
        cohort_branch_id: UUID | None,
        direction: LeaderboardDirection | None,
        q: str | None,
        sort: str | None,
        branch_id: UUID | None,
        region_id: UUID | None,
        settlement_id: UUID | None,
    ) -> ReportTable:
        if dataset == "consumption":
            authorize_role_action(auth.scope, PermissionAction.ANALYTICS_READ)
        else:
            authorize_role_action(auth.scope, PermissionAction.LEADERBOARD_READ)

        if month is None:
            raise ValidationDomainError(
                "MISSING_MONTH",
                "Для экспорта аналитики и рейтингов обязателен параметр month (YYYY-MM).",
            )
        parse_month_ym(month)

        if dataset == "leaderboard":
            missing_params = [
                name
                for name, val in (
                    ("level", level),
                    ("resource_id", resource_id.strip() if resource_id else None),
                    ("metric", metric),
                    ("cohort_branch_id", cohort_branch_id),
                )
                if not val
            ]
            if missing_params:
                raise ValidationDomainError(
                    "MISSING_RANK_PARAMS",
                    f"Для экспорта leaderboard обязательны параметры: {', '.join(missing_params)}.",
                )
            if level == "region" and region_id is None:
                raise ValidationDomainError(
                    "MISSING_REGION_ID",
                    "Для level=region обязателен параметр region_id.",
                )
            if level == "city" and settlement_id is None:
                raise ValidationDomainError(
                    "MISSING_SETTLEMENT_ID",
                    "Для level=city обязателен параметр settlement_id.",
                )

        if (
            region_id is not None
            or settlement_id is not None
            or branch_id is not None
        ):
            resolve_scoped_branch_ids(
                auth.scope,
                auth.snapshot,
                region_id=region_id,
                settlement_id=settlement_id,
                branch_id=branch_id,
                include_archived=False,
            )

        if self._reporting_service is None:
            raise StorageBusyError(
                "REPORTING_UNAVAILABLE",
                "Сервис аналитики и рейтингов ещё не подключён в этой конфигурации.",
            )

        query = ReportQuery(
            month=month,
            resource_id=resource_id,
            level=level,
            region_id=region_id,
            settlement_id=settlement_id,
            cohort_branch_id=cohort_branch_id,
            metric=metric,
            direction=direction,
            q=q,
            sort=sort,
        )
        return self._reporting_service.build(dataset, query, auth.scope, auth.snapshot)
