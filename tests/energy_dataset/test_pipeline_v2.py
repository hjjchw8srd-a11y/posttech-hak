import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tools.energy_dataset_v2.cleaning import PrimaryImputer, aggregate, canonical_imputation, is_holdout, load_raw
from tools.energy_dataset_v2.raw_import import digest_frame, read_table

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "data/synthetic/energy_v2"


class PipelineV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cleaned, cls.conflicts = load_raw(DATASET / "raw_import/C")
        cls.masked, _ = load_raw(DATASET / "raw_import/D")

    def test_reversible_corruption_recovers_all_public_records(self):
        output = aggregate(self.cleaned)
        for source in (DATASET / "public").glob("*.csv"):
            with self.subTest(table=source.stem):
                self.assertEqual(digest_frame(read_table(source), source.stem), digest_frame(output[source.stem], source.stem))
        self.assertEqual(len(self.conflicts), 1)

    def test_raw_loader_does_not_read_public_or_evaluation(self):
        original = Path.open
        def guarded(path, *args, **kwargs):
            self.assertNotIn("public", path.parts)
            self.assertNotIn("evaluation", path.parts)
            return original(path, *args, **kwargs)
        with patch.object(Path, "open", guarded):
            loaded, _ = load_raw(DATASET / "raw_import/D")
        self.assertEqual(len(loaded["branches"]), 2000)

    def test_train_ids_exclude_new_and_unseen_objects(self):
        imputer = PrimaryImputer("native").fit(self.masked)
        registry = {r["branch_id"]: r for r in self.masked["branches"]}
        self.assertTrue(all(registry[bid]["active_from"] == "2023-01-01" and not is_holdout(bid) for bid in imputer.train_ids))

    def test_unknown_boiler_is_not_partial_sum(self):
        tables = copy.deepcopy(self.cleaned)
        tables["boilers"] = [
            {"boiler_id": "B1", "branch_id": "OPS-X", "rated_power_kw": "100.00"},
            {"boiler_id": "B2", "branch_id": "OPS-X", "rated_power_kw": ""},
        ]
        tables["branches"] = [{"branch_id": "OPS-X", "object_type": "warehouse"}]
        tables["warehouse_equipment"] = [{"branch_id": "OPS-X", "heater_units_count": "2", "dominant_emitter_type": "radiators"}]
        result = aggregate(tables)["branches"][0]
        self.assertEqual(result["boiler_total_power_kw"], "")
        tables["boilers"][1]["rated_power_kw"] = "50.00"
        self.assertEqual(aggregate(tables)["branches"][0]["boiler_total_power_kw"], "150.00")

    def test_missingness_is_secondary_and_bounded(self):
        report = json.loads((DATASET / "evaluation/corruption_report.json").read_text(encoding="utf-8"))
        for key, count in report["statistics"].items():
            if key.endswith(":eligible"):
                hidden = report["statistics"][key.replace(":eligible", ":hidden")]
                self.assertTrue(0.05 <= hidden / count <= 0.15)
        masks = json.loads((DATASET / "evaluation/masked_values.json").read_text(encoding="utf-8"))
        self.assertTrue(all(row["field"] not in {"branch_id", "heated_volume_m3", "target_indoor_temp_c", "has_heat_curtain", "boiler_count"} for row in masks))

    def test_canonical_load_is_idempotent(self):
        from tools.energy_dataset_v2.cleaning import normalize
        schema = json.loads((DATASET / "raw_import/C/schema.json").read_text(encoding="utf-8"))
        for table, rows in self.cleaned.items():
            for row in rows[:20]:
                self.assertEqual(row, {field: normalize(value, field, schema[table]) for field, value in row.items()})

    def test_imputed_construction_year_respects_known_overhaul(self):
        self.assertEqual(canonical_imputation("build_year", 2015, {"last_overhaul_year": "2005"}), "2005")
        self.assertEqual(canonical_imputation("build_year", 2015, {"last_overhaul_year": "not_applicable"}), "2015")


if __name__ == "__main__":
    unittest.main()
