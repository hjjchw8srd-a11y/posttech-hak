"""Compare individually metered branches in the same closed heating month."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from export_resource_usage import SCHEDULES, work_time
from heat_leaderboard import MIN_HDD_PER_DAY, MIN_PEERS, MAX_PEERS, month_bounds


@dataclass(frozen=True)
class PeerRules:
    min_peers: int = MIN_PEERS
    max_iqr_ratio: float = .8
    minimum_excess: float = .30


def operating_months(branches, months, logs):
    if logs.duplicated(["branch_id", "month"]).any():
        raise ValueError("Operating hours require unique branch months")
    schedules = [work_time(int(month[:4]), int(month[5:]), schedule)[1] if schedule in SCHEDULES else np.nan
                 for schedule in branches.weekly_schedule.unique() for month in months]
    lookup = pd.Series(schedules, index=pd.MultiIndex.from_product([branches.weekly_schedule.unique(), months]))
    operations = branches[["branch_id", "weekly_schedule"]].merge(pd.DataFrame({"month": months}), how="cross")
    key = pd.MultiIndex.from_frame(operations[["weekly_schedule", "month"]])
    operations["scheduled_hours"] = lookup.reindex(key).to_numpy()
    operations = operations.merge(logs[["branch_id", "month", "operating_hours"]],
                                  on=["branch_id", "month"], how="left", validate="one_to_one")
    actual = pd.to_numeric(operations.operating_hours, errors="raise")
    if (actual.notna() & (~np.isfinite(actual) | actual.lt(0) | actual.gt(31 * 24))).any():
        raise ValueError("Invalid monthly operating hours")
    operations["hours_source"] = np.select([actual.notna(), operations.scheduled_hours.notna()],
                                            ["reported", "schedule"], default="unavailable")
    operations["operating_hours"] = actual.fillna(operations.scheduled_hours)
    return operations.drop(columns="weekly_schedule")


def peer_values(selected, branch):
    outcome = dict(count=len(selected), ids="|".join(selected.branch_id), expected_gcal=np.nan,
                   lower_gcal=np.nan, upper_gcal=np.nan, iqr_ratio=np.nan,
                   insulation_known=int(pd.notna(selected.insulation_level).sum()),
                   same_insulation=int((selected.insulation_level == branch.insulation_level).sum()),
                   glazing_known=int(pd.notna(selected.window_type).sum()),
                   same_glazing=int((selected.window_type == branch.window_type).sum()), reason=None)
    if len(selected) < MIN_PEERS:
        return dict(outcome, reason="insufficient_peers")
    lower, q1, median, q3, upper = np.quantile(selected.intensity, [.10, .25, .50, .75, .90])
    if median <= 0:
        return dict(outcome, reason="invalid_expectation")
    spread = (q3 - q1) / median
    return dict(outcome, expected_gcal=median * branch.area_hdd, lower_gcal=lower * branch.area_hdd,
                upper_gcal=upper * branch.area_hdd, iqr_ratio=spread)


def score_month(registry, intervals, operations, month):
    start, end = month_bounds(month)
    fields = ["branch_id", "actual_gcal", "area_hdd", "hdd_per_day", "cold_share"]
    closed = intervals.loc[intervals.start_date.eq(start) & intervals.end_date.eq(end), fields]
    rows = registry.merge(closed, on="branch_id", how="left", validate="one_to_one")
    rows = rows.merge(operations.loc[operations.month.eq(month)].drop(columns="month"),
                      on="branch_id", how="left", validate="one_to_one")
    rows["month"] = month
    rows["is_synthetic"] = True
    hours = rows.operating_hours
    rows["reason"] = np.select([
        rows.heating_type.eq("electric_only"), rows.accounting_boundary.eq("whole_building_shared"),
        rows.meter_scope.eq("heating_and_dhw"), rows.meter_scope.isna(),
        rows.heated_area_used.isna() | rows.heated_area_used.le(0), rows.actual_gcal.isna(),
        rows.actual_gcal.lt(0) | ~np.isfinite(rows.actual_gcal), rows.hdd_per_day.lt(MIN_HDD_PER_DAY)
        | rows.cold_share.lt(.20), hours.isna(), hours.eq(0) | hours.lt(.70 * rows.scheduled_hours),
        rows[["object_type", "placement_type", "climate_profile", "heating_type"]].isna().any(axis=1)],
        ["electric_heating", "shared_meter", "heat_and_hot_water", "no_heat_meter", "missing_area",
         "missing_month_boundary", "invalid_consumption", "low_heating_load",
         "unknown_operating_hours", "modified_operations", "missing_peer_features"], default="")
    eligible = rows[rows.reason.eq("")].copy()
    eligible["intensity"] = eligible.actual_gcal / eligible.area_hdd
    rows["object_group"] = rows.object_type.str.startswith("rural_", na=False)
    eligible["object_group"] = rows.loc[eligible.index, "object_group"]
    keys = ["climate_profile", "placement_type", "heating_type", "object_group"]
    reference = []
    for _, group in eligible.groupby(keys, observed=True):
        pool = group.to_records(index=False)
        for branch in pool:
            area, hours, cold = branch.heated_area_used, branch.operating_hours, branch.cold_share
            candidates = pool[(pool.branch_id != branch.branch_id)
                & (area / 2 <= pool.heated_area_used) & (pool.heated_area_used <= area * 2)
                & (hours * .70 <= pool.operating_hours) & (pool.operating_hours <= hours / .70)
                & (cold - .30 <= pool.cold_share) & (pool.cold_share <= cold + .30)]
            distance = (
                np.abs(np.log(candidates.heated_area_used / area))
                + np.abs(np.log(candidates.operating_hours / hours))
                + np.abs(candidates.cold_share - cold)
                + .45 * (candidates.object_type != branch.object_type)
            )
            ordered = candidates[np.lexsort((candidates.branch_id, distance))]
            primary = peer_values(ordered[:MAX_PEERS], branch)
            external = peer_values(ordered[ordered.location_id != branch.location_id][:MAX_PEERS], branch)
            reference.append(dict(branch_id=branch.branch_id, **primary,
                external_count=external["count"], external_iqr_ratio=external["iqr_ratio"],
                external_expected_gcal=external["expected_gcal"], external_upper_gcal=external["upper_gcal"]))
    names = ["branch_id", "count", "ids", "expected_gcal", "lower_gcal", "upper_gcal",
             "iqr_ratio", "insulation_known", "same_insulation", "glazing_known",
             "same_glazing", "reason", "external_count", "external_iqr_ratio", "external_expected_gcal",
             "external_upper_gcal"]
    reference = pd.DataFrame(reference, columns=names).rename(columns=dict(reason="peer_reason",
                                                                           count="peer_count", ids="peer_ids"))
    rows = rows.merge(reference, on="branch_id", how="left", validate="one_to_one")
    rows["reason"] = rows.reason.replace("", pd.NA).fillna(rows.pop("peer_reason"))
    rows["peer_count"] = rows.peer_count.fillna(0).astype(int)
    rows["fact_gcal"] = rows.actual_gcal
    return rows.drop(columns="object_group")


def apply_rules(raw, rules):
    rows = raw.copy()
    rows.loc[rows.reason.isna() & rows.peer_count.lt(rules.min_peers), "reason"] = "insufficient_peers"
    rows.loc[rows.reason.isna() & rows.iqr_ratio.gt(rules.max_iqr_ratio), "reason"] = "wide_peer_range"
    minimum = 1 + rules.minimum_excess + np.where(rows.cold_share < .5, .15, 0.)
    rows["threshold_gcal"] = np.maximum(rows.expected_gcal * minimum, rows.upper_gcal).where(rows.reason.isna())
    external_valid = rows.external_count.ge(rules.min_peers) & rows.external_iqr_ratio.le(rules.max_iqr_ratio)
    rows["external_threshold_gcal"] = np.maximum(rows.external_expected_gcal * minimum,
                                                 rows.external_upper_gcal).where(external_valid)
    rows["index"] = 100 * rows.fact_gcal / rows.expected_gcal
    rows["excess_heat_gcal"] = (rows.fact_gcal - rows.expected_gcal).clip(lower=0)
    rows["excess_heat_pct"] = 100 * rows.excess_heat_gcal / rows.expected_gcal
    rows["peer_alert"] = rows.actual_gcal.gt(rows.threshold_gcal)
    rows["external_alert"] = rows.actual_gcal.gt(rows.external_threshold_gcal)
    return rows


def route_reviews(rows, quality, notices=None):
    rows = rows.sort_values(["branch_id", "month"]).reset_index(drop=True)
    rows["recent_alerts"] = 0
    assessed = rows[rows.reason.isna()]
    serial_month = pd.PeriodIndex(assessed.month, freq="M").asi8
    hits = assessed.peer_alert.astype(int)
    group = assessed.branch_id
    month = pd.Series(serial_month, index=assessed.index)
    recent = hits.copy()
    for lag in (1, 2):
        previous = hits.groupby(group).shift(lag).fillna(0).astype(int)
        recent += previous.where(month - month.groupby(group).shift(lag) <= 4, 0)
    rows.loc[recent.index, "recent_alerts"] = recent
    # Latest status requires a covered interval. A complaint alone is a request for checks.
    if not quality.empty:
        affected = quality[quality.status.isin(["prepare_claim", "counterparty_confirmed", "received",
                                                 "inspect_building", "review_contract_party"])].copy()
        affected["month"] = affected.period_start.str[:7]
        keys = pd.MultiIndex.from_frame(affected[["branch_id", "month"]])
        comfort = pd.MultiIndex.from_frame(rows[["branch_id", "month"]]).isin(keys)
        rows.loc[comfort & rows.reason.isna(), "reason"] = "heat_quality_review"
    coverage = rows.external_threshold_gcal.notna()
    cities = rows.assign(has_external=coverage).groupby(["month", "location_id"], as_index=False).agg(
        assessed_branches=("has_external", "sum"), flagged_branches=("external_alert", "sum"))
    same = cities.assessed_branches.ge(5) & cities.flagged_branches.mul(2).ge(cities.assessed_branches)
    cities["external_signal"] = same
    if notices is not None:
        cities = cities.merge(notices[["month", "location_id", "notice"]],
                             on=["month", "location_id"], how="left", validate="one_to_one")
    else:
        cities["notice"] = pd.NA
    cities = cities[cities.external_signal | cities.notice.notna()].copy()
    cities["review_basis"] = np.select([cities.external_signal & cities.notice.notna(), cities.external_signal],
                                        ["external_peers_and_notice", "external_peers"], default="service_notice")
    cities["is_synthetic"] = True
    city_months = pd.MultiIndex.from_frame(cities[["month", "location_id"]])
    markers = pd.MultiIndex.from_frame(rows[["month", "location_id"]]).isin(city_months)
    rows["city_review"] = markers
    # A severe local departure can be investigated alongside a citywide event.
    severe = rows["index"].ge(160) & rows.peer_alert
    rows["review_scope"] = np.select([
        rows.reason.notna(), markers & severe, markers, rows.peer_alert & rows.recent_alerts.ge(2),
        rows.peer_alert, rows.actual_gcal.lt(rows.lower_gcal)],
        ["unrated", "city_and_branch", "city", "inspect_building", "check_operations", "check_low_use"],
        default="none")
    return rows, cities
