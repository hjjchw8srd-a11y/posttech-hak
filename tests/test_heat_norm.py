import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
import pandas as pd

from heat_features import CATEGORIES, table
from heat_norm import (PASSPORT, fit_model, enrich, periods, predict, save_bundle, score_bundle)
from evaluate_heat_alerts import COHORTS, METHODS
from tune_heat import TARGET, columns


class HeatNormTests(unittest.TestCase):
    def test_report_year_readings_cannot_change_norm_or_threshold(self):
        root = Path(__file__).resolve().parents[1]
        with ZipFile(root / "data" / "synthetic" / "leaderboard-demo.zip") as archive:
            _, _, original = periods(archive)
            def modified_table(source, name):
                rows = table(source, name)
                if name == "heat_intervals":
                    mask = rows.start_date.ge("2025-01-01")
                    for field in (TARGET, "consumption_gcal", "end_reading_gcal", "cost_rub"):
                        rows.loc[mask, field] = rows.loc[mask, field] * 2
                return rows
            with patch("tune_heat.table", modified_table), patch("heat_features.table", modified_table):
                _, _, modified = periods(archive)
        self.assertGreater(modified[TARGET].sum(), original[TARGET].sum())
        observed = ["expected_gcal", "q95_cal95"]
        pd.testing.assert_frame_equal(score_bundle(original)[observed], score_bundle(modified)[observed])

    def test_daily_weather_is_causal_and_end_exclusive(self):
        frame = pd.DataFrame(dict(branch_id=["B", "B"], location_id=["L", "L"],
            start_date=["2025-01-01", "2025-01-02"], end_date=["2025-01-02", "2025-01-04"]))
        daily = pd.DataFrame(dict(location_id=["L"] * 4, date=pd.date_range("2025-01-01", periods=4),
                                  t_mean_c=[0, 10, 10, -35]))
        passport = pd.DataFrame({"branch_id": ["B"], **{k: [1] for k in PASSPORT}})
        result = enrich(frame, daily, passport)
        self.assertEqual(result.cold_hdd.tolist(), [18., 0.])
        self.assertEqual(result.smooth_cold_hdd.tolist(), [18., 16.])
        with self.assertRaisesRegex(ValueError, "consecutive"):
            enrich(frame, daily.drop(index=1), passport)

    def test_saved_model_scores_without_readings_or_target(self):
        frame = pd.DataFrame({k: np.arange(1, 31, dtype=float) for k in columns("history")
                              if k not in CATEGORIES})
        for field in CATEGORIES:
            frame[field] = pd.Categorical(["wall"] * len(frame))
        for field in ["cold_hdd", "smooth_cold_hdd", "degree_days_12", "degree_days_15", *PASSPORT]:
            frame[field] = 2.
        frame["interval_id"] = frame.index.astype(str)
        frame[TARGET] = np.arange(len(frame)) / 2
        spec = dict(family="lgb", mode="specific", leaves=5, minimum=3, rate=.1, rounds=10)
        point = fit_model(frame, spec, .0001)
        upper = fit_model(frame, spec, .0001, quantile=True)
        corrections = {k: dict.fromkeys(COHORTS, 0.) for k, (_, level) in METHODS.items() if level}
        with TemporaryDirectory(prefix="тепло-") as tmp:
            save_bundle(Path(tmp), spec, .0001, point, upper, corrections, {})
            actual = score_bundle(frame.drop(columns=TARGET), Path(tmp))
        np.testing.assert_allclose(actual.expected_gcal, predict(point, frame, spec, .0001))
        np.testing.assert_allclose(actual.expected_gcal, actual.weather_reference_gcal + actual.model_adjustment_gcal)
        self.assertTrue(actual.q95_cal95.ge(actual.expected_gcal).all())
