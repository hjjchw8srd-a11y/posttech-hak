"""Render synthetic OPS-R1 utilities receipts from the public 2.1 release."""

import argparse
import json
import os
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pypdfium2 as pdfium
from app.seed.dataset import PUBLIC_NAME, SOURCE_NAME, csv_rows
from app.services.receipt_scan import PAGE_HEIGHT, PAGE_WIDTH, REGIONS
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

RESOURCES = {
    "gas": ("Газ", "м3"),
    "electricity": ("Электроэнергия", "кВт·ч"),
    "heat": ("Теплоснабжение", "Гкал"),
    "water": ("Водоснабжение", "м3"),
}
EXAMPLES = (
    ("OPS-0304", "gas"),
    ("OPS-0304", "electricity"),
    ("OPS-0304", "water"),
    ("OPS-0001", "heat"),
)
FONT_NAME = "ReceiptSans"


def next_month(month: date) -> date:
    return date(month.year + (month.month == 12), month.month % 12 + 1, 1)


def latest_full_month(
    archive: ZipFile,
) -> tuple[date, list[dict[str, str]], list[dict[str, str]]]:
    release = json.loads(archive.read("manifest.json"))
    if release["schema_version"] != "2.1-network" or not release["synthetic"]:
        raise ValueError("Ожидается публичная синтетическая поставка 2.1.")
    start, end = map(date.fromisoformat, release["period"])
    by_month: dict[date, dict[tuple[str, str], dict[str, str]]] = defaultdict(dict)
    expected: set[tuple[str, str]] = set()
    for row in csv_rows(archive, "resource_intervals"):
        month = date.fromisoformat(row["start_date"])
        key = row["branch_id"], row["resource"]
        if month.day != 1 or date.fromisoformat(row["end_date"]) != next_month(month):
            raise ValueError(f"Интервал {month} для {key} должен покрывать календарный месяц.")
        if not start <= month < end or key in by_month[month]:
            raise ValueError(f"Некорректный или повторный интервал {month} для {key}.")
        by_month[month][key] = row
        expected.add(key)
    full_months = [month for month, rows in by_month.items()
                   if next_month(month) <= end and rows.keys() == expected]
    if not full_months:
        raise ValueError("В поставке не найден полный месяц по всем обслуживаемым ресурсам.")
    last_month = max(full_months)
    return (
        last_month,
        [row for month in sorted(by_month) if month < last_month
         for _, row in sorted(by_month[month].items())],
        [row for _, row in sorted(by_month[last_month].items())],
    )


def default_font() -> Path:
    options = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    return next((font for font in options if font.is_file()), options[0])


def number(raw: str, decimals: int | None = None) -> str:
    value = Decimal(raw)
    rendered = f"{value.normalize():f}" if decimals is None else f"{value:.{decimals}f}"
    return rendered.replace(".", ",")


def render_receipt(
    pdf: Path, fields: dict[str, str], address: str, name: str, *, simulation: bool = False,
) -> None:
    page = Canvas(str(pdf), pagesize=(PAGE_WIDTH, PAGE_HEIGHT), invariant=1)
    page.setTitle("Квитанция OPS-R1")
    page.setAuthor("PostCode Challenge")
    ink = colors.HexColor("#14223C")
    rule = colors.HexColor("#8DA1BE")
    page.setFillColor(ink)

    def label(value: str, x: float, y: float, size: int = 12) -> None:
        page.setFont(FONT_NAME, size)
        page.drawString(x, PAGE_HEIGHT - y, value)

    def field(key: str, caption: str, size: int = 15) -> None:
        x1, top, _, bottom = REGIONS[key]
        center = (top + bottom) / 2 + size * .32
        if caption:
            label(caption, 42, center)
        label(fields[key], x1 + 8, center, size)
        if caption:
            page.setStrokeColor(rule)
            page.line(42, PAGE_HEIGHT - bottom, 225, PAGE_HEIGHT - bottom)

    label("ПОЧТА. ЭНЕРГОКОНТРОЛЬ", 42, 48, 12)
    field("form", "")
    label("Квитанция за ресурс", 42, 95, 29)
    label(
        "Учебный документ · синтетическая симуляция" if simulation
        else "Учебный документ · синтетические данные",
        42, 121, 12,
    )
    for key, caption in (
        ("document_number", "Номер квитанции"), ("issued_on", "Выставлена"),
        ("supplier", "Поставщик"), ("postal_code", "Индекс ОПС"),
        ("month", "Расчётный месяц"), ("resource_name", "Ресурс"),
        ("resource", "Код ресурса"), ("unit", "Единица измерения"),
        ("quantity", "Расход за месяц"), ("tariff", "Тариф, ₽"),
        ("fixed_fee", "Фиксированная плата, ₽"),
    ):
        field(key, caption, 17 if key == "quantity" else 15)
    label("Адрес", 42, 344)
    words = address.split()
    line = ""
    top = 338
    for word in words:
        joined = f"{line} {word}".strip()
        if line and pdfmetrics.stringWidth(joined, FONT_NAME, 10) > 296:
            label(line, 248, top, 10)
            top += 11
            line = word
        else:
            line = joined
    label(line, 248, top, 10)
    field("cost_rub", "Начислено, ₽", 20)
    label(f"Назначение · {name}", 42, 754)
    label(
        "Показания смоделированы вокруг зафиксированного прогноза." if simulation
        else "Документ предназначен для проверки распознавания.",
        42, 776,
    )
    page.save()


def generate_examples(
    source: Path, examples: Path, month: date,
    reference: list[dict[str, str]], font: Path, *, simulation: bool = False,
) -> list[Path]:
    pdfmetrics.registerFont(TTFont(FONT_NAME, str(font)))
    with ZipFile(source) as archive:
        addresses = {row["branch_id"]: row["synthetic_address"]
                     for row in csv_rows(archive, "branches")}
    example_rows = {(row["branch_id"], row["resource"]): row for row in reference}
    examples.mkdir(parents=True, exist_ok=True)
    created = []
    for branch, resource in EXAMPLES:
        row = example_rows[branch, resource]
        if row["direct_billing"].lower() != "true":
            raise ValueError(f"Для {branch}/{resource} отсутствует прямое начисление.")
        postal_code = str(900000 + int(branch.removeprefix("OPS-")))
        period = month.isoformat()[:7]
        name, unit = RESOURCES[resource]
        prefix = "simulation" if simulation else "receipt"
        stem = f"{prefix}-{postal_code}-{period}-{resource}"
        fields = {
            "form": "OPS-R1",
            "document_number": f"{postal_code}-{period.replace('-', '')}",
            "issued_on": next_month(month).isoformat(),
            "supplier": "Учебный поставщик",
            "postal_code": postal_code,
            "month": period,
            "resource_name": name,
            "resource": resource.upper(),
            "unit": unit,
            "quantity": number(row["quantity"]),
            "tariff": number(row["variable_tariff_rub_per_unit"]),
            "fixed_fee": number(row["fixed_part_rub_per_month"], 2),
            "cost_rub": number(row["cost_rub"], 2),
        }
        pdf = examples / f"{stem}.pdf"
        png = examples / f"{stem}.png"
        render_receipt(pdf, fields, addresses[branch], name, simulation=simulation)
        with (
            pdfium.PdfDocument(pdf) as document,
            closing(document[0]) as page,
            closing(page.render(scale=3)) as bitmap,
        ):
            bitmap.to_pil().save(png)
        created.extend((pdf, png))
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description="Сформировать образцы квитанций OPS-R1")
    parser.add_argument("--out", type=Path, default=Path("examples/receipts"))
    parser.add_argument("--font", type=Path, default=default_font())
    parser.add_argument(
        "--source", type=Path, default=Path("data/synthetic") / SOURCE_NAME / PUBLIC_NAME,
    )
    args = parser.parse_args()
    with ZipFile(args.source) as archive:
        month, _, reference = latest_full_month(archive)
    for path in generate_examples(
        args.source, args.out / month.isoformat()[:7], month, reference, args.font,
    ):
        print(path)


if __name__ == "__main__":
    main()
