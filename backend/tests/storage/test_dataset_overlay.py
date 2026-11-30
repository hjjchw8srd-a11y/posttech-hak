import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4
from zipfile import ZipFile

from app.domain.access_scope import AccessScope
from app.seed.generator import build_seed_snapshot
from app.storage import json_uow
from app.storage.codec import decode_snapshot_bytes, snapshot_to_dict
from app.storage.dataset_base import DATASET_COLLECTIONS, DATASET_SEED_VERSION, DatasetBase
from app.storage.json_uow import JsonUnitOfWork
from app.storage.restore import restore_from_backup


def test_dataset_write_and_restore_keep_the_base_outside_json(tmp_path, monkeypatch):
    snapshot, _ = build_seed_snapshot()
    state = tmp_path / "demo-state.json"
    dataset = tmp_path / "dataset-2.1.zip"
    collections = snapshot_to_dict(snapshot)["collections"]
    with ZipFile(dataset, "w") as archive:
        archive.writestr("manifest.json", json.dumps({"version": DATASET_SEED_VERSION}))
        for name in DATASET_COLLECTIONS:
            archive.writestr(f"{name}.json", json.dumps(collections[name]))
    overlay = replace(
        snapshot,
        seed_version=DATASET_SEED_VERSION,
        meter_readings=(),
        tariffs=(),
        visitor_statistics=(),
    )
    JsonUnitOfWork(state).write_initial_snapshot(overlay)
    index = DatasetBase(dataset)
    uow = JsonUnitOfWork(state, dataset_base=index)
    original = uow.read_snapshot().tariffs[0]
    scope = AccessScope(
        user_id=uuid4(),
        role_code=None,
        scope_revision=0,
        is_global=True,
        allowed_region_ids=frozenset(),
        allowed_branch_ids=frozenset(),
        primary_branch_id=None,
    )
    with uow.transaction(expected_versions={("tariffs", original.id): original.version}) as tx:
        tx.tariffs.update(
            replace(original, price_per_unit=Decimal("12.34")),
            scope,
            expected_version=original.version,
        )
    loads = []
    decode = json_uow.decode_and_validate_snapshot

    def count_loads(payload, dataset_base):
        loads.append(payload)
        return decode(payload, dataset_base)

    monkeypatch.setattr(json_uow, "decode_and_validate_snapshot", count_loads)
    with ThreadPoolExecutor(max_workers=4) as pool:
        views = list(pool.map(lambda _: uow.read_snapshot(), range(4)))
    assert not loads
    assert all(view.tariffs[0].price_per_unit == Decimal("12.34") for view in views)
    stored = decode_snapshot_bytes(state.read_bytes())
    assert [row.id for row in stored.tariffs] == [original.id]
    assert stored.meter_readings == ()
    restarted = JsonUnitOfWork(state, dataset_base=index)
    assert restarted.read_snapshot().tariffs[0].price_per_unit == Decimal("12.34")
    assert views[0] == restarted.read_snapshot()
    restore_from_backup(state, dataset_base=index)
    assert restarted.read_snapshot().tariffs[0] == original
    assert restarted.read_snapshot().meter_readings == snapshot.meter_readings
