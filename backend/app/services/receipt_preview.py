import base64
import re
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import openpyxl

from app.api.errors import PayloadTooLargeError, UnsupportedMediaTypeError
from app.config import Settings
from app.domain.calculations import parse_month_ym, round_money
from app.domain.clock import resolve_timezone
from app.domain.common import AnalyticKind, BranchRecord, ReadSnapshot, ValidationDomainError
from app.schemas.receipts import ReceiptPreviewDTO, ReceiptPreviewFieldDTO
from app.services.imports import MAX_IMPORT_BYTES, inspect_xlsx_zip
from app.services.receipt_scan import read_document

HEADERS = ("postal_code", "month", "resource", "quantity", "cost_rub")
MONEY_DIGITS = {"cost_rub": 2, "tariff": 6, "fixed_fee": 2, "quantity": 6}
OCR_CODE_LETTERS = str.maketrans("АВЕКМНОРСТУХ", "ABEKMHOPCTYX")


def read_workbook(raw: bytes) -> dict[str, str]:
    inspect_xlsx_zip(raw)
    try:
        workbook = openpyxl.load_workbook(BytesIO(raw), read_only=True, keep_links=False)
        try:
            sheet = workbook["Квитанция"]
            if sheet.max_row != 2 or sheet.max_column != len(HEADERS):
                raise ValueError("Workbook dimensions do not match the template")
            header, values = sheet.iter_rows(max_row=2, max_col=len(HEADERS), values_only=True)
            if (
                header != HEADERS
                or not isinstance(values[0], str)
                or not isinstance(values[1], str)
            ):
                raise ValueError("Invalid header or non-text identifier")
            return {
                key: str(value).strip()
                for key, value in zip(HEADERS, values, strict=True)
                if value is not None
            }
        finally:
            workbook.close()
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        openpyxl.utils.exceptions.InvalidFileException,
    ) as exc:
        raise ValidationDomainError(
            "INVALID_RECEIPT_XLSX",
            "Ожидается лист «Квитанция» с заголовками из образца и одной строкой. "
            "Индекс ОПС и месяц укажите текстом.",
        ) from exc


def _field(value: str | None) -> ReceiptPreviewFieldDTO:
    if value:
        return ReceiptPreviewFieldDTO(value=value, status="ok")
    return ReceiptPreviewFieldDTO(value=None, status="missing", message="Поле не прочитано.")


def _decimal_value(value: str, digits: int) -> str | None:
    normalized = " ".join(value.split())
    if not re.fullmatch(
        rf"(?:[0-9]+|[0-9]{{1,3}}(?: [0-9]{{3}})+)(?:[.,][0-9]{{1,{digits}}})?", normalized
    ):
        return None
    result = Decimal(normalized.replace(" ", "").replace(",", "."))
    return format(result, "f") if result < 10**12 else None


def _unit_key(value: str) -> str:
    key = re.sub(r"[\s.·⋅*–-]", "", value.lower()).replace("³", "3")
    return "м3" if key == "m3" else key


def preview_receipt(
    filename: str,
    raw: bytes,
    branch: BranchRecord,
    snapshot: ReadSnapshot,
    now: datetime,
    settings: Settings,
) -> ReceiptPreviewDTO:
    if len(raw) > MAX_IMPORT_BYTES:
        raise PayloadTooLargeError("RECEIPT_TOO_LARGE", "Размер файла превышает 5 МБ.")
    if not raw:
        raise ValidationDomainError("EMPTY_FILE", "Файл квитанции пуст.")
    extension = Path(filename).suffix.lower()
    if extension == ".xlsx":
        method, values, uncertain, image = "xlsx", read_workbook(raw), set(), None
        keys = HEADERS
    elif extension in {".pdf", ".png", ".jpg", ".jpeg"}:
        document = read_document(extension, raw, settings)
        method, values, uncertain, image = (
            document.method,
            document.values,
            document.uncertain,
            document.image,
        )
        keys = tuple(values)
    else:
        raise UnsupportedMediaTypeError(
            "INVALID_RECEIPT_FILE", "Выберите файл XLSX, PDF, PNG или JPEG."
        )

    fields = {key: _field(values.get(key)) for key in keys}

    def review(key: str, message: str, *, clear: bool = False) -> None:
        fields[key] = ReceiptPreviewFieldDTO(
            value=None if clear else fields[key].value,
            status="review",
            message=message,
        )

    for key in uncertain:
        if fields[key].value is not None:
            review(key, "Сверьте значение с оригиналом. Распознавание неуверенное.")

    postal_code = fields["postal_code"].value
    if postal_code and re.fullmatch(r"[0-9]{6}", postal_code) and "postal_code" not in uncertain:
        if postal_code != branch.postal_code:
            raise ValidationDomainError(
                "RECEIPT_BRANCH_MISMATCH", "В квитанции указан индекс другого ОПС."
            )
    else:
        review("postal_code", "Сверьте индекс на оригинале и введите его вручную.", clear=True)

    month = fields["month"].value
    if month:
        try:
            parse_month_ym(month)
            if month > now.astimezone(resolve_timezone(branch.timezone)).strftime("%Y-%m"):
                raise ValidationDomainError(
                    "FUTURE_PERIOD", "Квитанция относится к будущему месяцу."
                )
        except ValidationDomainError:
            review("month", "Укажите допустимый расчётный месяц без будущих периодов.", clear=True)

    resource_code = fields["resource"].value or ""
    if method == "ocr":
        resource_code = resource_code.upper().translate(OCR_CODE_LETTERS)
    resource_code = resource_code.casefold()
    resource = next(
        (
            row
            for row in snapshot.resource_types
            if row.code == resource_code
            and row.active
            and row.archived_at is None
            and row.analytic_kind is not AnalyticKind.CUSTOM
        ),
        None,
    )
    if resource is None:
        review("resource", "Выберите ресурс из справочника.", clear=True)
    else:
        fields["resource"].value = resource.code
    if resource is not None and "unit" in fields:
        unit = fields["unit"].value
        if unit is None or _unit_key(unit) != _unit_key(resource.unit_label):
            review(
                "unit",
                f"Сверьте единицу измерения. Для этого ресурса ожидается {resource.unit_label}.",
            )
        else:
            fields["unit"].value = resource.unit_label

    for key, digits in MONEY_DIGITS.items():
        if key in fields and (value := fields[key].value) is not None:
            normalized = _decimal_value(value, digits)
            if normalized is None:
                review(key, "Введите число по оригиналу квитанции.", clear=True)
            else:
                fields[key].value = normalized

    amounts = [
        fields[key].value if key in fields else None
        for key in ("quantity", "tariff", "fixed_fee", "cost_rub")
    ]
    if all(amount is not None for amount in amounts):
        quantity, tariff, fee, cost = (Decimal(amount) for amount in amounts if amount is not None)
        if round_money(quantity * tariff + fee) != cost:
            review(
                "cost_rub",
                "Сумма расходится с расходом, тарифом или фиксированной платой. Сверьте квитанцию.",
            )
    return ReceiptPreviewDTO(
        method=method,
        branch_postal_code=branch.postal_code,
        resource_type_id=resource.id if resource is not None else None,
        fields=fields,
        image_base64=base64.b64encode(image).decode("ascii") if image is not None else None,
    )
