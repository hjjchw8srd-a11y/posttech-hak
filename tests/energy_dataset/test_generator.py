import csv
import json
from pathlib import Path
import random
import tempfile
import unittest

from tools.energy_dataset.config import (
    DEFAULT_CONFIG,
    DEMO_PASSPORT_COMPLETENESS,
    DESCRIPTIVE_PASSPORT_FIELDS,
    DatasetConfig,
    NOT_APPLICABLE_TOKEN,
    REQUIRED_PASSPORT_FIELDS,
)
from tools.energy_dataset.generate import generate_dataset
from tools.energy_dataset.geography import LOCATIONS_CATALOG, REGIONS
from tools.energy_dataset.physics import allocate_branches_per_location, quantize_decimal
from tools.energy_dataset.validate import validate_dataset


class TestGeographyAndDistribution(unittest.TestCase):
    def test_catalog_has_100_locations_and_30_regions(self) -> None:
        self.assertEqual(len(LOCATIONS_CATALOG), 100)
        self.assertEqual(len(REGIONS), 30)
        region_codes = {loc.region_code for loc in LOCATIONS_CATALOG}
        self.assertEqual(len(region_codes), 30)
        loc_ids = {loc.location_id for loc in LOCATIONS_CATALOG}
        self.assertEqual(len(loc_ids), 100)

    def test_uneven_branch_allocation_sums_to_2000(self) -> None:
        counts = allocate_branches_per_location(
            LOCATIONS_CATALOG, DEFAULT_CONFIG.total_branches, random.Random(42)
        )
        self.assertEqual(sum(counts.values()), 2000)
        self.assertGreater(max(counts.values()), min(counts.values()) * 5)


class TestReproducibilityAndSeeds(unittest.TestCase):
    def test_same_seed_produces_byte_identical_csvs(self) -> None:
        small_cfg = DatasetConfig(
            total_branches=450,
            knn_holdout_count=24,
            min_peers_per_scenario=2,
        )
        with tempfile.TemporaryDirectory() as tmp:
            dir_a = Path(tmp) / "run_a"
            dir_b = Path(tmp) / "run_b"
            report_a = generate_dataset(seed=77, output_dir=dir_a, config=small_cfg)
            report_b = generate_dataset(seed=77, output_dir=dir_b, config=small_cfg)
            self.assertTrue(report_a.passed)
            self.assertTrue(report_b.passed)
            for rel_path in sorted((dir_a / "public").glob("*.csv")):
                other = dir_b / "public" / rel_path.name
                self.assertEqual(
                    rel_path.read_bytes(),
                    other.read_bytes(),
                    f"Non-deterministic bytes in {rel_path.name}",
                )
            self.assertEqual(
                (dir_a / "evaluation" / "scenarios_truth.json").read_bytes(),
                (dir_b / "evaluation" / "scenarios_truth.json").read_bytes(),
            )

    def test_different_seed_generates_valid_distinct_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dir_a = Path(tmp) / "seed_42"
            dir_b = Path(tmp) / "seed_123"
            small_cfg = DatasetConfig(
                total_branches=450,
                knn_holdout_count=24,
                min_peers_per_scenario=2,
            )
            generate_dataset(seed=42, output_dir=dir_a, config=small_cfg)
            generate_dataset(seed=123, output_dir=dir_b, config=DEFAULT_CONFIG)
            val_a = validate_dataset(dir_a, allow_custom_scale=True)
            val_b = validate_dataset(dir_b, allow_custom_scale=False)
            self.assertTrue(val_a.passed, val_a.violation_samples)
            self.assertTrue(val_b.passed, val_b.violation_samples)
            self.assertNotEqual(
                (dir_a / "public" / "branches.csv").read_bytes(),
                (dir_b / "public" / "branches.csv").read_bytes(),
            )


class TestPassportProfiles(unittest.TestCase):
    def test_required_passport_fields_are_never_masked_in_demo(self) -> None:
        config = DatasetConfig(
            total_branches=450,
            min_peers_per_scenario=2,
            target_passport_completeness=DEMO_PASSPORT_COMPLETENESS,
            require_core_passports=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = generate_dataset(seed=77, output_dir=root, config=config)
            self.assertTrue(report.passed, report.violation_samples)
            self.assertAlmostEqual(
                report.metrics["completeness_ratio"], DEMO_PASSPORT_COMPLETENESS, places=3,
            )
            with (root / "public/branches.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            for row in rows:
                for name in REQUIRED_PASSPORT_FIELDS:
                    self.assertNotIn(row[name], ("", NOT_APPLICABLE_TOKEN), (row["branch_id"], name))
            self.assertTrue(any(row["insulation_level"] == "" for row in rows))
            with (root / "evaluation/knn_heated_area_truth.csv").open(
                encoding="utf-8", newline="",
            ) as stream:
                self.assertEqual(list(csv.DictReader(stream)), [])


class TestDomainRulesAndScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out_dir = Path(cls._tmp.name) / "ds"
        cls.report = generate_dataset(seed=42, output_dir=cls.out_dir, config=DEFAULT_CONFIG)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _read_csv(self, rel: str) -> list[dict[str, str]]:
        with (self.out_dir / rel).open("r", encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def test_full_generation_passes_all_validator_rules(self) -> None:
        self.assertTrue(self.report.passed, self.report.violation_samples)
        self.assertEqual(self.report.table_row_counts["locations.csv"], 100)
        self.assertEqual(self.report.table_row_counts["branches.csv"], 2000)
        self.assertEqual(self.report.table_row_counts["weather_daily.csv"], 109600)

    def test_completeness_near_70_percent_and_varies_by_filial(self) -> None:
        ratio = float(self.report.metrics["completeness_ratio"])
        self.assertGreaterEqual(ratio, 0.68)
        self.assertLessEqual(ratio, 0.72)

        branches = self._read_csv("public/branches.csv")
        by_filial: dict[str, list[dict[str, str]]] = {}
        for row in branches:
            by_filial.setdefault(row["filial_id"], []).append(row)

        insul_miss_77 = sum(1 for r in by_filial["FIL-77"] if r["insulation_level"] == "") / len(by_filial["FIL-77"])
        insul_miss_78 = sum(1 for r in by_filial["FIL-78"] if r["insulation_level"] == "") / len(by_filial["FIL-78"])
        ceil_miss_78 = sum(1 for r in by_filial["FIL-78"] if r["avg_ceiling_height_m"] == "") / len(by_filial["FIL-78"])
        ceil_miss_52 = sum(1 for r in by_filial["FIL-52"] if r["avg_ceiling_height_m"] == "") / len(by_filial["FIL-52"])
        self.assertGreater(insul_miss_77, insul_miss_78 + 0.10)
        self.assertGreater(ceil_miss_78, ceil_miss_52 + 0.10)

    def test_recurring_building_archetypes_appear_across_multiple_climates(self) -> None:
        branches = self._read_csv("public/branches.csv")
        locations = {r["location_id"]: r for r in self._read_csv("public/locations.csv")}
        climates_by_arch: dict[str, set[str]] = {}
        for row in branches:
            arch = row["building_archetype"]
            if arch:
                climates_by_arch.setdefault(arch, set()).add(
                    locations[row["location_id"]]["climate_profile"]
                )
        self.assertGreaterEqual(len(climates_by_arch), 5)
        for arch, climates in climates_by_arch.items():
            self.assertGreaterEqual(len(climates), 4, f"{arch} appeared in too few climates")

    def test_knn_targets_masked_without_leaking_to_heat_intervals(self) -> None:
        knn_truth = self._read_csv("evaluation/knn_heated_area_truth.csv")
        branches = {r["branch_id"]: r for r in self._read_csv("public/branches.csv")}
        intervals = self._read_csv("public/heat_intervals.csv")
        self.assertEqual(len(knn_truth), DEFAULT_CONFIG.knn_holdout_count)
        knn_ids = {r["branch_id"] for r in knn_truth}
        for bid in knn_ids:
            self.assertNotEqual(branches[bid]["total_area_m2"], "")
            self.assertEqual(branches[bid]["heated_area_m2"], "")
        for row in intervals:
            if row["branch_id"] in knn_ids:
                self.assertEqual(row["heated_area_m2"], "")

        ref_with_both = [
            r
            for r in branches.values()
            if r["total_area_m2"] != "" and r["heated_area_m2"] != ""
        ]
        self.assertGreaterEqual(len(ref_with_both), 900)

    def test_leap_day_and_summer_zero_and_tariff_uncertainty_exist(self) -> None:
        intervals = self._read_csv("public/heat_intervals.csv")
        feb_2024 = [r for r in intervals if r["start_date"] == "2024-02-01" and r["end_date"] == "2024-03-01"]
        self.assertGreater(len(feb_2024), 1000)
        for row in feb_2024:
            self.assertEqual(row["duration_days"], "29")
        self.assertGreater(self.report.metrics["measured_zero_intervals"], 1000)
        self.assertGreater(self.report.metrics["uncertain_tariff_gap_intervals"], 5)
        self.assertGreater(self.report.metrics["shared_unallocated_intervals"], 1000)

    def test_defense_scenarios_and_quantize_helper(self) -> None:
        self.assertEqual(str(quantize_decimal(-0.0001, 1)), "0.0")
        scenarios = json.loads(
            (self.out_dir / "evaluation" / "scenarios_truth.json").read_text(encoding="utf-8")
        )
        sc1 = scenarios["scenario_1_cold_snap"]
        self.assertGreater(float(sc1["feb_2025_hdd_18"]), float(sc1["feb_2024_hdd_18"]))
        self.assertGreater(float(sc1["feb_2025_gcal"]), float(sc1["feb_2024_gcal"]))

        sc2 = scenarios["scenario_2_thaw_overheating"]
        self.assertGreater(float(sc2["excess_gcal"]), 2.0)
        self.assertGreater(float(sc2["excess_cost_rub"]), 4000.0)

        sc3 = scenarios["scenario_3_tariff_hike"]
        self.assertGreater(float(sc3["nov_2025_cost_rub"]), float(sc3["nov_2024_cost_rub"]) * 1.25)

        sc4 = scenarios["scenario_4_missed_reading"]
        self.assertEqual(sc4["combined_duration_days"], 59)
        self.assertEqual(sc4["combined_period"], ["2025-01-01", "2025-03-01"])
