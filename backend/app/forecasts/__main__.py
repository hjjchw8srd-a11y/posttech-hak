import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.config import build_settings
from app.domain.clock import parse_utc_datetime
from app.domain.common import DomainError
from app.domain.forecasts import UNITS
from app.forecast_import import import_archive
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
    refresh = actions.add_parser("refresh")
    refresh.add_argument("--resource", choices=UNITS, default="heat")
    refresh.add_argument("--bundle", type=Path, default=Path("heat_results/heat_norm"))
    args = parser.parse_args()
    try:
        state = args.state_file.resolve()
        active = build_settings().state_file.resolve()
        default = Path("data/demo-state.json").resolve()
        if state in {active, default, backup_path_for(active), backup_path_for(default)}:
            raise ValueError("Choose a separate ML demo path outside the active backend state")
        uow = JsonUnitOfWork(state)
        if args.action == "import":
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
