import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.config import build_settings
from app.domain.clock import parse_utc_datetime
from app.domain.common import DomainError
from app.domain.forecasts import UNITS
from app.forecast_import import import_archive
from app.forecast_import.accounts import attach_demo_accounts
from app.services.forecasts import ForecastRefreshError, ForecastService
from app.services.resource_adapters import build_resource_registry
from app.storage.json_uow import JsonUnitOfWork, backup_path_for


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage an isolated ML demo snapshot")
    parser.add_argument("--state-file", type=Path, required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    prepare = actions.add_parser("import")
    prepare.add_argument("--archive", type=Path, required=True)
    prepare.add_argument("--created-at", type=parse_utc_datetime)
    primary = actions.add_parser("prepare-primary")
    primary.add_argument("--archive", type=Path, required=True)
    primary.add_argument("--created-at", type=parse_utc_datetime)
    primary.add_argument("--bundle", type=Path, default=Path("heat_results/heat_norm"))
    refresh = actions.add_parser("refresh")
    refresh.add_argument("--resource", choices=UNITS, default="heat")
    refresh.add_argument("--bundle", type=Path, default=Path("heat_results/heat_norm"))
    args = parser.parse_args()
    try:
        state = args.state_file.resolve()
        active = build_settings().state_file.resolve()
        default = Path("data/demo-state.json").resolve()
        protected = {default, backup_path_for(active), backup_path_for(default)}
        if state in protected or (state == active and args.action == "import"):
            raise ValueError("Use prepare-primary for the active state and preserve its backup")
        uow = JsonUnitOfWork(state)
        if args.action == "prepare-primary":
            if not state.exists():
                snapshot = import_archive(
                    args.archive, created_at=args.created_at or datetime.now(UTC),
                )
                uow.write_initial_snapshot(
                    attach_demo_accounts(snapshot), allow_overwrite=False,
                )
            snapshot = uow.read_snapshot()
            digest = hashlib.sha256(args.archive.read_bytes()).hexdigest()
            if (snapshot.ml_dataset is None or snapshot.ml_dataset.source_sha256 != digest
                    or not snapshot.users):
                raise ValueError("Use a fresh state path for this source archive")
            bundle = args.bundle
            if (
                "rooms.csv" in dict(snapshot.ml_dataset.row_counts)
                and bundle == Path("heat_results/heat_norm")
            ):
                from app.services.heat_v2_adapter import DEFAULT_V2_BUNDLE

                bundle = DEFAULT_V2_BUNDLE
            service = ForecastService(uow, build_resource_registry(bundle))
            outcome = service.refresh("heat")
            print(json.dumps({
                "status": outcome.status,
                "branches": len(snapshot.ml_dataset.branch_ids),
                "forecasts": sum(row.forecast_status == "available"
                                 for row in outcome.batch.results) if outcome.batch else 0,
            }))
        elif args.action == "import":
            snapshot = import_archive(
                args.archive, created_at=args.created_at or datetime.now(UTC),
            )
            uow.write_initial_snapshot(snapshot, allow_overwrite=False)
            print(json.dumps({
                "status": "staged",
                "native_branches": 0,
                "native_import_blockers": ["postal_code", "timezone", "incomplete_passport"],
                "rows": dict(snapshot.ml_dataset.row_counts),
            }, sort_keys=True))
        else:
            service = ForecastService(uow, build_resource_registry(args.bundle))
            outcome = service.refresh(args.resource)
            print(json.dumps({
                "status": outcome.status,
                "resource": args.resource,
                "results": dict(Counter(
                    row.forecast_status for row in outcome.batch.results
                )) if outcome.batch else {},
            }, sort_keys=True))
    except (DomainError, ForecastRefreshError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
