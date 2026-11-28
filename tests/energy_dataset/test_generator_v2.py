import csv
from dataclasses import replace
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.energy_dataset_v2.config import (
    DEFAULT_V2_CONFIG,
    NOT_APPLICABLE_TOKEN,
    NO_ROOF_TOKEN,
    NO_TAMBOUR_TOKEN,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
    V2_CORE_BRANCH_FIELDS,
    V2_FORBIDDEN_PUBLIC_COLUMNS,
    V2_PUBLIC_TABLE_SCHEMAS,
    V2_SECONDARY_BRANCH_FIELDS,
    WAREHOUSE_OBJECT_TYPE,
    WAREHOUSE_ROOM_ID,
)
from tools.energy_dataset.physics import quantize_decimal
from tools.energy_dataset_v2.generate import generate_dataset_v2
from tools.energy_dataset_v2.physics import BranchPassportV2, WeatherDayV2, compute_daily_heat_and_temps
from tools.energy_dataset_v2.validate import validate_dataset_v2


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


class GeneratorV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = Path(tempfile.mkdtemp(prefix="v2_gen_test_"))
        cls.cfg = replace(DEFAULT_V2_CONFIG, total_branches=150, total_locations=15)
        cls.report = generate_dataset_v2(seed=777, output_dir=cls._tmpdir, config=cls.cfg)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmpdir, ignore_errors=True)

    def test_validation_passes_with_zero_violations(self) -> None:
        self.assertTrue(self.report.passed, msg=str(self.report.violation_samples))
        self.assertEqual(self.report.total_violations, 0)

    def test_public_schemas_and_zero_missing_in_clean_fields(self) -> None:
        public_dir = self._tmpdir / "public"
        for filename, expected_cols in V2_PUBLIC_TABLE_SCHEMAS.items():
            headers, rows = _read_csv(public_dir / filename)
            self.assertEqual(tuple(headers), expected_cols)
            self.assertGreater(len(rows), 0)
            self.assertTrue(set(headers).isdisjoint(V2_FORBIDDEN_PUBLIC_COLUMNS))

        _, branches = _read_csv(public_dir / "branches.csv")
        self.assertEqual(len(branches), 150)
        for row in branches:
            for col in set(V2_CORE_BRANCH_FIELDS) | set(V2_SECONDARY_BRANCH_FIELDS):
                self.assertNotEqual(row[col], "", msg=f"{row['branch_id']} missing {col}")

    def test_warehouses_and_room_boiler_balances(self) -> None:
        public_dir = self._tmpdir / "public"
        _, branches = _read_csv(public_dir / "branches.csv")
        _, rooms = _read_csv(public_dir / "rooms.csv")
        _, boilers = _read_csv(public_dir / "boilers.csv")
        _, temps = _read_csv(public_dir / "heat_room_temperatures.csv")

        rooms_by_branch: dict[str, list[dict[str, str]]] = {}
        for rm in rooms:
            rooms_by_branch.setdefault(rm["branch_id"], []).append(rm)

        boilers_by_branch: dict[str, list[dict[str, str]]] = {}
        for bl in boilers:
            boilers_by_branch.setdefault(bl["branch_id"], []).append(bl)

        temps_by_branch: dict[str, list[dict[str, str]]] = {}
        for tm in temps:
            temps_by_branch.setdefault(tm["branch_id"], []).append(tm)

        warehouses = [b for b in branches if b["object_type"] == WAREHOUSE_OBJECT_TYPE]
        self.assertGreater(len(warehouses), 0)
        for wh in warehouses:
            bid = wh["branch_id"]
            self.assertEqual(rooms_by_branch.get(bid, []), [])
            wh_temps = temps_by_branch.get(bid, [])
            self.assertGreater(len(wh_temps), 0)
            self.assertTrue(all(t["room_id"] == WAREHOUSE_ROOM_ID for t in wh_temps))

        non_wh = [b for b in branches if b["object_type"] != WAREHOUSE_OBJECT_TYPE]
        self.assertGreater(len(non_wh), 0)
        self.assertTrue(any(rm["is_double_height"] == SYNTHETIC_TRUE_TOKEN for rm in rooms))
        for br in non_wh:
            b_rooms = rooms_by_branch[br["branch_id"]]
            sum_area = sum(Decimal(r["area_m2"]) for r in b_rooms)
            sum_heat = sum(Decimal(r["area_m2"]) * Decimal(r["heated_share"]) for r in b_rooms)
            sum_vol = sum(Decimal(r["area_m2"]) * Decimal(r["height_m"]) for r in b_rooms)
            self.assertEqual(quantize_decimal(sum_area, 1), Decimal(br["total_area_m2"]))
            self.assertEqual(quantize_decimal(sum_heat, 1), Decimal(br["heated_area_m2"]))
            self.assertEqual(quantize_decimal(sum_vol, 2), Decimal(br["total_volume_m3"]))
            self.assertEqual(sum(int(r["emitter_count"]) for r in b_rooms), int(br["heater_units_count"]))

        for br in branches:
            b_boilers = boilers_by_branch.get(br["branch_id"], [])
            if br["heating_type"].startswith("own_boiler_"):
                self.assertEqual(len(b_boilers), int(br["boiler_count"]))
                sum_kw = sum(Decimal(bl["rated_power_kw"]) for bl in b_boilers).quantize(Decimal("0.01"))
                self.assertEqual(sum_kw, Decimal(br["boiler_total_power_kw"]))
            else:
                self.assertEqual(b_boilers, [])
                self.assertEqual(br["fuel_type"], NOT_APPLICABLE_TOKEN)

    def test_applicability_markers_weather_seasons_and_new_branches(self) -> None:
        public_dir = self._tmpdir / "public"
        _, branches = _read_csv(public_dir / "branches.csv")
        _, meters = _read_csv(public_dir / "meters.csv")
        _, weather = _read_csv(public_dir / "weather_daily.csv")
        _, seasons = _read_csv(public_dir / "heating_seasons.csv")

        meters_by_branch = {m["branch_id"]: m for m in meters}
        new_branches = [b for b in branches if b["active_from"] > "2023-01-01"]
        self.assertGreater(len(new_branches), 0)
        for nb in new_branches:
            mtr = meters_by_branch.get(nb["branch_id"])
            if mtr is not None:
                self.assertEqual(mtr["installed_before_2023"], SYNTHETIC_FALSE_TOKEN)

        self.assertTrue(any(b["roof_material"] == NO_ROOF_TOKEN for b in branches))
        self.assertTrue(any(b["vestibule_state"] == NO_TAMBOUR_TOKEN for b in branches))
        broken_curtains = [
            b
            for b in branches
            if b["has_heat_curtain"] == SYNTHETIC_TRUE_TOKEN
            and b["curtain_operational"] == SYNTHETIC_FALSE_TOKEN
        ]
        self.assertGreater(len(broken_curtains), 0)
        for bc in broken_curtains:
            self.assertGreater(Decimal(bc["curtain_installed_power_kw"]), Decimal("0.00"))

        for wd in weather[:300]:
            self.assertLessEqual(Decimal(wd["t_min_c"]), Decimal(wd["t_mean_c"]))
            self.assertLessEqual(Decimal(wd["t_mean_c"]), Decimal(wd["t_max_c"]))

        self.assertTrue(any(s["season_end_date"] == "" and s["season_duration_days"] == "" for s in seasons))
        self.assertTrue(any(s["season_end_date"] != "" and s["season_start_date"][:4] < s["season_end_date"][:4] for s in seasons))

    def test_paired_physics_ceteris_paribus_laws(self) -> None:
        sc_data = json.loads((self._tmpdir / "evaluation" / "scenarios_truth.json").read_text(encoding="utf-8"))
        checks = sc_data["paired_physics_checks"]
        for name, item in checks.items():
            self.assertTrue(item["passed"], msg=f"Paired physics check failed: {name} -> {item}")

        branch = BranchPassportV2(
            branch_id="OPS-TEST",
            filial_id="UFPS-77",
            filial_name="УФПС Тест",
            location_id="LOC-001",
            missingness_profile="clean",
            synthetic_address="ул. Тестовая, д. 1 (синт.)",
            active_from=date(2023, 1, 1),
            object_type="urban_standard",
            placement_type="detached",
            building_archetype="detached_brick_soviet",
            total_area_m2=Decimal("180.0"),
            heated_area_m2=Decimal("160.0"),
            avg_ceiling_height_m=Decimal("3.00"),
            total_volume_m3=Decimal("540.00"),
            heated_volume_m3=Decimal("480.00"),
            building_floors=1,
            branch_on_top_floor=NOT_APPLICABLE_TOKEN,
            build_year=1998,
            has_major_overhaul=SYNTHETIC_FALSE_TOKEN,
            last_overhaul_year=NOT_APPLICABLE_TOKEN,
            cooled_area_m2=Decimal("40.0"),
            wall_material="brick",
            insulation_level="modern_standard",
            insulation_material="mineral_wool",
            window_type="pvc_double_pane",
            adjacent_heated_spaces=NOT_APPLICABLE_TOKEN,
            facade_area_m2=Decimal("150.0"),
            facade_glazing_ratio=Decimal("0.220"),
            door_airtightness="standard",
            window_airtightness="standard",
            roof_in_thermal_envelope=SYNTHETIC_TRUE_TOKEN,
            roof_material="metal_profile",
            roof_insulated="yes",
            floor_material="concrete_on_ground",
            floor_insulated="partial",
            thermal_bridges_level="moderate",
            has_vestibule=SYNTHETIC_TRUE_TOKEN,
            vestibule_state="standard_vestibule",
            vestibule_heated=SYNTHETIC_FALSE_TOKEN,
            gate_count=0,
            gate_total_area_m2=Decimal("0.00"),
            exterior_door_count=2,
            exterior_door_total_area_m2=Decimal("4.20"),
            gates_included_in_door_minutes=SYNTHETIC_FALSE_TOKEN,
            has_heat_curtain=SYNTHETIC_TRUE_TOKEN,
            curtain_operational=SYNTHETIC_TRUE_TOKEN,
            curtain_installed_power_kw=Decimal("10.00"),
            heating_type="central_water",
            weather_automation="basic",
            weekly_schedule="mon_sat_8_20",
            fuel_type=NOT_APPLICABLE_TOKEN,
            boiler_count=0,
            boiler_total_power_kw=Decimal("0.00"),
            heater_units_count=10,
            dominant_emitter_type="radiator",
            zonal_control_capable=SYNTHETIC_TRUE_TOKEN,
            hydraulic_balancing_present=SYNTHETIC_TRUE_TOKEN,
            pipe_insulation_state="good",
            target_indoor_temp_c=Decimal("20.5"),
            has_meter=True,
            accounting_boundary="branch_individual",
            meter_scope="heating_only",
            payment_scheme="gcal_metered",
            individual_efficiency_factor=1.0,
            building_area_multiplier=1.0,
            initial_reading_gcal=Decimal("100.000"),
            boiler_weighted_efficiency=1.0,
            underheat_cap_factor=0.70,
        )
        mild = WeatherDayV2("LOC-001", date(2025, 1, 15), Decimal("0.0"), Decimal("-2.0"), Decimal("2.0"), Decimal("18.0"), True, "LOC-001-S3")
        frost = WeatherDayV2("LOC-001", date(2025, 1, 16), Decimal("-20.0"), Decimal("-24.0"), Decimal("-16.0"), Decimal("38.0"), True, "LOC-001-S3")

        q_mild, _, _, _, _ = compute_daily_heat_and_temps(branch, mild, 20.0)
        q_frost, _, _, _, _ = compute_daily_heat_and_temps(branch, frost, 20.0)
        self.assertGreater(q_frost, q_mild)

        q_d10, _, t_d10, _, _ = compute_daily_heat_and_temps(branch, frost, 10.0, supply_cap_ratio=1.5)
        q_d90, _, _, _, _ = compute_daily_heat_and_temps(branch, frost, 90.0, supply_cap_ratio=1.5)
        self.assertGreater(q_d90, q_d10)
        fixed_cap = q_d10 * 0.90
        _, _, t_cap10, _, _ = compute_daily_heat_and_temps(branch, frost, 10.0, max_daily_supply_gcal=fixed_cap)
        _, _, t_cap90, _, _ = compute_daily_heat_and_temps(branch, frost, 90.0, max_daily_supply_gcal=fixed_cap)
        self.assertLess(t_cap90, t_cap10)
        self.assertEqual(branch.target_indoor_temp_c, Decimal("20.5"))
        self.assertGreater(t_d10, t_cap90)

        broken = replace(branch, curtain_operational=SYNTHETIC_FALSE_TOKEN)
        q_curt_on, _, _, _, _ = compute_daily_heat_and_temps(branch, frost, 75.0)
        q_curt_off, _, _, _, _ = compute_daily_heat_and_temps(broken, frost, 75.0)
        self.assertGreater(q_curt_off, q_curt_on)
        self.assertEqual(branch.curtain_installed_power_kw, broken.curtain_installed_power_kw)

        q_norm, _, tw_norm, tn_norm, _ = compute_daily_heat_and_temps(branch, frost, 25.0)
        q_over, _, tw_over, tn_over, _ = compute_daily_heat_and_temps(branch, frost, 25.0, overheat_multiplier=0.75)
        q_undr, _, tw_undr, tn_undr, _ = compute_daily_heat_and_temps(branch, frost, 25.0, supply_cap_ratio=0.55)
        self.assertGreater(q_over, q_norm)
        self.assertGreater(q_norm, q_undr)
        self.assertGreater(tw_over, tw_norm)
        self.assertGreater(tw_norm, tw_undr)
        self.assertGreater(tn_over, tn_norm)
        self.assertGreater(tn_norm, tn_undr)

        limited = replace(
            branch, boiler_count=1, boiler_total_power_kw=Decimal("1.00"),
            boiler_weighted_efficiency=90.0,
        )
        capacity = 24 * 0.000859845 * 0.90
        for overheat in (0.0, 0.75, 2.0):
            with self.subTest(overheat=overheat):
                delivered, _, actual_temp, _, _ = compute_daily_heat_and_temps(
                    limited, frost, 25.0, overheat_multiplier=overheat,
                )
                self.assertLessEqual(delivered, capacity + 1e-12)
                self.assertLess(actual_temp, float(branch.target_indoor_temp_c))
        for field, material in [
            ("roof_material", "concrete_slab"),
            ("floor_material", "wood_joist"),
            ("insulation_material", "eps_foam"),
        ]:
            with self.subTest(field=field):
                changed = compute_daily_heat_and_temps(
                    replace(branch, **{field: material}), frost, 25.0,
                )[0]
                self.assertNotEqual(changed, q_norm)

    def test_reproducibility_same_seed_and_distinct_other_seed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v2_repro_") as tmp:
            root = Path(tmp)
            cfg = replace(DEFAULT_V2_CONFIG, total_branches=120, total_locations=12)
            dir_a = root / "run_a"
            dir_b = root / "run_b"
            dir_c = root / "run_c"

            rep_a = generate_dataset_v2(seed=20260405, output_dir=dir_a, config=cfg)
            rep_b = generate_dataset_v2(seed=20260405, output_dir=dir_b, config=cfg)
            rep_c = generate_dataset_v2(seed=20260406, output_dir=dir_c, config=cfg)

            self.assertTrue(rep_a.passed)
            self.assertTrue(rep_b.passed)
            self.assertTrue(rep_c.passed)

            man_a = json.loads((dir_a / "manifest.json").read_text(encoding="utf-8"))
            man_b = json.loads((dir_b / "manifest.json").read_text(encoding="utf-8"))
            man_c = json.loads((dir_c / "manifest.json").read_text(encoding="utf-8"))

            self.assertEqual(man_a["archive_sha256"], man_b["archive_sha256"])
            validation_text = (dir_a / "VALIDATION_REPORT.md").read_text(encoding="utf-8")
            self.assertIn("manifest.json", validation_text)
            self.assertNotIn(man_a["archive_sha256"], validation_text)
            self.assertEqual(man_a["public_tables"], man_b["public_tables"])
            self.assertEqual(
                (dir_a / "heat-operations-v2.zip").read_bytes(),
                (dir_b / "heat-operations-v2.zip").read_bytes(),
            )
            self.assertNotEqual(man_a["archive_sha256"], man_c["archive_sha256"])
            self.assertTrue(validate_dataset_v2(dir_c, allow_custom_scale=True).passed)


if __name__ == "__main__":
    unittest.main()
