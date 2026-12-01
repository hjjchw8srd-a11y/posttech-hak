from collections import defaultdict
from functools import lru_cache
from types import MappingProxyType

from app.storage.relational import connection


class PostgresDatasetBase:
    def __init__(self, dsn, db):
        self._dsn = dsn
        self._branch_view = lru_cache(maxsize=64)(self._read_branch_view)
        metadata = db.execute(
            "SELECT manifest FROM ops.dataset_metadata WHERE singleton"
        ).fetchone()
        self.holdout_month = metadata[0].get("holdout_month") if metadata else None
        self.branch_codes = {
            identifier: code
            for identifier, code in db.execute(
                "SELECT ops_id,branch_code FROM ops.dataset_branch_details"
            )
        }
        self.collections = {
            "branches": dict.fromkeys(
                row[0]
                for row in db.execute("SELECT ops_id FROM ops.dataset_branch_details WHERE is_peer")
            )
        }
        self.rounding = MappingProxyType(
            {
                (ops_id, resource, month): (quantity, rate, fee, published)
                for ops_id, resource, month, quantity, rate, fee, published in db.execute(
                    "SELECT ops_id,resource_type_id,month,quantity,rate,fee,published "
                    "FROM ops.dataset_cost_rounding"
                )
            }
        )

    def branch_view(self, branch_id):
        return self._branch_view(branch_id)

    def _read_branch_view(self, branch_id):
        with connection(self._dsn) as db:
            row = db.execute(
                "SELECT branch_code,passport,passport_history FROM ops.dataset_branch_details "
                "WHERE ops_id=%s",
                (branch_id,),
            ).fetchone()
            if row is None:
                return None
            months = defaultdict(dict)
            for month, resource, unit, actual, cost, forecast, source in db.execute(
                "SELECT month,resource,unit,actual,cost_rub,forecast,forecast_source "
                "FROM ops.dataset_monthly_values WHERE ops_id=%s ORDER BY month,resource",
                (branch_id,),
            ):
                months[month][resource] = {
                    "unit": unit,
                    "actual": str(actual) if actual is not None else None,
                    "cost_rub": str(cost) if cost is not None else None,
                    "forecast": str(forecast) if forecast is not None else None,
                    "forecast_source": source,
                }
            return {
                "branch_code": row[0],
                "passport": row[1],
                "passport_history": row[2],
                "months": dict(months),
            }

    def branch_passports(self, branch_ids):
        with connection(self._dsn) as db:
            return dict(
                db.execute(
                    "SELECT ops_id,passport FROM ops.dataset_branch_details "
                    "WHERE ops_id=ANY(%s::uuid[])",
                    (list(branch_ids),),
                )
            )
