import base64
import csv
import hashlib
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import lru_cache
from io import BytesIO, StringIO, TextIOWrapper
from itertools import pairwise
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from tools.energy_dataset.config import DEFAULT_CONFIG
from tools.energy_dataset.physics import (
    TariffPeriod,
    calculate_interval_cost,
    count_calendar_months,
)

from app.domain.common import (
    NotFoundError,
    ReadingQuality,
    ReadingRecord,
    ReadingSource,
    StaleVersionError,
    ValidationDomainError,
)
from app.domain.forecasts import ForecastBatch, MlDemoDataset, batch_fingerprint, source_uuid
from app.services.catalogs import make_audit_record
from app.services.forecasts import ForecastLookup
from app.services.heat_resource_adapter import HeatResourceAdapter
from app.storage.forecast_codec import PUBLIC_ROOT, public_archive


def rows(archive: ZipFile, table: str) -> list[dict[str, str]]:
    with archive.open(PUBLIC_ROOT + table + ".csv") as stream:
        return list(csv.DictReader(TextIOWrapper(stream, encoding="utf-8", newline="")))


def encode_rows(records: list[dict[str, str]]) -> str:
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(records[0]))
    writer.writeheader()
    writer.writerows(records)
    return stream.getvalue()


def rebuild_intervals(archive, readings, affected):
    originals = rows(archive, "heat_intervals")
    tariffs = defaultdict(list)
    for row in rows(archive, "tariffs"):
        tariffs[row["contract_id"]].append(
            TariffPeriod(
                row["tariff_id"],
                row["contract_id"],
                date.fromisoformat(row["valid_from"]),
                date.fromisoformat(row["valid_to"]),
                row["fixed_part_rub_per_month"],
                row["variable_tariff_rub_per_gcal"],
            )
        )
    meter_values = defaultdict(dict)
    for row in readings:
        if row["meter_id"] in affected and row["reading_gcal"]:
            meter_values[row["meter_id"]][row["reading_date"]] = Decimal(row["reading_gcal"])
    locations = {row["location_id"] for row in originals if row["meter_id"] in affected}
    weather = None
    result = []
    for original in originals:
        meter = original["meter_id"]
        if meter not in affected:
            result.append(original)
            continue
        values = meter_values[meter]
        before, after = original["start_date"], original["end_date"]
        boundaries = sorted(day for day in values if before <= day <= after)
        if len(boundaries) == 2 and all(
            values[original[f"{edge}_date"]] == Decimal(original[f"{edge}_reading_gcal"])
            for edge in ("start", "end")
        ):
            result.append(original)
            continue
        for left, right in pairwise(boundaries):
            start, end = date.fromisoformat(left), date.fromisoformat(right)
            duration = (end - start).days
            months = count_calendar_months(start, end)
            delta = values[right] - values[left]
            cost, cost_status, note = calculate_interval_cost(
                start,
                end,
                months,
                delta,
                original["accounting_boundary"],
                original["payment_scheme"],
                tariffs[original["contract_id"]],
                DEFAULT_CONFIG,
            )
            row = dict(
                original,
                start_date=left,
                end_date=right,
                duration_days=str(duration),
                months_spanned=str(months),
                start_reading_gcal=f"{values[left]:.3f}",
                end_reading_gcal=f"{values[right]:.3f}",
                consumption_gcal=f"{delta:.3f}",
                branch_attributed_gcal=f"{delta:.3f}" if original["branch_attributed_gcal"] else "",
                cost_rub=cost,
                cost_status=cost_status,
                cost_uncertainty_note=note,
            )
            if (left, right) != (before, after):
                if weather is None:
                    weather = {
                        (w["location_id"], w["date"]): w
                        for w in rows(archive, "weather_daily")
                        if w["location_id"] in locations
                    }
                days = [
                    weather[original["location_id"], (start + timedelta(days=i)).isoformat()]
                    for i in range(duration)
                ]
                row.update(
                    interval_id=f"{original['interval_id']}-{left}",
                    avg_temp_c=f"{sum(Decimal(day['t_mean_c']) for day in days) / duration:.2f}",
                    hdd_18=f"{sum(Decimal(day['hdd_18']) for day in days):.1f}",
                )
            result.append(row)
    return result


@lru_cache(maxsize=4)
def effective_dataset(dataset: MlDemoDataset, edits: tuple) -> MlDemoDataset:
    if not edits:
        return dataset
    replacements = dict(edits)
    packed = BytesIO()
    with (
        ZipFile(BytesIO(public_archive(dataset))) as archive,
        ZipFile(packed, "w", ZIP_DEFLATED) as output,
    ):
        readings = rows(archive, "readings")
        affected = set()
        for row in readings:
            if row["reading_id"] in replacements:
                row.update(
                    reading_gcal=f"{replacements[row['reading_id']]:.3f}", reading_status="valid"
                )
                affected.add(row["meter_id"])
        intervals = rebuild_intervals(archive, readings, affected)
        replacements_csv = {
            "readings.csv": encode_rows(readings),
            "heat_intervals.csv": encode_rows(intervals),
        }
        for name in archive.namelist():
            data = replacements_csv.get(name.removeprefix(PUBLIC_ROOT))
            output.writestr(name, archive.read(name) if data is None else data)
    payload = packed.getvalue()
    return replace(
        dataset,
        public_zip_base64=base64.b64encode(payload).decode("ascii"),
        payload_sha256=hashlib.sha256(payload).hexdigest(),
    )


@lru_cache(maxsize=4)
def dataset_with_readings(
    dataset: MlDemoDataset, edits: tuple[ReadingRecord, ...]
) -> MlDemoDataset:
    if not edits:
        return dataset
    by_uuid = {row.id: row.value for row in edits if row.archived_at is None}
    edited_meters = {row.meter_id for row in edits if row.archived_at is None}
    with ZipFile(BytesIO(public_archive(dataset))) as archive:
        source_meters = {
            row["meter_id"] for row in rows(archive, "meters")
            if source_uuid(dataset.source_sha256, "meter", row["meter_id"]) in edited_meters
        }
        updates = tuple(
            sorted(
                (row["reading_id"], by_uuid[key])
                for row in rows(archive, "readings")
                if row["meter_id"] in source_meters
                and (key := source_uuid(dataset.source_sha256, "reading", row["reading_id"]))
                in by_uuid
            )
        )
    return effective_dataset(dataset, updates)


@lru_cache(maxsize=3)
def refreshed_history(dataset, bundle, version):
    if "rooms.csv" in dict(dataset.row_counts):
        from app.services.heat_v2_adapter import HeatV2Adapter

        adapter = HeatV2Adapter(bundle)
    else:
        adapter = HeatResourceAdapter(bundle)
    results = adapter.predict_batch(dataset, version)
    return ForecastLookup(
        "available",
        ForecastBatch(
            "heat",
            batch_fingerprint(dataset, "heat", version),
            version,
            results,
        ),
    )


def save_reading(
    uow,
    auth,
    branch,
    reading_id: UUID,
    value: Decimal,
    version: int,
    request_id: UUID,
    source: ReadingSource,
) -> int:
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        dataset = snapshot.ml_dataset
        if dataset is None or dataset.source_sha256 != auth.snapshot.ml_dataset.source_sha256:
            raise StaleVersionError(
                "STALE_SOURCE", "Набор данных обновился. Откройте карточку заново."
            )
        with ZipFile(BytesIO(public_archive(dataset))) as archive:
            meters = {
                row["meter_id"] for row in rows(archive, "meters") if row["branch_id"] == branch[0]
            }
            records = [row for row in rows(archive, "readings") if row["meter_id"] in meters]
        existing = {row.id: row for row in snapshot.meter_readings}
        target = next(
            (
                row
                for row in records
                if source_uuid(dataset.source_sha256, "reading", row["reading_id"]) == reading_id
            ),
            None,
        )
        if target is None:
            raise NotFoundError("SOURCE_READING_NOT_FOUND", "Показание отделения не найдено.")
        previous = existing.get(reading_id)
        old_value = (
            previous.value
            if previous
            else Decimal(target["reading_gcal"])
            if target["reading_gcal"]
            else None
        )
        current_version = previous.version if previous else 0
        if old_value == value:
            return current_version
        if current_version != version:
            raise StaleVersionError("STALE_VERSION", "Показание изменилось. Обновите историю.")
        same_meter = sorted(
            (row for row in records if row["meter_id"] == target["meter_id"]),
            key=lambda row: row["reading_date"],
        )
        valid = []
        for row in same_meter:
            key = source_uuid(dataset.source_sha256, "reading", row["reading_id"])
            edit = existing.get(key)
            raw = edit.value if edit else row["reading_gcal"]
            if key == reading_id:
                raw = value
            if raw != "":
                valid.append((row["reading_date"], Decimal(raw)))
        original_dates = [r["reading_date"] for r in same_meter if r["reading_gcal"]]
        if (
            len(original_dates) < 2
            or not original_dates[0] <= target["reading_date"] <= original_dates[-1]
        ):
            raise ValidationDomainError(
                "READING_OUTSIDE_COVERAGE", "Выберите дату внутри интервала учёта."
            )
        if any(left[1] > right[1] for left, right in pairwise(valid)):
            raise ValidationDomainError(
                "NON_MONOTONIC_READING",
                "Показание должно быть между соседними значениями счётчика.",
            )
        now = datetime.now(UTC)
        record = ReadingRecord(
            reading_id,
            current_version or 1,
            previous.created_at if previous else now,
            now,
            None,
            source_uuid(dataset.source_sha256, "meter", target["meter_id"]),
            datetime.combine(date.fromisoformat(target["reading_date"]), time.min, UTC),
            value,
            source,
            ReadingQuality.ACTUAL,
        )
        scope = replace(auth.scope, allowed_branch_ids=auth.scope.allowed_branch_ids | {branch[1]})
        if previous:
            stored = tx.meter_readings.update(record, scope, expected_version=current_version)
        else:
            stored = tx.meter_readings.add(record, scope)
        dataset_with_readings(dataset, tx.snapshot().meter_readings)
        tx.append_audit(
            make_audit_record(
                actor_id=auth.user.id,
                action="source_reading_saved",
                entity_type="reading",
                entity_id=reading_id,
                before={"value": str(old_value)} if old_value is not None else None,
                after={"value": str(value), "branch_id": str(branch[1]), "source": source.value},
                request_id=request_id,
                now=now,
            )
        )
        return stored.version
