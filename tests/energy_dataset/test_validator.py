import csv
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from tools.energy_dataset.config import DatasetConfig
from tools.energy_dataset.generate import generate_dataset
from tools.energy_dataset.validate import validate_dataset


class TestValidatorNegativeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.base_dir = Path(cls._tmp.name) / "clean_ds"
        cfg = DatasetConfig(
            total_branches=450,
            knn_holdout_count=24,
            min_peers_per_scenario=2,
        )
        report = generate_dataset(seed=42, output_dir=cls.base_dir, config=cfg)
        if not report.passed:
            raise RuntimeError(f"Fixture failed validation: {report.violation_samples}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _copy_fixture(self, tmp_root: str) -> Path:
        target = Path(tmp_root) / "mutated_ds"
        shutil.copytree(self.base_dir, target)
        return target

    def _mutate_csv(
        self,
        csv_path: Path,
        predicate: object,
        mutator: object,
    ) -> int:
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            headers = list(reader.fieldnames or [])
            rows = list(reader)
        changed = 0
        for row in rows:
            if predicate(row):
                mutator(row)
                changed += 1
                break
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=headers, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return changed

    def _run_validator_cli(self, target_dir: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "tools.energy_dataset.validate",
                "--input",
                str(target_dir),
                "--allow-custom-scale",
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_detects_heated_area_exceeding_total_area_90_to_110_over_100(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_dir = self._copy_fixture(tmp)

            def target_row(row: dict[str, str]) -> bool:
                return row["total_area_m2"] != "" and row["heated_area_m2"] != ""

            def set_110_over_100(row: dict[str, str]) -> None:
                row["total_area_m2"] = "100.0"
                row["heated_area_m2"] = "110.0"

            changed = self._mutate_csv(ds_dir / "public" / "branches.csv", target_row, set_110_over_100)
            self.assertEqual(changed, 1)

            report = validate_dataset(ds_dir, allow_custom_scale=True)
            self.assertFalse(report.passed)
            self.assertGreater(report.rule_violations["passport_physical_invariants"], 0)

            proc = self._run_validator_cli(ds_dir)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Status: FAIL", proc.stdout)

    def test_detects_nonexistent_foreign_key_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_dir = self._copy_fixture(tmp)

            def first_row(_: dict[str, str]) -> bool:
                return True

            def set_fake_location(row: dict[str, str]) -> None:
                row["location_id"] = "LOC-999"

            changed = self._mutate_csv(ds_dir / "public" / "branches.csv", first_row, set_fake_location)
            self.assertEqual(changed, 1)

            report = validate_dataset(ds_dir, allow_custom_scale=True)
            self.assertFalse(report.passed)
            self.assertGreater(report.rule_violations["foreign_keys_exist"], 0)

            proc = self._run_validator_cli(ds_dir)
            self.assertNotEqual(proc.returncode, 0)

    def test_detects_decreasing_cumulative_meter_reading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_dir = self._copy_fixture(tmp)

            def second_valid_reading(row: dict[str, str]) -> bool:
                return row["reading_date"] == "2023-02-01" and row["reading_status"] == "valid"

            def make_decreasing(row: dict[str, str]) -> None:
                row["reading_gcal"] = "1.000"

            changed = self._mutate_csv(ds_dir / "public" / "readings.csv", second_valid_reading, make_decreasing)
            self.assertEqual(changed, 1)

            report = validate_dataset(ds_dir, allow_custom_scale=True)
            self.assertFalse(report.passed)
            self.assertGreater(report.rule_violations["readings_monotonic_and_endpoints"], 0)

            proc = self._run_validator_cli(ds_dir)
            self.assertNotEqual(proc.returncode, 0)

    def test_detects_hdd_inconsistency_and_forbidden_public_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds_dir = self._copy_fixture(tmp)

            def first_row(_: dict[str, str]) -> bool:
                return True

            def corrupt_hdd(row: dict[str, str]) -> None:
                row["hdd_18"] = "99.9"

            self._mutate_csv(ds_dir / "public" / "weather_daily.csv", first_row, corrupt_hdd)
            report = validate_dataset(ds_dir, allow_custom_scale=True)
            self.assertFalse(report.passed)
            self.assertGreater(report.rule_violations["weather_hdd_consistency"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            ds_dir = self._copy_fixture(tmp)
            branches_path = ds_dir / "public" / "branches.csv"
            with branches_path.open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
            rows[0].append("anomaly_label")
            for row in rows[1:]:
                row.append("0")
            with branches_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerows(rows)

            report = validate_dataset(ds_dir, allow_custom_scale=True)
            self.assertFalse(report.passed)
            self.assertGreater(report.rule_violations["no_hidden_fields_in_public"], 0)
