import csv
from dataclasses import replace
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.energy_dataset_v2.config import (
    DEFAULT_V2_CONFIG,
    SYNTHETIC_FALSE_TOKEN,
    SYNTHETIC_TRUE_TOKEN,
    WAREHOUSE_OBJECT_TYPE,
)
from tools.energy_dataset_v2.generate import generate_dataset_v2
from tools.energy_dataset_v2.validate import validate_dataset_v2


def _mutate_csv(path: Path, mutate_fn) -> None:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    new_fieldnames, new_rows = mutate_fn(fieldnames, rows)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=new_fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(new_rows)


class ValidatorV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._base_dir = Path(tempfile.mkdtemp(prefix="v2_val_base_"))
        cfg = replace(DEFAULT_V2_CONFIG, total_branches=150, total_locations=15)
        rep = generate_dataset_v2(seed=555, output_dir=cls._base_dir, config=cfg)
        if not rep.passed:
            raise RuntimeError(f"Base v2 fixture failed validation: {rep.violation_samples}")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._base_dir, ignore_errors=True)

    def _copy_base(self, root: Path) -> Path:
        target = root / "dataset"
        shutil.copytree(self._base_dir, target)
        return target

    def test_valid_fixture_passes(self) -> None:
        report = validate_dataset_v2(self._base_dir, allow_custom_scale=True)
        self.assertTrue(report.passed)
        self.assertEqual(report.total_violations, 0)

    def test_rejects_corrupted_interval_aggregates_and_temperatures(self) -> None:
        cases = [
            ("heat_intervals.csv", {"hdd_18": "999999.0", "avg_temp_c": "99.0"}),
            ("heat_intervals.csv", {"cost_rub": "999999999.00"}),
            ("heat_intervals.csv", {"months_spanned": "99"}),
            ("heat_room_temperatures.csv", {"actual_work_temp_c": "999.0"}),
            ("heat_room_temperatures.csv", {"actual_nonwork_temp_c": "-999.0"}),
            ("heat_room_temperatures.csv", {"actual_work_temp_c": "NaN"}),
            ("heat_room_temperatures.csv", {"month": "2026-01"}),
        ]
        for filename, changes in cases:
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as tmp:
                dataset = self._copy_base(Path(tmp))
                def mutate(fields, rows):
                    rows[0].update(changes)
                    return fields, rows
                _mutate_csv(dataset / "public" / filename, mutate)
                report = validate_dataset_v2(dataset, allow_custom_scale=True)
                self.assertFalse(report.passed)

    def test_rejects_missing_core_field(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                rows[0]["heated_volume_m3"] = ""
                return fields, rows
            _mutate_csv(ds / "public" / "branches.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["passport_core_and_enum_invariants"], 0)

    def test_rejects_forbidden_column_in_public_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                fields = fields + ["individual_efficiency_factor"]
                for r in rows:
                    r["individual_efficiency_factor"] = "1.0"
                return fields, rows
            _mutate_csv(ds / "public" / "branches.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["no_hidden_fields_in_public"], 0)

    def test_rejects_warehouse_with_rooms_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            with (ds / "public" / "branches.csv").open("r", encoding="utf-8", newline="") as handle:
                wh = next(r for r in csv.DictReader(handle) if r["object_type"] == WAREHOUSE_OBJECT_TYPE)
            def mutate(fields, rows):
                sample = dict(rows[0])
                sample["room_id"] = "RM-999999"
                sample["branch_id"] = wh["branch_id"]
                rows.append(sample)
                return fields, rows
            _mutate_csv(ds / "public" / "rooms.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["rooms_boilers_and_warehouse_balances"], 0)

    def test_rejects_room_area_balance_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                rows[0]["area_m2"] = "999.9"
                return fields, rows
            _mutate_csv(ds / "public" / "rooms.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["rooms_boilers_and_warehouse_balances"], 0)

    def test_rejects_boiler_power_sum_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                rows[0]["rated_power_kw"] = "999.00"
                return fields, rows
            _mutate_csv(ds / "public" / "boilers.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["rooms_boilers_and_warehouse_balances"], 0)

    def test_rejects_no_roof_and_broken_curtain_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                for r in rows:
                    if r["roof_in_thermal_envelope"] == SYNTHETIC_FALSE_TOKEN:
                        r["roof_material"] = "metal_profile"
                        break
                for r in rows:
                    if r["has_heat_curtain"] == SYNTHETIC_TRUE_TOKEN:
                        r["curtain_installed_power_kw"] = "0.00"
                        break
                return fields, rows
            _mutate_csv(ds / "public" / "branches.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreaterEqual(rep.rule_violations["passport_physical_and_applicability_invariants"], 2)

    def test_rejects_weather_min_above_mean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                rows[0]["t_min_c"] = "25.0"
                rows[0]["t_mean_c"] = "10.0"
                rows[0]["t_max_c"] = "26.0"
                return fields, rows
            _mutate_csv(ds / "public" / "weather_daily.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["weather_seasons_operations_temperatures"], 0)

    def test_rejects_wrong_installed_before_2023_for_new_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            with (ds / "public" / "branches.csv").open("r", encoding="utf-8", newline="") as handle:
                nb_ids = {r["branch_id"] for r in csv.DictReader(handle) if r["active_from"] > "2023-01-01"}
            def mutate(fields, rows):
                for r in rows:
                    if r["branch_id"] in nb_ids:
                        r["installed_before_2023"] = SYNTHETIC_TRUE_TOKEN
                        break
                return fields, rows
            _mutate_csv(ds / "public" / "meters.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["heating_meter_contract_consistency"], 0)

    def test_rejects_room_temperature_target_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = self._copy_base(Path(tmp))
            def mutate(fields, rows):
                rows[0]["target_indoor_temp_c"] = "14.1"
                return fields, rows
            _mutate_csv(ds / "public" / "heat_room_temperatures.csv", mutate)
            rep = validate_dataset_v2(ds, allow_custom_scale=True)
            self.assertFalse(rep.passed)
            self.assertGreater(rep.rule_violations["weather_seasons_operations_temperatures"], 0)


if __name__ == "__main__":
    unittest.main()
