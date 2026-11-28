import json
from pathlib import Path
import unittest

import joblib
import numpy as np

from heat_features_v2 import A_FEATURES, V2_ONLY_FEATURES, build_features

ROOT = Path(__file__).resolve().parents[1]


class HeatV2BenchmarkTests(unittest.TestCase):
    def test_allowlist_and_frozen_training_manifest(self):
        self.assertTrue(set(A_FEATURES).isdisjoint(V2_ONLY_FEATURES))
        manifest = json.loads((ROOT / "heat_results/v2_benchmark/bundle/model.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["train_end"], "2024-01-01")
        self.assertFalse(set(manifest["features"]) & {"actual", "consumption_gcal", "season_id", "actual_work_temp_c", "actual_nonwork_temp_c"})

    def test_predictions_do_not_depend_on_current_target_or_temperature(self):
        frame = build_features(ROOT / "heat_results/v2_cleaning/D_knn")
        sample = frame[frame.start_date.ge("2025-01-01")].head(80).copy()
        model = joblib.load(ROOT / "heat_results/v2_benchmark/bundle/model.joblib")
        expected = model.predict(sample)
        sample["actual"] = 12345
        sample["actual_work_temp_c"] = -50
        sample["actual_nonwork_temp_c"] = 99
        np.testing.assert_array_equal(model.predict(sample), expected)
        self.assertTrue(np.isfinite(model.predict(sample, force_cold=True)).all())


if __name__ == "__main__":
    unittest.main()
