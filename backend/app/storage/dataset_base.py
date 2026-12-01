import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from uuid import UUID
from zipfile import ZipFile

from app.domain.common import ReadSnapshot, StorageCorruptedError
from app.storage.codec import (
    _decode_branch,
    _decode_custom_field_value,
    _decode_equipment,
    _decode_meter,
    _decode_reading,
    _decode_tariff,
    _decode_visitor,
)

DATASET_SEED_VERSION = 21
DATASET_ARCHIVE_NAME = "dataset-2.1.zip"
DATASET_COLLECTIONS = {
    "meter_readings": _decode_reading,
    "tariffs": _decode_tariff,
    "visitor_statistics": _decode_visitor,
}
DATASET_PEER_COLLECTIONS = {
    "branches": _decode_branch,
    "meters": _decode_meter,
    "equipment": _decode_equipment,
    "custom_field_values": _decode_custom_field_value,
}


class DatasetBase:
    def __init__(self, path: Path) -> None:
        self.path = path
        with ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["version"] != DATASET_SEED_VERSION:
                raise StorageCorruptedError(
                    "DATASET_VERSION_INVALID", "Неверная версия индекса датасета."
                )
            self.holdout_month: str | None = manifest.get("holdout_month")
            self.branch_codes = {
                UUID(key): value for key, value in manifest.get("branch_codes", {}).items()
            }
            names = set(archive.namelist())
            decoders = DATASET_COLLECTIONS | {
                name: decode
                for name, decode in DATASET_PEER_COLLECTIONS.items()
                if f"{name}.json" in names
            }
            self.collections = {
                name: {
                    item.id: item for item in map(decode, json.loads(archive.read(f"{name}.json")))
                }
                for name, decode in decoders.items()
            }
            adjustments = (
                json.loads(archive.read("cost-rounding.json"))
                if "cost-rounding.json" in archive.namelist()
                else []
            )
            self.rounding = MappingProxyType(
                {
                    (UUID(branch), UUID(resource), month): (
                        Decimal(qty),
                        Decimal(rate),
                        Decimal(fee),
                        Decimal(cost),
                    )
                    for branch, resource, month, qty, rate, fee, cost in adjustments
                }
            )
        self._tuples = {name: tuple(records.values()) for name, records in self.collections.items()}

    def branch_view(self, branch_id: UUID) -> dict | None:
        with ZipFile(self.path) as archive:
            try:
                return json.loads(archive.read(f"branches/{branch_id}.json"))
            except KeyError:
                return None

    def branch_passports(self, branch_ids: set[UUID]) -> dict[UUID, dict]:
        with ZipFile(self.path) as archive:
            members = set(archive.namelist())
            return {
                branch_id: json.loads(archive.read(member)).get("passport", {})
                for branch_id in branch_ids
                if (member := f"branches/{branch_id}.json") in members
            }

    def merge(self, overlay: ReadSnapshot) -> ReadSnapshot:
        if overlay.seed_version != DATASET_SEED_VERSION:
            raise StorageCorruptedError(
                "DATASET_STATE_MISMATCH",
                "Снимок относится к другой поставке. Запустите миграцию датасета.",
            )
        composed = {}
        for name, base in self.collections.items():
            revisions = getattr(overlay, name)
            composed[name] = (
                tuple((base | {r.id: r for r in revisions}).values())
                if revisions
                else self._tuples[name]
            )
        return replace(overlay, dataset_rounding=self.rounding, **composed)

    def overlay(self, snapshot: ReadSnapshot) -> ReadSnapshot:
        return replace(
            snapshot,
            **{
                name: tuple(
                    item for item in getattr(snapshot, name) if item != records.get(item.id)
                )
                for name, records in self.collections.items()
            },
        )
