import json
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from zipfile import ZipFile

import pandas as pd
from evaluate_heat_alerts import tariff_records
from export_heat_cards import estimate_cost
from export_heat_operations import PEER_GUIDANCE, RULES, peer_inputs, quality_data, service_notices
from heat_features import table
from heat_leaderboard import month_bounds
from heat_peers import PeerRules, apply_rules, route_reviews
from tune_heat import make_split

from app.schemas.ml_demo import SourcePeerDTO
from app.storage.forecast_codec import PUBLIC_ROOT

DEMO_MONTH = "2025-02"
REVIEW_SCOPES = {"inspect_building", "check_operations", "city_and_branch", "city", "check_low_use"}


@lru_cache(maxsize=4)
def uses_operations(payload: bytes) -> bool:
    with ZipFile(BytesIO(payload)) as archive:
        return PUBLIC_ROOT + "heat_quality_terms.json" in archive.namelist()


def number(value) -> str | None:
    return str(Decimal(str(round(float(value), 5)))) if pd.notna(value) else None


@lru_cache(maxsize=3)
def peer_features(payload):
    with ZipFile(BytesIO(payload)) as archive:
        previous, current = make_split(archive, 2025)
        return pd.concat([previous, current], ignore_index=True)


@lru_cache(maxsize=18)
def month_peers(payload, month):
    with ZipFile(BytesIO(payload)) as archive:
        _, _, result = peer_inputs(archive, [month], peer_features(payload))
    return result


@lru_cache(maxsize=12)
def peer_assessments(payload: bytes, month: str) -> dict[str, SourcePeerDTO]:
    with ZipFile(BytesIO(payload)) as probe:
        if PUBLIC_ROOT + "rooms.csv" in probe.namelist():
            from app.services.source_peers_v2 import assessments

            return assessments(payload, month)
    start, end = month_bounds(month)
    cutoff = end + "T00:00:00Z"
    months = pd.period_range(end=month, periods=5, freq="M").astype(str)
    if not ("2023-01" <= month <= "2025-12"):
        return {}
    raw = pd.concat([month_peers(payload, item) for item in months if item >= "2023-01"])
    with ZipFile(BytesIO(payload)) as archive:
        quality, _ = quality_data(archive, cutoff)
        notices = service_notices(archive, cutoff)
        intervals = table(archive, "heat_intervals")
        costs = tariff_records(archive)
        contracts = table(archive, "contracts").set_index("branch_id").payment_scheme.to_dict()
    monthly = intervals[intervals.start_date.eq(start) & intervals.end_date.eq(end)]
    monthly = monthly.set_index("branch_id")
    rules = PeerRules(**json.loads(RULES.read_text(encoding="utf-8")))
    assessments, _ = route_reviews(apply_rules(raw, rules), quality, notices)
    results = {}
    for row in assessments[assessments.month.eq(month)].itertuples(index=False):
        reason = str(row.reason) if pd.notna(row.reason) else None
        branch = row.branch_id
        payment = contracts[branch]
        cost = None
        excess = None if reason else number(row.excess_heat_gcal)
        if payment == "fixed_rent_all_inclusive":
            cost = "0.00"
        elif excess is not None and branch in monthly.index:
            interval = monthly.loc[branch].copy()
            interval["excess_gcal"] = excess
            _, estimate, _ = estimate_cost(interval, costs)
            cost = f"{estimate:.2f}" if estimate is not None else None
        actual = row.fact_gcal
        if pd.isna(actual) and branch in monthly.index:
            actual = monthly.loc[branch].branch_attributed_gcal
        results[branch] = SourcePeerDTO(
            month=month,
            actual=number(actual),
            expected=number(row.expected_gcal) if not reason else None,
            lower=number(row.lower_gcal) if not reason else None,
            upper=number(row.upper_gcal) if not reason else None,
            threshold=number(row.threshold_gcal),
            count=row.peer_count,
            reason=reason,
            score=number(row.index) if not reason and row.review_scope != "check_low_use" else None,
            alert=bool(row.peer_alert and not reason and row.review_scope != "city"),
            review=row.review_scope,
            advice=PEER_GUIDANCE.get(row.review_scope),
            excess=excess,
            excess_cost=cost,
            payment_scheme=payment,
        )
    return results


def peer_coverage(rows: list[SourcePeerDTO]) -> tuple[Decimal | None, int]:
    eligible = [row for row in rows if row.score is not None and row.excess is not None]
    expected = sum((Decimal(row.expected) for row in eligible), Decimal(0))
    excess = sum((Decimal(row.excess) for row in eligible), Decimal(0))
    share = 100 * excess / expected if expected else None
    return share, len(eligible)
