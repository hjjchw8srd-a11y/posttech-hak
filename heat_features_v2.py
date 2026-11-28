from pathlib import Path

import numpy as np
import pandas as pd

from tools.energy_dataset_v2.cleaning import is_holdout

A_FEATURES = [
    "object_type", "placement_type", "total_area_m2", "heated_area_m2", "avg_ceiling_height_m",
    "building_floors", "build_year", "wall_material", "insulation_level", "window_type",
    "adjacent_heated_spaces", "heating_type", "weather_automation", "climate_profile",
    "duration_days", "hdd_18", "area_hdd", "hdd_per_day", "cold_share", "cold_hdd",
    "smooth_cold_hdd", "degree_days_12", "degree_days_15", "month_cos", "month_sin",
]
B_FEATURES = [
    "heated_volume_m3", "total_volume_m3", "annual_mean_temp_c", "annual_temp_amp_c",
    "t_min_c", "t_max_c", "diurnal_temp_range", "heating_season_active",
    "season_elapsed_days", "operating_hours_interval", "door_open_minutes_per_day_interval",
    "weekly_schedule", "building_archetype", "branch_on_top_floor", "has_major_overhaul",
    "last_overhaul_year", "cooled_area_m2", "facade_area_m2", "facade_glazing_ratio",
    "door_airtightness", "window_airtightness", "insulation_material", "roof_in_thermal_envelope",
    "roof_material", "roof_insulated", "floor_material", "floor_insulated", "thermal_bridges_level",
    "has_vestibule", "vestibule_state", "vestibule_heated", "gate_count", "gate_total_area_m2",
    "exterior_door_count", "exterior_door_total_area_m2", "has_heat_curtain", "curtain_operational",
    "curtain_installed_power_kw", "fuel_type", "boiler_count", "boiler_total_power_kw",
    "heater_units_count", "dominant_emitter_type", "zonal_control_capable", "hydraulic_balancing_present",
    "pipe_insulation_state", "target_indoor_temp_c",
]
HISTORY_FEATURES = ["past_intensity", "past_heat_estimate", "weather_reference_gcal"]
CORE_FEATURES = [
    "object_type", "placement_type", "total_area_m2", "heated_area_m2", "avg_ceiling_height_m",
    "building_floors", "heating_type", "duration_days", "hdd_18", "area_hdd", "hdd_per_day",
    "cold_share", "cold_hdd", "smooth_cold_hdd", "degree_days_12", "degree_days_15", "month_cos",
    "month_sin", "heated_volume_m3", "total_volume_m3", "target_indoor_temp_c",
    "annual_mean_temp_c", "annual_temp_amp_c", "t_min_c", "t_max_c", "diurnal_temp_range",
    "heating_season_active", "season_elapsed_days", "operating_hours_interval", "weekly_schedule",
    "branch_on_top_floor", "has_major_overhaul", "roof_in_thermal_envelope", "has_vestibule",
    "gate_count", "exterior_door_count", "has_heat_curtain", "boiler_count",
]
V2_ONLY_FEATURES = set(B_FEATURES)


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, keep_default_na=False)


def build_features(directory: Path, cutoff: str = "2024-01-01") -> pd.DataFrame:
    branches = read_csv(directory / "branches.csv")
    locations = read_csv(directory / "locations.csv")
    intervals = read_csv(directory / "heat_intervals.csv")
    frame = intervals.merge(branches.drop(columns=["heated_area_m2", "location_id"]), on="branch_id", validate="many_to_one")
    frame = frame.merge(locations[["location_id", "climate_profile", "annual_mean_temp_c", "annual_temp_amp_c"]], on="location_id", validate="many_to_one")
    frame["is_admissible"] = frame.accounting_boundary.eq("branch_individual") & frame.meter_scope.eq("heating_only")
    frame["is_holdout"] = frame.branch_id.map(is_holdout)
    numeric = [
        "total_area_m2", "heated_area_m2", "avg_ceiling_height_m", "building_floors", "build_year",
        "duration_days", "hdd_18", "heated_volume_m3", "total_volume_m3", "last_overhaul_year",
        "cooled_area_m2", "facade_area_m2", "facade_glazing_ratio", "gate_count", "gate_total_area_m2",
        "exterior_door_count", "exterior_door_total_area_m2", "curtain_installed_power_kw",
        "boiler_count", "boiler_total_power_kw", "heater_units_count", "target_indoor_temp_c",
    ]
    for field in numeric:
        frame[field] = pd.to_numeric(frame[field], errors="coerce")
    frame["actual"] = pd.to_numeric(frame.branch_attributed_gcal, errors="coerce")
    frame["area_hdd"] = frame.heated_area_m2 * frame.hdd_18
    frame["hdd_per_day"] = frame.hdd_18 / frame.duration_days
    angle = pd.to_datetime(frame.start_date).dt.month * 2 * np.pi / 12
    frame["month_cos"], frame["month_sin"] = np.cos(angle), np.sin(angle)
    weather = read_csv(directory / "weather_daily.csv").sort_values(["location_id", "date"])
    weather["cold_share"] = weather.t_mean_c.le(8).astype(float)
    weather["cold_hdd"] = weather.hdd_18.where(weather.t_mean_c.le(8), 0)
    smoothed = weather.groupby("location_id").t_mean_c.transform(lambda x: x.rolling(5, min_periods=1).mean())
    weather["smooth_cold_hdd"] = weather.hdd_18.where(smoothed.le(8), 0)
    weather["degree_days_12"] = (12 - weather.t_mean_c).clip(lower=0)
    weather["degree_days_15"] = (15 - weather.t_mean_c).clip(lower=0)
    weather["heating_season_active"] = weather.heating_season_active.astype(str).str.lower().eq("true").astype(float)
    weather["diurnal_temp_range"] = weather.t_max_c - weather.t_min_c
    weather["active_hdd_18"] = weather.hdd_18 * weather.heating_season_active
    summed = ["cold_share", "cold_hdd", "smooth_cold_hdd", "degree_days_12", "degree_days_15",
              "t_min_c", "t_max_c", "heating_season_active", "diurnal_temp_range", "active_hdd_18"]
    prefix = weather.groupby("location_id")[summed].cumsum()
    prefix.index = pd.MultiIndex.from_arrays([weather.location_id, (pd.to_datetime(weather.date) + pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")])
    first = weather.drop_duplicates("location_id")
    zeros = pd.DataFrame(0.0, index=pd.MultiIndex.from_arrays([first.location_id, first.date]), columns=summed)
    prefix = pd.concat([zeros, prefix])
    start_keys = pd.MultiIndex.from_frame(frame[["location_id", "start_date"]])
    end_keys = pd.MultiIndex.from_frame(frame[["location_id", "end_date"]])
    values = prefix.reindex(end_keys).to_numpy() - prefix.reindex(start_keys).to_numpy()
    if not np.isfinite(values).all():
        raise ValueError("Missing weather for a source interval")
    for index, field in enumerate(summed):
        frame[field] = values[:, index]
    for field in ["cold_share", "t_min_c", "t_max_c", "heating_season_active", "diurnal_temp_range"]:
        frame[field] /= frame.duration_days
    seasons = read_csv(directory / "heating_seasons.csv")
    starts = seasons.set_index("season_id").season_start_date.to_dict()
    weather["season_start"] = weather.season_id.map(starts)
    elapsed = (pd.to_datetime(weather.date) - pd.to_datetime(weather.season_start)).dt.days.add(1).fillna(0)
    elapsed_lookup = dict(zip(zip(weather.location_id, weather.date), elapsed))
    last_days = (pd.to_datetime(frame.end_date) - pd.Timedelta(days=1)).dt.strftime("%Y-%m-%d")
    frame["season_elapsed_days"] = [elapsed_lookup.get((loc, day), 0) for loc, day in zip(frame.location_id, last_days)]
    operations = read_csv(directory / "heat_operation_hours.csv").set_index(["branch_id", "month"])
    op_hours = pd.to_numeric(operations.operating_hours).to_dict()
    op_doors = pd.to_numeric(operations.door_open_minutes_per_day, errors="coerce").to_dict()
    hours, doors = [], []
    for row in frame[["branch_id", "start_date", "end_date"]].itertuples(index=False):
        start, end = pd.Timestamp(row.start_date), pd.Timestamp(row.end_date)
        weighted_doors, interval_hours = [], 0.0
        for month_start in pd.date_range(start.replace(day=1), end - pd.Timedelta(days=1), freq="MS"):
            next_month = month_start + pd.offsets.MonthBegin(1)
            days = (min(end, next_month) - max(start, month_start)).days
            key = (row.branch_id, month_start.strftime("%Y-%m"))
            interval_hours += op_hours.get(key, 0) * days / (next_month - month_start).days
            weighted_doors.append(op_doors.get(key, np.nan) * days)
        hours.append(interval_hours)
        doors.append(sum(weighted_doors) / (end - start).days)
    frame["operating_hours_interval"], frame["door_open_minutes_per_day_interval"] = hours, doors
    frame = frame.sort_values(["branch_id", "start_date"]).reset_index(drop=True)
    train_cold = frame.is_admissible & ~frame.is_holdout & frame.end_date.le(cutoff) & frame.hdd_per_day.ge(18) & frame.actual.gt(0)
    intensities = (frame.actual / frame.area_hdd.replace(0, np.nan)).where(train_cold)
    history = intensities.groupby(frame.branch_id).transform(lambda x: x.expanding(min_periods=2).median().shift())
    frozen = intensities.groupby(frame.branch_id).agg(["median", "count"])
    fixed_history = frame.branch_id.map(frozen["median"]).where(frame.branch_id.map(frozen["count"]).ge(2))
    frame["past_intensity"] = history.where(frame.start_date.lt(cutoff), fixed_history)
    frame.loc[frame.is_holdout, "past_intensity"] = np.nan
    reference = float(intensities.median())
    if not np.isfinite(reference):
        raise ValueError("No training history for reference")
    frame["past_heat_estimate"] = frame.past_intensity * frame.area_hdd
    frame["weather_reference_gcal"] = frame.past_intensity.fillna(reference) * frame.heated_area_m2 * frame.cold_hdd
    frame["heating_load_index"] = frame.heated_area_m2 * (
        frame.active_hdd_18 + (frame.target_indoor_temp_c - 18) * frame.heating_season_active * frame.duration_days
    ).clip(lower=0)
    load_intensity = (frame.actual / frame.heating_load_index.replace(0, np.nan)).where(train_cold)
    expanding_load = load_intensity.groupby(frame.branch_id).transform(lambda x: x.expanding(min_periods=2).median().shift())
    frozen_load = load_intensity.groupby(frame.branch_id).agg(["median", "count"])
    fixed_load = frame.branch_id.map(frozen_load["median"]).where(frame.branch_id.map(frozen_load["count"]).ge(2))
    load_history = expanding_load.where(frame.start_date.lt(cutoff), fixed_load).where(~frame.is_holdout)
    frame["passport_heat_reference_gcal"] = frame.heating_load_index * float(load_intensity.median())
    frame["physical_heat_reference_gcal"] = frame.heating_load_index * load_history.fillna(float(load_intensity.median()))
    assert set(A_FEATURES).isdisjoint(V2_ONLY_FEATURES)
    return frame
