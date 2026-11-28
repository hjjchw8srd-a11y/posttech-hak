from pathlib import Path

import pandas as pd


def monthly_comfort(directory: Path) -> pd.DataFrame:
    observations = pd.read_csv(directory / "heat_room_temperatures.csv", keep_default_na=False)
    rooms = pd.read_csv(directory / "rooms.csv", keep_default_na=False)
    branches = pd.read_csv(directory / "branches.csv", keep_default_na=False).set_index("branch_id")
    volume = dict(zip(rooms.room_id, rooms.area_m2 * rooms.height_m * rooms.heated_share))
    observations["weight"] = observations.room_id.map(volume)
    warehouses = observations.room_id.eq("WAREHOUSE_MAIN")
    observations.loc[warehouses, "weight"] = observations.loc[warehouses, "branch_id"].map(branches.heated_volume_m3)
    if observations.weight.isna().any():
        raise ValueError("Missing heated room volume")
    for field in ["actual_work_temp_c", "actual_nonwork_temp_c", "target_indoor_temp_c"]:
        observations[field] *= observations.weight
    grouped = observations.groupby(["branch_id", "month"])[["weight", "actual_work_temp_c", "actual_nonwork_temp_c", "target_indoor_temp_c"]].sum()
    for field in ["actual_work_temp_c", "actual_nonwork_temp_c", "target_indoor_temp_c"]:
        grouped[field] /= grouped.weight.replace(0, float("nan"))
    grouped["comfort_status"] = (grouped.actual_work_temp_c < grouped.target_indoor_temp_c - 1.5).map({True: "below_target", False: "within_target"})
    return grouped.reset_index()
