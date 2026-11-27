"""Rank synthetic heat consumption for one closed month against historical peers."""

import argparse
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from heat_features import prepare, table


FACT = "branch_attributed_gcal"
MIN_HISTORY_DAYS = 90
MIN_PEERS = 5
MAX_PEERS = 15
MIN_TERRITORY_BRANCHES = 5
MIN_HDD_PER_DAY = 5


def month_bounds(month):
    start = date.fromisoformat(f"{month}-01")
    end = date(start.year + start.month // 12, start.month % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def validate_intervals(frame):
    ordered = frame.assign(
        start_date=pd.to_datetime(frame.start_date, errors="coerce"),
        end_date=pd.to_datetime(frame.end_date, errors="coerce"),
    ).sort_values(["branch_id", "start_date", "end_date"])
    prev_end = ordered.groupby("branch_id").end_date.shift()
    invalid = (
        ordered.start_date.isna()
        | ordered.end_date.isna()
        | ordered.start_date.ge(ordered.end_date)
        | (prev_end.notna() & ordered.start_date.lt(prev_end))
    )
    if invalid.any():
        ids = ordered.loc[invalid, "interval_id"].head(5).tolist()
        raise ValueError(f"Invalid or overlapping intervals: {ids}")


def peer_candidates(history, branch):
    candidates = history[
        history.branch_id.ne(branch.branch_id)
        & history.placement_type.eq(branch.placement_type)
        & history.climate_profile.eq(branch.climate_profile)
        & history.heated_area_used.between(branch.heated_area_used / 2, branch.heated_area_used * 2)
    ].copy()
    candidates["distance"] = np.log(candidates.heated_area_used / branch.heated_area_used).abs()
    return candidates.sort_values(["distance", "branch_id"]).head(MAX_PEERS)


def rank(rows, key):
    ranked_index = rows["index"].where(rows.reason.isna())
    rows["rank"] = ranked_index.rank(method="min").astype("Int64")
    rows["status"] = np.where(rows["rank"].notna(), "ranked", "unranked")
    return rows.sort_values(["rank", key], ignore_index=True)


def score_branches(registry, frame, month, observed_only=False):
    start, end = month_bounds(month)
    cutoff = f"{start[:4]}-01-01"
    month_rows = frame[frame.start_date.eq(start) & frame.end_date.eq(end)]

    admissible = (
        np.isfinite(frame.area_hdd) & frame.area_hdd.gt(0)
        & np.isfinite(frame[FACT]) & frame[FACT].ge(0)
        & np.isfinite(frame.hdd_per_day) & frame.hdd_per_day.ge(MIN_HDD_PER_DAY)
        & frame.duration_days.gt(0)
    )
    if observed_only:
        admissible &= frame.area_source.eq("observed")

    history = frame[
        admissible & frame.end_date.le(cutoff)
        & frame.placement_type.ne("unknown") & frame.climate_profile.notna()
    ].groupby("branch_id", as_index=False).agg(
        days=("duration_days", "sum"),
        gcal=(FACT, "sum"),
        area_hdd=("area_hdd", "sum"),
        heated_area_used=("heated_area_used", "first"),
        placement_type=("placement_type", "first"),
        climate_profile=("climate_profile", "first"),
    )
    history = history[history.days.ge(MIN_HISTORY_DAYS)].copy()
    history["intensity"] = history.gcal / history.area_hdd

    monthly = month_rows[
        ["branch_id", FACT, "area_hdd", "duration_days", "hdd_per_day",
         "heated_area_used", "area_source", "placement_type"]
    ].rename(columns={FACT: "fact_gcal", "duration_days": "days_observed"})
    result = registry.merge(monthly, on="branch_id", how="left", validate="one_to_one")
    result["month"] = month
    result["is_synthetic"] = True
    result["days_observed"] = result.days_observed.fillna(0).astype(int)
    result["peer_count"] = 0
    result["peer_ids"] = ""
    result["expected_gcal"] = np.nan
    result["reason"] = pd.Series(pd.NA, index=result.index, dtype="string")

    for offset, branch in enumerate(result.itertuples(index=False)):
        if branch.days_observed == 0:
            reason = "missing_comparable_month"
        elif not np.isfinite(branch.fact_gcal) or branch.fact_gcal < 0:
            reason = "invalid_consumption"
        elif not np.isfinite(branch.heated_area_used) or branch.heated_area_used <= 0:
            reason = "missing_area"
        elif observed_only and branch.area_source != "observed":
            reason = "area_imputed"
        elif not np.isfinite(branch.hdd_per_day) or branch.hdd_per_day < MIN_HDD_PER_DAY:
            reason = "insufficient_hdd"
        elif branch.placement_type == "unknown" or pd.isna(branch.climate_profile):
            reason = "missing_peer_features"
        else:
            peers = peer_candidates(history, branch)
            result.loc[offset, "peer_count"] = len(peers)
            result.loc[offset, "peer_ids"] = "|".join(peers.branch_id)
            if len(peers) < MIN_PEERS:
                reason = "insufficient_peers"
            else:
                expected = peers.intensity.median() * branch.area_hdd
                if np.isfinite(expected) and expected > 0:
                    result.loc[offset, "expected_gcal"] = expected
                    continue
                reason = "invalid_expectation"
        result.loc[offset, "reason"] = reason

    result["index"] = 100 * result.fact_gcal / result.expected_gcal
    result["excess_heat_gcal"] = (result.fact_gcal - result.expected_gcal).clip(lower=0)
    result["excess_heat_pct"] = 100 * result.excess_heat_gcal / result.expected_gcal
    return rank(result, "branch_id")


def score_territories(branches, territories, key, month):
    registered = branches.groupby(key).size().rename("registered_branches")
    eligible = branches[branches["rank"].notna()].copy()
    eligible["excess_heat_gcal"] = (eligible.fact_gcal - eligible.expected_gcal).clip(lower=0)
    scored = eligible.groupby(key).agg(
        scored_branches=("branch_id", "size"),
        fact_gcal=("fact_gcal", "sum"),
        expected_gcal=("expected_gcal", "sum"),
        excess_heat_gcal=("excess_heat_gcal", "sum"),
    )
    result = territories.merge(registered, on=key, how="left", validate="one_to_one")
    result = result.merge(scored, on=key, how="left", validate="one_to_one")
    for name in ["registered_branches", "scored_branches"]:
        result[name] = result[name].fillna(0).astype(int)
    result["coverage"] = result.scored_branches / result.registered_branches.replace(0, np.nan)
    result["month"] = month
    result["is_synthetic"] = True
    result["index"] = 100 * result.fact_gcal / result.expected_gcal
    result["excess_heat_pct"] = 100 * result.excess_heat_gcal / result.expected_gcal
    result["reason"] = pd.Series(pd.NA, index=result.index, dtype="string")
    result.loc[result.scored_branches.lt(MIN_TERRITORY_BRANCHES), "reason"] = "insufficient_branches"
    result.loc[result.scored_branches.eq(0), "reason"] = "no_scored_branches"
    result["excess_heat_rank"] = (
        result.excess_heat_pct.where(result.reason.isna()).rank(method="min").astype("Int64")
    )
    return rank(result, key)


def leaderboard(archive, month, observed_only=False):
    start, end = month_bounds(month)
    cutoff = f"{start[:4]}-01-01"
    intervals = table(archive, "heat_intervals")
    if start[:4] <= intervals.start_date.min()[:4]:
        raise ValueError("The selected year needs prior years of history")
    if end > intervals.end_date.max():
        raise ValueError("The selected month extends beyond the available readings")
    if intervals.interval_id.isna().any() or intervals.interval_id.duplicated().any():
        raise ValueError("Expected unique, nonempty heat interval IDs")
    donors = intervals.loc[
        intervals.end_date.le(cutoff) & intervals.is_individual_comparable
        & intervals.meter_scope.eq("heating_only"), "branch_id"
    ].unique()

    locations = table(archive, "locations")[
        ["location_id", "settlement_name", "region_code", "region_name", "climate_profile"]
    ]
    registry = table(archive, "branches")[
        ["branch_id", "location_id", "synthetic_address"]
    ].merge(locations, how="left", on="location_id", validate="many_to_one")
    if registry.branch_id.isna().any() or registry.branch_id.duplicated().any():
        raise ValueError("Expected unique, nonempty branch IDs")
    if locations.location_id.isna().any() or registry.region_code.isna().any():
        raise ValueError("Every branch must reference a known location and region")

    features = prepare(archive, donors).merge(
        registry[["branch_id", "climate_profile"]], on="branch_id", validate="many_to_one"
    )
    validate_intervals(features)
    branches = score_branches(registry, features, month, observed_only)
    return {
        "branches": branches,
        "locations": score_territories(branches, locations, "location_id", month),
        "regions": score_territories(
            branches, locations[["region_code", "region_name"]].drop_duplicates(), "region_code", month
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--month", required=True, help="Closed reporting month in YYYY-MM format")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--observed-only", action="store_true")
    args = parser.parse_args()

    with ZipFile(args.archive) as archive:
        tables = leaderboard(archive, args.month, observed_only=args.observed_only)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        rows.to_csv(args.output / f"{name}.csv", index=False, lineterminator="\n")
        print(f"{name}: {rows['rank'].notna().sum()}/{len(rows)} ranked")


if __name__ == "__main__":
    main()
