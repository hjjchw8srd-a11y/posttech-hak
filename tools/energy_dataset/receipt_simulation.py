"""Build a labeled receipt simulation from a prepared, independent holdout."""

import argparse
import csv
import json
from collections import defaultdict
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from app.domain.calculations import round_money

from .receipt_examples import default_font, generate_examples
from .receipt_holdout import (
    DEFAULT_SOURCE,
    PUBLIC_NAME,
    SOURCE_NAME,
    sha256_file,
    write_json,
)

ERROR_LIMIT = Decimal("0.01")
VOLUME_STEP = Decimal("0.001")
DEFAULT_PREPARED = Path("outputs/receipt-demo")
DEFAULT_ARCHIVE = DEFAULT_SOURCE / SOURCE_NAME / PUBLIC_NAME


def billed_amount(row: dict[str, str], quantity: Decimal) -> Decimal:
    return round_money(
        Decimal(row["fixed_part_rub_per_month"])
        + quantity * Decimal(row["variable_tariff_rub_per_unit"])
    )


def simulated_interval(row: dict[str, str], forecast: Decimal) -> dict[str, str]:
    # These bounds impose |actual - forecast| / actual <= ERROR_LIMIT.
    # Round inward at meter precision. If no such increment fits, use the saved forecast.
    lower = (forecast / (1 + ERROR_LIMIT)).quantize(VOLUME_STEP, rounding=ROUND_CEILING)
    upper = (forecast / (1 - ERROR_LIMIT)).quantize(VOLUME_STEP, rounding=ROUND_FLOOR)
    original = Decimal(row["quantity"])
    quantity = min(max(original, lower), upper) if lower <= upper else forecast
    amount = billed_amount(row, quantity) if row["direct_billing"] == "True" else Decimal(row["cost_rub"])
    return {
        **row,
        "quantity": format(quantity, "f"),
        "end_value": format(Decimal(row["start_value"]) + quantity, "f"),
        "cost_rub": f"{amount:.2f}",
    }


def wape_pct(pairs: list[tuple[Decimal, Decimal]]) -> float | None:
    total = sum(abs(actual) for actual, _ in pairs)
    if not total:
        return None
    error = sum(abs(actual - forecast) for actual, forecast in pairs)
    return float(round(100 * error / total, 6))


def build_simulation(prepared: Path, output: Path, source: Path) -> dict:
    output = output.resolve()
    if output.exists():
        raise FileExistsError("Укажите новый каталог для симуляции.")
    forecast_file = prepared / "forecasts.json"
    reference_file = prepared / "reference" / "resource_intervals.csv"
    frozen = json.loads(forecast_file.read_text(encoding="utf-8"))
    if not frozen["synthetic"] or sha256_file(source) != frozen["source_sha256"]:
        raise ValueError("Прогнозы должны относиться к указанной синтетической поставке.")

    month = frozen["month"]
    start = date.fromisoformat(f"{month}-01")
    predictions = frozen["predictions"]
    with reference_file.open(encoding="utf-8", newline="") as stream:
        reference = list(csv.DictReader(stream))
    keys = {(row["branch_id"], row["resource"]) for row in reference}
    if not reference or len(keys) != len(reference) or any(
        row["start_date"] != start.isoformat() or row["is_synthetic"] != "True" for row in reference
    ):
        raise ValueError("Ожидаются уникальные синтетические интервалы за месяц прогноза.")

    by_resource = defaultdict(list)
    intervals = []
    for row in reference:
        resource = row["resource"]
        raw_forecast = predictions.get(row["branch_id"], {}).get(resource)
        if raw_forecast is None:
            intervals.append(row)
            continue
        forecast = Decimal(raw_forecast)
        if not forecast.is_finite() or forecast < 0:
            raise ValueError(f"Недопустимый прогноз для {row['branch_id']}/{resource}.")
        simulated = simulated_interval(row, forecast)
        intervals.append(simulated)
        by_resource[resource].append((row, simulated, forecast))

    resources = {}
    receipt_rows = []
    for resource, cases in by_resource.items():
        billed = [(old, demo, billed_amount(demo, forecast)) for old, demo, forecast in cases
                  if demo["direct_billing"] == "True"]
        receipt_rows.extend(demo for _, demo, _ in billed)
        resources[resource] = {
            "unit": cases[0][0]["unit"],
            "compared": len(cases),
            "direct_billing_cases": len(billed),
            "holdout_volume_wape_pct": wape_pct([(Decimal(old["quantity"]), pred) for old, _, pred in cases]),
            "simulated_volume_wape_pct": wape_pct([(Decimal(demo["quantity"]), pred) for _, demo, pred in cases]),
            "holdout_charge_wape_pct": wape_pct([(Decimal(old["cost_rub"]), pred) for old, _, pred in billed]),
            "simulated_charge_wape_pct": wape_pct([(Decimal(demo["cost_rub"]), pred) for _, demo, pred in billed]),
        }

    matched = sum(item["compared"] for item in resources.values())
    with ZipFile(source) as archive:
        seed = json.loads(archive.read("manifest.json"))["seed"]
    assumptions = {
        "type": "synthetic_forecast_conditioned_simulation",
        "month": month,
        "source_sha256": frozen["source_sha256"],
        "forecast_sha256": sha256_file(forecast_file),
        "holdout_sha256": sha256_file(reference_file),
        "source_seed": seed,
        "method": "Clip original volume to the range forecast/(1+limit)..forecast/(1-limit), rounded inward.",
        "error_limit_pct": float(ERROR_LIMIT * 100),
        "volume_step": str(VOLUME_STEP),
        "billing": "Direct charges use original fixed fee and variable tariff, rounded to kopecks.",
        "interpretation": "Simulation metrics reflect data constructed around the frozen forecasts.",
    }
    summary = {
        "month": month,
        "type": assumptions["type"],
        "rows": len(intervals),
        "compared": matched,
        "no_forecast": len(intervals) - matched,
        "csv_receipts": len(receipt_rows),
        "resources": resources,
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "simulation"
        stage.mkdir()
        write_json(stage / "ASSUMPTIONS.json", assumptions)
        write_json(stage / "metrics.json", summary)
        with (stage / "resource_intervals.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(reference[0]))
            writer.writeheader()
            writer.writerows(intervals)

        with ZipFile(stage / "receipts-csv.zip", "w") as archive:
            archive.writestr(
                ZipInfo("README.txt"),
                "Синтетическая симуляция. Расходы смоделированы вокруг зафиксированных прогнозов.\n"
                "Для загрузки выберите CSV из папки с индексом нужного ОПС.\n",
            )
            for row in receipt_rows:
                postal = 900000 + int(row["branch_id"].removeprefix("OPS-"))
                resource = row["resource"]
                name = f"{postal}/simulation-{postal}-{month}-{resource}.csv"
                archive.writestr(
                    ZipInfo(name),
                    f"month;resource;quantity;cost_rub\n{month};{resource};{row['quantity']};{row['cost_rub']}\n",
                    compress_type=ZIP_DEFLATED,
                )
        generate_examples(source, stage / "receipts", start, intervals, default_font(), simulation=True)
        stage.rename(output)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать квитанции для синтетической симуляции")
    parser.add_argument("--prepared", type=Path, default=DEFAULT_PREPARED)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--source", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--activate", action="store_true", help="Выбрать симуляцию для демонстрации импорта")
    args = parser.parse_args()
    if args.activate and args.out:
        parser.error("--activate использует каталог simulation внутри --prepared")
    output = args.out or args.prepared / "simulation"
    if args.activate and output.exists():
        result = json.loads((output / "metrics.json").read_text(encoding="utf-8"))
    else:
        result = build_simulation(args.prepared, output, args.source)
    if args.activate:
        assumptions = json.loads((output / "ASSUMPTIONS.json").read_text(encoding="utf-8"))
        manifest_path = args.prepared / "ready.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            assumptions["forecast_sha256"] != sha256_file(args.prepared / "forecasts.json")
            or assumptions["month"] != manifest["month"]
        ):
            raise ValueError("Симуляция относится к другому набору прогнозов.")
        reference = args.prepared / "reference"
        intervals = reference / "resource_intervals.csv"
        if intervals.exists() and sha256_file(intervals) != assumptions["holdout_sha256"]:
            raise ValueError("Исходный экспорт не совпадает с версией симуляции.")
        write_json(manifest_path, {**manifest, "receipt_fixture": "simulation"})
        # The public archive still contains all observations needed to reproduce the holdout.
        intervals.unlink(missing_ok=True)
        (reference / "metrics.json").unlink(missing_ok=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
