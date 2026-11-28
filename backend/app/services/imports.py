import csv
import hashlib
import io
import math
import re
import zipfile
from bisect import insort
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID, uuid4

import openpyxl

from app.api.errors import PayloadTooLargeError, UnsupportedMediaTypeError
from app.domain.access import PermissionAction, authorize_role_action
from app.domain.access_scope import AccessScope
from app.domain.clock import ensure_utc, parse_utc_datetime
from app.domain.common import (
    ConflictError,
    ImportPreviewRecord,
    ImportPreviewState,
    MeterRecord,
    NotFoundError,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    ReadSnapshot,
    StaleVersionError,
    ValidationDomainError,
    freeze_value,
)
from app.domain.repository import UnitOfWork
from app.schemas.imports import (
    ImportErrorDTO,
    ImportPreviewDTO,
    ImportReadingRowDTO,
    ImportResultDTO,
)
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    MutationOutcome,
    hash_request_payload,
    make_audit_record,
    make_idempotency_record,
)
from app.storage.codec import DECIMAL_PATTERN, format_decimal_str

MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_XLSX_CELLS = 100_000
MAX_IMPORT_ROWS = 5_000
IMPORT_PREVIEW_TTL = timedelta(minutes=30)
REQUIRED_COLUMNS = ("meter_id", "measured_at", "value")
ALLOWED_EXTENSIONS = frozenset({".csv", ".xlsx"})
MACRO_CONTENT_TYPES = frozenset(
    {
        "application/vnd.ms-excel.sheet.macroenabled.12",
        "application/vnd.ms-excel.template.macroenabled.12",
    }
)
DOCTYPE_OR_ENTITY_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
EXTERNAL_TARGET_RE = re.compile(rb'TargetMode\s*=\s*["\']External["\']', re.IGNORECASE)
EXTERNAL_TAG_RE = re.compile(rb"<(?:[a-zA-Z0-9_]+:)?external(?:Link|Book)\b", re.IGNORECASE)
FORMULA_TAG_RE = re.compile(rb"<(?:[a-zA-Z0-9_]+:)?f(?:\s|>|/>)")


@dataclass(frozen=True)
class RawImportRow:
    row_num: int
    meter_id: object
    measured_at: object
    value: object
    structural_error: tuple[str, str, str] | None = None


@dataclass(frozen=True)
class ParsedCandidateRow:
    row_num: int
    meter_id: UUID
    measured_at: datetime
    value: Decimal


def _detect_format(
    filename: str | None,
    content_type: str | None,
    raw_bytes: bytes,
) -> str:
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        raise PayloadTooLargeError(
            "PAYLOAD_TOO_LARGE",
            "Размер файла импорта превышает допустимый лимит 5 МБ.",
        )
    if len(raw_bytes) == 0:
        raise ValidationDomainError("EMPTY_FILE", "Файл импорта пуст.")

    ext = Path(filename or "").suffix.lower()
    ctype = (content_type or "").split(";", 1)[0].strip().lower()

    if ctype in MACRO_CONTENT_TYPES:
        raise UnsupportedMediaTypeError(
            "UNSUPPORTED_MEDIA_TYPE",
            "Файлы с поддержкой макросов запрещены.",
        )

    if ext:
        if ext not in ALLOWED_EXTENSIONS:
            raise UnsupportedMediaTypeError(
                "UNSUPPORTED_MEDIA_TYPE",
                "Поддерживаются только файлы CSV и XLSX.",
            )
        fmt = "csv" if ext == ".csv" else "xlsx"
    elif ctype in ("text/csv", "application/csv"):
        fmt = "csv"
    elif ctype == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
        fmt = "xlsx"
    else:
        raise UnsupportedMediaTypeError(
            "UNSUPPORTED_MEDIA_TYPE",
            "Поддерживаются только файлы CSV и XLSX.",
        )

    if fmt == "csv" and raw_bytes.startswith(b"PK\x03\x04"):
        raise UnsupportedMediaTypeError(
            "UNSUPPORTED_MEDIA_TYPE",
            "Содержимое файла не соответствует формату CSV.",
        )
    if fmt == "xlsx" and not zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        raise UnsupportedMediaTypeError(
            "UNSUPPORTED_MEDIA_TYPE",
            "Файл не является корректным документом XLSX.",
        )
    return fmt


def _validate_header_columns(headers: list[str]) -> dict[str, int]:
    if len(headers) != len(REQUIRED_COLUMNS) or len(set(headers)) != len(headers):
        raise ValidationDomainError(
            "INVALID_HEADERS",
            "Ожидаются ровно три колонки: meter_id, measured_at, value.",
        )
    if set(headers) != set(REQUIRED_COLUMNS):
        raise ValidationDomainError(
            "INVALID_HEADERS",
            "Ожидаются ровно три колонки: meter_id, measured_at, value.",
        )
    return {name: idx for idx, name in enumerate(headers)}


def _parse_csv_rows(raw_bytes: bytes) -> list[RawImportRow]:
    if b"\x00" in raw_bytes:
        raise ValidationDomainError("INVALID_CSV", "Файл CSV содержит недопустимые байты.")
    try:
        text = raw_bytes.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValidationDomainError(
            "INVALID_ENCODING",
            "Файл CSV должен быть сохранён в кодировке UTF-8.",
        ) from exc

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=",")
    header = next(reader, None)
    if header is None:
        raise ValidationDomainError("EMPTY_FILE", "Файл CSV не содержит заголовков.")

    normalized_headers = [cell.strip() for cell in header]
    col_map = _validate_header_columns(normalized_headers)

    rows: list[RawImportRow] = []
    for row_num, row in enumerate(reader, start=2):
        if len(row) == 0:
            continue
        if len(rows) >= MAX_IMPORT_ROWS:
            raise ValidationDomainError(
                "TOO_MANY_ROWS",
                f"Количество строк превышает лимит ({MAX_IMPORT_ROWS}).",
            )
        if len(row) != len(normalized_headers):
            rows.append(
                RawImportRow(
                    row_num=row_num,
                    meter_id=None,
                    measured_at=None,
                    value=None,
                    structural_error=(
                        "file",
                        "INVALID_ROW_COLUMNS",
                        "Количество колонок в строке не соответствует заголовку.",
                    ),
                )
            )
            continue
        rows.append(
            RawImportRow(
                row_num=row_num,
                meter_id=row[col_map["meter_id"]],
                measured_at=row[col_map["measured_at"]],
                value=row[col_map["value"]],
            )
        )
    return rows


def _inspect_xlsx_zip(raw_bytes: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                lower_name = info.filename.lower()
                if (
                    "vbaproject" in lower_name
                    or lower_name.endswith(".bin")
                    or "macros/" in lower_name
                ):
                    raise ValidationDomainError(
                        "XLSX_MACROS_FORBIDDEN",
                        "Файлы XLSX с макросами запрещены.",
                    )
                if "externallinks/" in lower_name:
                    raise ValidationDomainError(
                        "XLSX_EXTERNAL_LINKS_FORBIDDEN",
                        "Внешние ссылки в XLSX запрещены.",
                    )

                chunks: list[bytes] = []
                with zf.open(info, "r") as member:
                    while True:
                        chunk = member.read(65_536)
                        if not chunk:
                            break
                        total_uncompressed += len(chunk)
                        if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
                            raise ValidationDomainError(
                                "XLSX_TOO_LARGE_UNCOMPRESSED",
                                "Распакованный размер XLSX превышает допустимый лимит 20 МБ.",
                            )
                        chunks.append(chunk)

                if lower_name.endswith((".xml", ".rels")):
                    entry_bytes = b"".join(chunks)
                    if DOCTYPE_OR_ENTITY_RE.search(entry_bytes):
                        raise ValidationDomainError(
                            "XLSX_DOCTYPE_FORBIDDEN",
                            "XML-конструкции DOCTYPE и ENTITY в XLSX запрещены.",
                        )
                    if EXTERNAL_TARGET_RE.search(entry_bytes) or EXTERNAL_TAG_RE.search(
                        entry_bytes
                    ):
                        raise ValidationDomainError(
                            "XLSX_EXTERNAL_LINKS_FORBIDDEN",
                            "Внешние ссылки в XLSX запрещены.",
                        )
                    if (
                        lower_name == "[content_types].xml"
                        and b"macroenabled" in entry_bytes.lower()
                    ):
                        raise ValidationDomainError(
                            "XLSX_MACROS_FORBIDDEN",
                            "Файлы XLSX с макросами запрещены.",
                        )
                    if lower_name.startswith("xl/worksheets/") and FORMULA_TAG_RE.search(
                        entry_bytes
                    ):
                        raise ValidationDomainError(
                            "XLSX_FORMULAS_FORBIDDEN",
                            "Формулы в XLSX запрещены.",
                        )
    except zipfile.BadZipFile as exc:
        raise ValidationDomainError("INVALID_XLSX", "Повреждённый архив XLSX.") from exc


def _parse_xlsx_rows(raw_bytes: bytes) -> list[RawImportRow]:
    _inspect_xlsx_zip(raw_bytes)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=False)
    except Exception as exc:
        raise ValidationDomainError(
            "INVALID_XLSX",
            "Не удалось прочитать книгу XLSX.",
        ) from exc

    try:
        if not wb.worksheets:
            raise ValidationDomainError("EMPTY_FILE", "Книга XLSX не содержит листов.")
        ws = wb.worksheets[0]
        cell_count = 0
        col_map: dict[str, int] | None = None
        rows: list[RawImportRow] = []

        for row_idx, cells in enumerate(ws.iter_rows(values_only=False), start=1):
            cell_count += len(cells)
            if cell_count > MAX_XLSX_CELLS:
                raise ValidationDomainError(
                    "XLSX_TOO_MANY_CELLS",
                    "Количество ячеек XLSX превышает лимит (100 000).",
                )

            for cell in cells:
                if cell.data_type == "f" or (
                    isinstance(cell.value, str) and cell.value.lstrip().startswith("=")
                ):
                    raise ValidationDomainError(
                        "XLSX_FORMULAS_FORBIDDEN",
                        "Формулы в XLSX запрещены.",
                    )

            if row_idx == 1:
                header_values = [
                    str(c.value).strip() if c.value is not None else "" for c in cells
                ]
                while header_values and header_values[-1] == "":
                    header_values.pop()
                if not header_values:
                    raise ValidationDomainError("EMPTY_FILE", "Лист XLSX не содержит заголовков.")
                col_map = _validate_header_columns(header_values)
                continue

            assert col_map is not None
            raw_vals = [c.value for c in cells]
            if all(val is None or (isinstance(val, str) and val.strip() == "") for val in raw_vals):
                continue

            if len(rows) >= MAX_IMPORT_ROWS:
                raise ValidationDomainError(
                    "TOO_MANY_ROWS",
                    f"Количество строк превышает лимит ({MAX_IMPORT_ROWS}).",
                )

            extra_non_empty = any(
                val is not None and not (isinstance(val, str) and val.strip() == "")
                for val in raw_vals[len(REQUIRED_COLUMNS) :]
            )
            if extra_non_empty:
                rows.append(
                    RawImportRow(
                        row_num=row_idx,
                        meter_id=None,
                        measured_at=None,
                        value=None,
                        structural_error=(
                            "file",
                            "INVALID_ROW_COLUMNS",
                            "Строка содержит лишние заполненные колонки.",
                        ),
                    )
                )
                continue

            def _cell_at(idx: int, values: list[object] = raw_vals) -> object:
                return values[idx] if idx < len(values) else None

            rows.append(
                RawImportRow(
                    row_num=row_idx,
                    meter_id=_cell_at(col_map["meter_id"]),
                    measured_at=_cell_at(col_map["measured_at"]),
                    value=_cell_at(col_map["value"]),
                )
            )

        if col_map is None:
            raise ValidationDomainError("EMPTY_FILE", "Лист XLSX не содержит заголовков.")
        return rows
    finally:
        wb.close()


def _parse_row_meter_id(raw_val: object) -> UUID | None:
    if not isinstance(raw_val, str):
        return None
    trimmed = raw_val.strip()
    if not trimmed:
        return None
    try:
        return UUID(trimmed)
    except ValueError:
        return None


def _parse_row_measured_at(raw_val: object) -> tuple[datetime | None, str | None, str | None]:
    if isinstance(raw_val, datetime):
        if raw_val.tzinfo is None:
            return (
                None,
                "MISSING_TIMEZONE",
                "Дата и время measured_at должны содержать часовой пояс.",
            )
        return ensure_utc(raw_val), None, None
    if not isinstance(raw_val, str):
        return None, "INVALID_TIMESTAMP", "Поле measured_at должно быть строкой ISO 8601."
    trimmed = raw_val.strip()
    if not trimmed:
        return None, "MISSING_VALUE", "Поле measured_at обязательно для заполнения."
    try:
        return parse_utc_datetime(trimmed), None, None
    except ValueError as exc:
        if "timezone-aware" in str(exc):
            return (
                None,
                "MISSING_TIMEZONE",
                "Дата и время measured_at должны содержать часовой пояс.",
            )
        return (
            None,
            "INVALID_TIMESTAMP",
            "Поле measured_at должно быть корректным ISO 8601 UTC/с часовым поясом.",
        )


def _parse_row_decimal(raw_val: object) -> tuple[Decimal | None, str | None, str | None]:
    if isinstance(raw_val, bool):
        return None, "INVALID_DECIMAL", "Поле value должно быть десятичным числом."
    if isinstance(raw_val, Decimal):
        try:
            rendered = format_decimal_str(raw_val)
        except ValueError:
            return (
                None,
                "INVALID_DECIMAL",
                "Значение превышает допустимую точность (до 6 знаков).",
            )
        raw_str = rendered
    elif isinstance(raw_val, int):
        raw_str = str(raw_val)
    elif isinstance(raw_val, float):
        if not math.isfinite(raw_val):
            return None, "INVALID_DECIMAL", "Недопустимое числовое значение."
        try:
            raw_str = format_decimal_str(Decimal(str(raw_val)))
        except (InvalidOperation, ValueError):
            return (
                None,
                "INVALID_DECIMAL",
                "Значение должно содержать точку и до 6 знаков после запятой.",
            )
    elif isinstance(raw_val, str):
        raw_str = raw_val.strip()
    else:
        return None, "INVALID_DECIMAL", "Поле value обязательно и должно быть числом."

    if not raw_str:
        return None, "MISSING_VALUE", "Поле value обязательно для заполнения."
    if not DECIMAL_PATTERN.match(raw_str):
        return (
            None,
            "INVALID_DECIMAL",
            "Поле value должно быть десятичным числом с точкой (до 6 знаков).",
        )
    try:
        dec = Decimal(raw_str)
    except InvalidOperation:
        return None, "INVALID_DECIMAL", "Некорректное десятичное число."
    if dec < 0:
        return None, "NEGATIVE_VALUE", "Значение показания должно быть >= 0."
    return dec, None, None


def _validate_candidate_rows(
    raw_rows: list[RawImportRow],
    *,
    snapshot: ReadSnapshot,
    scope: AccessScope,
) -> tuple[list[ImportReadingRowDTO], list[ImportErrorDTO]]:
    if not raw_rows:
        return [], [
            ImportErrorDTO(
                row=0,
                field="file",
                code="EMPTY_ROWS",
                message="Файл не содержит строк данных для импорта.",
            )
        ]

    active_branch_ids = {b.id for b in snapshot.branches if b.archived_at is None}
    scoped_meters_by_id: dict[UUID, MeterRecord] = {
        m.id: m
        for m in snapshot.meters
        if m.archived_at is None
        and m.branch_id in active_branch_ids
        and scope.allows_branch_id(m.branch_id)
    }

    existing_timestamps_by_meter: dict[UUID, set[datetime]] = {}
    existing_timeline_by_meter: dict[UUID, list[tuple[datetime, Decimal]]] = {}
    for r in snapshot.meter_readings:
        if r.archived_at is not None or r.meter_id not in scoped_meters_by_id:
            continue
        existing_timestamps_by_meter.setdefault(r.meter_id, set()).add(r.measured_at)
        existing_timeline_by_meter.setdefault(r.meter_id, []).append((r.measured_at, r.value))

    for timeline in existing_timeline_by_meter.values():
        timeline.sort(key=lambda item: item[0])

    errors: list[ImportErrorDTO] = []
    seen_file_timestamps: dict[UUID, set[datetime]] = {}
    stage_one_candidates: list[ParsedCandidateRow] = []

    for raw in raw_rows:
        if raw.structural_error is not None:
            field_name, code, msg = raw.structural_error
            errors.append(ImportErrorDTO(row=raw.row_num, field=field_name, code=code, message=msg))
            continue

        row_failed = False

        meter_id = _parse_row_meter_id(raw.meter_id)
        meter = scoped_meters_by_id.get(meter_id) if meter_id is not None else None
        if meter_id is None:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="meter_id",
                    code="INVALID_UUID",
                    message="Поле meter_id должно быть корректным UUID.",
                )
            )
            row_failed = True
        elif meter is None:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="meter_id",
                    code="GENERIC_NOT_FOUND",
                    message="Прибор учёта не найден или недоступен.",
                )
            )
            row_failed = True

        measured_at, ts_code, ts_msg = _parse_row_measured_at(raw.measured_at)
        if ts_code is not None and ts_msg is not None:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="measured_at",
                    code=ts_code,
                    message=ts_msg,
                )
            )
            row_failed = True

        value, val_code, val_msg = _parse_row_decimal(raw.value)
        if val_code is not None and val_msg is not None:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="value",
                    code=val_code,
                    message=val_msg,
                )
            )
            row_failed = True

        if row_failed or meter is None or measured_at is None or value is None:
            continue

        if measured_at < meter.installed_at:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="measured_at",
                    code="READING_BEFORE_INSTALL",
                    message="Дата показания не может быть раньше установки прибора.",
                )
            )
            continue
        if meter.retired_at is not None and measured_at > meter.retired_at:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="measured_at",
                    code="READING_AFTER_RETIRED",
                    message="Дата показания не может быть позже вывода прибора из эксплуатации.",
                )
            )
            continue
        if value < meter.initial_value:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="value",
                    code="READING_BELOW_INITIAL",
                    message="Показание не может быть меньше начального значения прибора.",
                )
            )
            continue

        meter_existing_ts = existing_timestamps_by_meter.get(meter.id, set())
        if measured_at in meter_existing_ts:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="measured_at",
                    code="DUPLICATE_READING",
                    message="Показание прибора на указанную дату и время уже существует.",
                )
            )
            continue

        meter_file_ts = seen_file_timestamps.setdefault(meter.id, set())
        if measured_at in meter_file_ts:
            errors.append(
                ImportErrorDTO(
                    row=raw.row_num,
                    field="measured_at",
                    code="DUPLICATE_READING",
                    message="Дубликат даты и времени для прибора в файле импорта.",
                )
            )
            continue

        meter_file_ts.add(measured_at)
        stage_one_candidates.append(
            ParsedCandidateRow(
                row_num=raw.row_num,
                meter_id=meter.id,
                measured_at=measured_at,
                value=value,
            )
        )

    accepted_by_row: dict[int, ImportReadingRowDTO] = {}
    timelines: dict[UUID, list[tuple[datetime, Decimal]]] = {
        mid: list(existing_timeline_by_meter.get(mid, []))
        for mid in {c.meter_id for c in stage_one_candidates}
    }

    for candidate in stage_one_candidates:
        timeline = timelines[candidate.meter_id]
        prev_val = next(
            (val for ts, val in reversed(timeline) if ts < candidate.measured_at),
            None,
        )
        next_val = next(
            (val for ts, val in timeline if ts > candidate.measured_at),
            None,
        )
        if prev_val is not None and candidate.value < prev_val:
            errors.append(
                ImportErrorDTO(
                    row=candidate.row_num,
                    field="value",
                    code="READING_DECREASE",
                    message="Показание не может быть меньше предыдущего по времени значения.",
                )
            )
            continue
        if next_val is not None and candidate.value > next_val:
            errors.append(
                ImportErrorDTO(
                    row=candidate.row_num,
                    field="value",
                    code="READING_DECREASE",
                    message="Показание не может превышать следующее по времени значение.",
                )
            )
            continue

        insort(timeline, (candidate.measured_at, candidate.value))
        accepted_by_row[candidate.row_num] = ImportReadingRowDTO(
            meter_id=candidate.meter_id,
            measured_at=candidate.measured_at,
            value=candidate.value,
            source=ReadingSource.IMPORT,
            quality=ReadingQuality.ACTUAL,
        )

    valid_rows = [
        accepted_by_row[c.row_num] for c in stage_one_candidates if c.row_num in accepted_by_row
    ]
    errors.sort(key=lambda err: (err.row, err.field))
    return valid_rows, errors


def _preview_dto_from_record(record: ImportPreviewRecord) -> ImportPreviewDTO:
    rows = [ImportReadingRowDTO.model_validate(dict(item)) for item in record.normalized_rows]
    errors = [ImportErrorDTO.model_validate(dict(item)) for item in record.errors]
    return ImportPreviewDTO(
        id=record.id,
        version=record.version,
        expires_at=record.expires_at,
        valid_count=len(rows),
        errors=errors,
        rows=rows,
        state=record.state,
    )


class ImportsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    def preview_readings(
        self,
        auth: AuthenticatedContext,
        *,
        filename: str | None,
        content_type: str | None,
        raw_bytes: bytes,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[ImportPreviewDTO]:
        authorize_role_action(auth.scope, PermissionAction.IMPORT_WRITE)
        fmt = _detect_format(filename, content_type, raw_bytes)
        file_hash = hashlib.sha256(raw_bytes).hexdigest()
        request_hash = hash_request_payload({"file_hash": file_hash, "format": fmt})

        with self._uow.transaction() as tx:
            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                dto = ImportPreviewDTO.model_validate(dict(existing_idemp.response))
                return MutationOutcome(dto=dto, version=dto.version, replayed=True)

            raw_rows = _parse_csv_rows(raw_bytes) if fmt == "csv" else _parse_xlsx_rows(raw_bytes)
            snap = tx.snapshot()
            valid_rows, errors = _validate_candidate_rows(
                raw_rows,
                snapshot=snap,
                scope=auth.scope,
            )

            preview_id = uuid4()
            expires_at = now + IMPORT_PREVIEW_TTL
            record = ImportPreviewRecord(
                id=preview_id,
                version=1,
                created_at=now,
                updated_at=now,
                archived_at=None,
                owner_id=auth.user.id,
                scope_revision=auth.user.version,
                file_hash=file_hash,
                normalized_rows=tuple(
                    freeze_value(row.model_dump(mode="json")) for row in valid_rows
                ),
                errors=tuple(freeze_value(err.model_dump(mode="json")) for err in errors),
                expires_at=expires_at,
                state=ImportPreviewState.VALIDATED,
                result=None,
            )
            tx.import_previews.add(record, auth.scope)
            dto = _preview_dto_from_record(record)
            serialized = dto.model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="import.preview",
                    entity_type="import_preview",
                    entity_id=record.id,
                    before=None,
                    after={
                        "id": str(record.id),
                        "file_hash": file_hash,
                        "valid_count": len(valid_rows),
                        "error_count": len(errors),
                        "expected_revision": tx.base_revision + 1,
                    },
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=201,
                    response=serialized,
                    now=now,
                )
            )
            tx.commit()
            return MutationOutcome(dto=dto, version=record.version)

    def commit_import(
        self,
        auth: AuthenticatedContext,
        import_id: UUID,
        *,
        expected_version: int,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> ImportResultDTO:
        authorize_role_action(auth.scope, PermissionAction.IMPORT_WRITE)
        request_hash = hash_request_payload({"import_id": str(import_id)})

        with self._uow.transaction() as tx:
            preview = tx.import_previews.get(import_id, auth.scope, include_archived=True)
            if preview is None:
                raise NotFoundError(
                    "NOT_FOUND",
                    "Предпросмотр импорта не найден или недоступен.",
                )

            existing_idemp = tx.find_or_check_idempotency(
                auth.user.id, route, str(idempotency_key), request_hash
            )
            if existing_idemp is not None:
                return ImportResultDTO.model_validate(dict(existing_idemp.response))

            if preview.scope_revision != auth.user.version:
                raise ConflictError(
                    "IMPORT_STALE",
                    "Права доступа пользователя изменились после предпросмотра.",
                )

            if preview.version != expected_version:
                raise StaleVersionError(
                    "STALE_VERSION",
                    "Версия предпросмотра импорта устарела.",
                )

            if preview.state == ImportPreviewState.COMMITTED:
                raise ConflictError(
                    "IMPORT_ALREADY_COMMITTED",
                    "Предпросмотр импорта уже подтверждён.",
                )

            if preview.expires_at <= now:
                raise ConflictError(
                    "IMPORT_EXPIRED",
                    "Срок действия предпросмотра импорта истёк.",
                )

            if preview.errors or not preview.normalized_rows:
                raise ValidationDomainError(
                    "IMPORT_HAS_ERRORS",
                    "Импорт содержит ошибки валидации или не содержит строк.",
                )

            snap = tx.snapshot()
            preview_audit = next(
                (
                    item
                    for item in reversed(snap.audit_logs)
                    if item.action == "import.preview" and item.entity_id == preview.id
                ),
                None,
            )
            expected_snapshot_revision = (
                preview_audit.after.get("expected_revision")
                if preview_audit is not None and preview_audit.after is not None
                else None
            )
            if (
                type(expected_snapshot_revision) is not int
                or snap.revision != expected_snapshot_revision
            ):
                raise ConflictError(
                    "IMPORT_STALE",
                    "Состояние данных изменилось после предпросмотра; загрузите файл заново.",
                )

            stored_rows = [
                ImportReadingRowDTO.model_validate(dict(item)) for item in preview.normalized_rows
            ]
            revalidation_input = [
                RawImportRow(
                    row_num=idx + 2,
                    meter_id=str(row.meter_id),
                    measured_at=row.measured_at,
                    value=row.value,
                )
                for idx, row in enumerate(stored_rows)
            ]

            revalidated_rows, stale_errors = _validate_candidate_rows(
                revalidation_input,
                snapshot=snap,
                scope=auth.scope,
            )
            if stale_errors or len(revalidated_rows) != len(stored_rows):
                raise ConflictError(
                    "IMPORT_STALE",
                    "Состояние данных изменилось после предпросмотра; загрузите файл заново.",
                )

            created_ids: list[str] = []
            for row in revalidated_rows:
                reading = ReadingRecord(
                    id=uuid4(),
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    meter_id=row.meter_id,
                    measured_at=row.measured_at,
                    value=row.value,
                    source=ReadingSource.IMPORT,
                    quality=ReadingQuality.ACTUAL,
                )
                tx.meter_readings.add(reading, auth.scope)
                created_ids.append(str(reading.id))

            next_revision = tx.base_revision + 1
            result_dto = ImportResultDTO(
                import_id=preview.id,
                created_count=len(revalidated_rows),
                revision=next_revision,
            )
            result_serialized = result_dto.model_dump(mode="json")

            updated_preview = replace(
                preview,
                updated_at=now,
                state=ImportPreviewState.COMMITTED,
                result=freeze_value(result_serialized),
            )
            tx.import_previews.update(
                updated_preview,
                auth.scope,
                expected_version=preview.version,
            )
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="import.commit",
                    entity_type="import_preview",
                    entity_id=preview.id,
                    before={"state": preview.state.value, "version": preview.version},
                    after={
                        "state": ImportPreviewState.COMMITTED.value,
                        "created_count": len(created_ids),
                    },
                    request_id=request_id,
                    now=now,
                )
            )
            tx.save_idempotency_record(
                make_idempotency_record(
                    principal_id=auth.user.id,
                    route=route,
                    key=idempotency_key,
                    request_hash=request_hash,
                    status_code=200,
                    response=result_serialized,
                    now=now,
                )
            )
            tx.commit()
            return result_dto
