import numpy as np
import pandas as pd


def assess_peers(frame: pd.DataFrame, month: str, fallback: np.ndarray) -> pd.DataFrame:
    start = pd.Timestamp(month + "-01")
    end = start + pd.offsets.MonthBegin(1)
    targets = frame[frame.start_date.eq(start.strftime("%Y-%m-%d")) & frame.end_date.eq(end.strftime("%Y-%m-%d")) & frame.is_admissible].copy()
    targets["expected_gcal"] = fallback[targets.index]
    targets["method_used"] = np.where(targets.past_intensity.notna(), "history_norm", "passport_weather_cold_start")
    targets["fallback_reason"] = np.where(targets.past_intensity.notna(), "insufficient_peers", "no_branch_history")
    targets["peer_count"] = 0
    historical = frame[frame.is_admissible & ~frame.is_holdout & frame.end_date.le(start.strftime("%Y-%m-%d")) & frame.start_date.ge((start - pd.DateOffset(months=24)).strftime("%Y-%m-%d")) & frame.hdd_per_day.ge(5)]
    historical = historical.assign(cold_days=historical.cold_share * historical.duration_days)
    history = historical.groupby("branch_id").agg(actual=("actual", "sum"), area_hdd=("area_hdd", "sum"), days=("duration_days", "sum"), hours=("operating_hours_interval", "sum"), cold_days=("cold_days", "sum"))
    history = history[history.days.ge(90) & history.area_hdd.gt(0)]
    registry = frame.drop_duplicates("branch_id").set_index("branch_id")
    donors = registry.join(history[["actual", "area_hdd", "days", "hours", "cold_days"]], rsuffix="_history", how="inner")
    donors["hours_per_day"] = history.hours / history.days
    donors["historical_cold_share"] = history.cold_days / history.days
    donors["intensity"] = history.actual / history.area_hdd
    for row in targets.itertuples():
        if row.hdd_per_day < 5 or row.cold_share < 0.2 or row.operating_hours_interval <= 0:
            targets.loc[row.Index, "fallback_reason"] = "low_heating_load"
            continue
        pool = donors[donors.index != row.branch_id]
        base = pool.placement_type.eq(row.placement_type) & pool.heating_type.eq(row.heating_type)
        daily_hours = row.operating_hours_interval / row.duration_days
        base &= pool.hours_per_day.between(daily_hours * 0.7, daily_hours / 0.7)
        base &= (pool.historical_cold_share - row.cold_share).abs().le(0.30)
        exact = base & pool.climate_profile.eq(row.climate_profile) & pool.object_type.eq(row.object_type) & pool.heated_area_m2.between(row.heated_area_m2 * 0.5, row.heated_area_m2 * 2)
        climate_distance = (pool.annual_mean_temp_c - row.annual_mean_temp_c).abs() / 3 + (pool.annual_temp_amp_c - row.annual_temp_amp_c).abs() / 4
        relaxed = base & climate_distance.le(1.5) & (pool.annual_mean_temp_c - row.annual_mean_temp_c).abs().le(3) & pool.heated_area_m2.between(row.heated_area_m2 * 0.35, row.heated_area_m2 * 2.85)
        for method, mask, max_spread in [("peer_exact", exact, 0.8), ("peer_relaxed", relaxed, 1.0)]:
            selected = pool[mask].copy()
            selected["distance"] = np.abs(np.log(selected.heated_area_m2 / row.heated_area_m2)) + climate_distance.loc[selected.index]
            selected = selected.sort_values(["distance", "branch_id"]).head(15)
            if len(selected) < 5:
                continue
            q1, median, q3 = np.quantile(selected.intensity, [0.25, 0.5, 0.75])
            if median <= 0 or (q3 - q1) / median > max_spread:
                continue
            targets.loc[row.Index, ["expected_gcal", "method_used", "fallback_reason", "peer_count"]] = [median * row.area_hdd, method, "none" if method == "peer_exact" else "insufficient_peers", len(selected)]
            break
    return targets[["branch_id", "interval_id", "expected_gcal", "method_used", "fallback_reason", "peer_count"]]
