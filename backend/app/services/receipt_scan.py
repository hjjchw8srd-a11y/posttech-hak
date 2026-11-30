import csv
import os
import re
import shutil
import subprocess
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

from app.api.errors import PayloadTooLargeError, RateLimitExceededError, UnsupportedMediaTypeError
from app.config import Settings
from app.domain.common import ValidationDomainError

PAGE_WIDTH, PAGE_HEIGHT = 595.276, 841.89
MAX_PIXELS = 16_000_000
DOCUMENT_WORKERS = BoundedSemaphore(2)
PDF_ACCESS = BoundedSemaphore(1)

# Bounds in A4 points from the top-left of the OPS-R1 page.
REGIONS = {
    "form": (435, 31, 554, 60),
    "document_number": (240, 145, 554, 169),
    "issued_on": (240, 171, 554, 195),
    "supplier": (240, 197, 554, 221),
    "postal_code": (240, 295, 554, 319),
    "address": (240, 323, 554, 360),
    "month": (240, 371, 554, 395),
    "resource_name": (240, 472, 554, 496),
    "resource": (240, 498, 554, 522),
    "unit": (240, 524, 554, 548),
    "quantity": (240, 550, 554, 574),
    "tariff": (240, 576, 554, 600),
    "fixed_fee": (240, 602, 554, 626),
    "cost_rub": (390, 663, 541, 695),
}
FORM = re.compile(r"\bOPS\s*[-–—]\s*R1\b", re.IGNORECASE)


@dataclass
class DocumentFields:
    method: Literal["pdf_text", "ocr"]
    values: dict[str, str]
    uncertain: set[str]
    image: bytes


def _unknown_form() -> ValidationDomainError:
    return ValidationDomainError(
        "UNKNOWN_RECEIPT_FORM",
        "Не удалось найти форму OPS-R1. Загрузите чёткую копию или введите данные вручную.",
    )


def _pdf_page(raw: bytes) -> tuple[dict[str, str], Image.Image]:
    if not raw.startswith(b"%PDF-"):
        raise UnsupportedMediaTypeError("INVALID_RECEIPT_PDF", "Файл не является квитанцией PDF.")
    try:
        # PDFium requires serialized access even to separate documents.
        with PDF_ACCESS, pdfium.PdfDocument(raw) as pdf:
            if len(pdf) != 1:
                raise ValidationDomainError(
                    "RECEIPT_PAGE_COUNT", "Квитанция должна содержать одну страницу."
                )
            with closing(pdf[0]) as page:
                width, height = page.get_size()
                if not (20 <= min(width, height) <= max(width, height) <= 14400):
                    raise PayloadTooLargeError(
                        "RECEIPT_PAGE_SIZE",
                        "Слишком большой или слишком маленький размер страницы.",
                    )
                with closing(page.get_textpage()) as text:
                    values = {
                        key: " ".join(
                            text.get_text_bounded(
                                x0 * width / PAGE_WIDTH,
                                height * (1 - y1 / PAGE_HEIGHT),
                                x1 * width / PAGE_WIDTH,
                                height * (1 - y0 / PAGE_HEIGHT),
                            ).split()
                        )
                        for key, (x0, y0, x1, y1) in REGIONS.items()
                    }
                with closing(page.render(scale=1800 / max(width, height))) as bitmap:
                    return values, bitmap.to_pil().copy()
    except pdfium.PdfiumError as exc:
        raise ValidationDomainError(
            "INVALID_RECEIPT_PDF", "PDF повреждён или защищён паролем."
        ) from exc


def _open_image(extension: str, raw: bytes) -> Image.Image:
    try:
        with Image.open(
            BytesIO(raw), formats=["PNG"] if extension == ".png" else ["JPEG"]
        ) as image:
            if image.width * image.height > MAX_PIXELS:
                raise PayloadTooLargeError(
                    "RECEIPT_IMAGE_SIZE", "Уменьшите изображение до 16 мегапикселей."
                )
            if getattr(image, "n_frames", 1) != 1:
                raise ValidationDomainError(
                    "RECEIPT_PAGE_COUNT", "Загрузите изображение одной страницы."
                )
            oriented = ImageOps.exif_transpose(image).convert("RGBA")
            background = Image.new("RGB", oriented.size, "white")
            background.paste(oriented, mask=oriented.getchannel("A"))
            return background
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise PayloadTooLargeError(
            "RECEIPT_IMAGE_SIZE", "Уменьшите изображение до 16 мегапикселей."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValidationDomainError(
            "INVALID_RECEIPT_IMAGE", "Не удалось открыть изображение квитанции."
        ) from exc


def _ocr(image: Image.Image, settings: Settings, psm: str) -> list[dict[str, str]]:
    executable = (
        str(settings.receipt_tesseract) if settings.receipt_tesseract else shutil.which("tesseract")
    )
    if executable is None and os.name == "nt":
        default_path = (
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Tesseract-OCR"
            / "tesseract.exe"
        )
        if default_path.is_file():
            executable = str(default_path)
    unavailable = "OCR недоступен. Используйте электронный PDF, таблицу или ручной ввод."
    if not executable:
        raise ValidationDomainError("RECEIPT_OCR_UNAVAILABLE", unavailable)
    command = [executable, "stdin", "stdout", "-l", "rus+eng", "--psm", psm]
    if settings.receipt_tessdata:
        command.extend(["--tessdata-dir", str(settings.receipt_tessdata)])
    command.extend(["-c", "tessedit_create_tsv=1"])
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    try:
        result = subprocess.run(
            command,
            input=buffer.getvalue(),
            capture_output=True,
            timeout=8,
            check=True,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValidationDomainError(
            "RECEIPT_OCR_TIMEOUT",
            "Распознавание заняло слишком много времени. "
            "Загрузите чёткую копию или введите данные.",
        ) from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValidationDomainError("RECEIPT_OCR_UNAVAILABLE", unavailable) from exc
    if b"Failed loading language" in result.stderr:
        raise ValidationDomainError("RECEIPT_OCR_UNAVAILABLE", unavailable)
    return [
        row
        for row in csv.DictReader(StringIO(result.stdout.decode("utf-8")), delimiter="\t")
        if row.get("text") and row.get("level") == "5"
    ]


def _crop(image: Image.Image, key: str) -> Image.Image:
    x0, y0, x1, y1 = REGIONS[key]
    return image.crop(
        (
            round(x0 * image.width / PAGE_WIDTH),
            round(y0 * image.height / PAGE_HEIGHT),
            round(x1 * image.width / PAGE_WIDTH),
            round(y1 * image.height / PAGE_HEIGHT),
        )
    )


def _straighten(image: Image.Image) -> Image.Image:
    # The horizontal separators give a rotation estimate on a full-page photo.
    small = image.resize((300, 424), Image.Resampling.BILINEAR)
    best_angle, best_score = 0, 255.0
    for angle in (0, -1, 1, -2, 2, -3, 3, -4, 4):
        trial = small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        bands = (trial.crop((30, y - 6, 270, y + 7)) for y in (120, 209, 380))
        rows = [band.resize((1, 13), Image.Resampling.BOX).getextrema()[0] for band in bands]
        score = sum(rows) / len(rows) + abs(angle)
        if score < best_score:
            best_angle, best_score = angle, score
    if best_angle == 0:
        return image
    return image.rotate(best_angle, resample=Image.Resampling.BICUBIC, fillcolor=255)


def _match_orientation(image: Image.Image, settings: Settings) -> Image.Image:
    rotations = (0, 180) if image.height >= image.width else (90, 270)
    candidates = [
        _straighten(image.rotate(angle, expand=True, fillcolor=255)) for angle in rotations
    ]
    headers = Image.new("L", (510, 210), 255)
    for index, candidate in enumerate(candidates):
        marker = _crop(candidate, "form")
        marker.thumbnail((490, 86))
        headers.paste(marker, (10, 10 + index * 105))
    words = _ocr(headers, settings, "6")
    for index, candidate in enumerate(candidates):
        text = " ".join(row["text"] for row in words if int(row["top"]) // 105 == index)
        if FORM.search(text):
            return candidate
    raise _unknown_form()


def _ocr_page(
    image: Image.Image, settings: Settings
) -> tuple[dict[str, str], set[str], Image.Image]:
    gray = ImageOps.autocontrast(image.convert("L"))
    gray.thumbnail((1600, 1800))
    oriented = _match_orientation(gray, settings)
    normalized = oriented.resize((1273, 1800), Image.Resampling.LANCZOS)
    fields = tuple(REGIONS)
    row_height = 105
    sheet = Image.new("L", (720, row_height * len(fields)), 255)
    for index, key in enumerate(fields):
        box = _crop(normalized, key)
        sheet.paste(box, (14, index * row_height + 9))
    words = _ocr(sheet, settings, "6")
    by_field: list[list[dict[str, str]]] = [[] for _ in fields]
    for word in words:
        by_field[int(word["top"]) // row_height].append(word)
    values = {
        key: " ".join(word["text"] for word in line)
        for key, line in zip(fields, by_field, strict=True)
    }
    uncertain = {
        key
        for key, line in zip(fields, by_field, strict=True)
        if any(float(word["conf"]) < 65 for word in line)
    }
    return values, uncertain, oriented


def read_document(extension: str, raw: bytes, settings: Settings) -> DocumentFields:
    if not DOCUMENT_WORKERS.acquire(blocking=False):
        raise RateLimitExceededError(
            "RECEIPT_OCR_BUSY", "Распознавание занято. Повторите через несколько секунд.", 2
        )
    try:
        values, image = _pdf_page(raw) if extension == ".pdf" else ({}, _open_image(extension, raw))
        method: Literal["pdf_text", "ocr"] = "pdf_text"
        uncertain: set[str] = set()
        if values.get("form") and not FORM.search(values["form"]):
            raise _unknown_form()
        if (
            not FORM.search(values.get("form", ""))
            or sum(bool(value) for value in values.values()) < 6
        ):
            method = "ocr"
            values, uncertain, image = _ocr_page(image, settings)
        if not FORM.search(values["form"]):
            raise _unknown_form()
        values["form"] = "OPS-R1"
        image.thumbnail((1200, 1600))
        output = BytesIO()
        image.convert("RGB").save(output, format="JPEG", quality=85)
        return DocumentFields(method, values, uncertain, output.getvalue())
    finally:
        DOCUMENT_WORKERS.release()
