import unittest

import numpy as np
import pandas as pd

from tools.energy_dataset.train_ml import history_features
from tools.energy_dataset_v2.gas_personnel import PERSONNEL_TARGET, clean_inputs
from tools.energy_dataset_v2.split_training import add_history_and_split, forecast_weather


class GasPersonnelTest(unittest.TestCase):
    def test_clean_inputs_keeps_latest_revision_and_preserves_missing_and_zero(self):
        raw = pd.DataFrame([
            ('A', '2025-01-01', 1, '-1'),
            ('A', '2025-01-01', 2, '1,25'),
            ('A', '2025-02-01', 1, '0'),
            ('A', '2025-03-01', 1, '-1'),
            ('A', '2025-04-01', 1, ''),
        ], columns=['branch_id', 'month', 'revision', 'value'])
        result = clean_inputs(raw, ['value'])
        self.assertEqual(result.value.iloc[:2].tolist(), [1.25, 0])
        self.assertTrue(result.value.iloc[2:].isna().all())
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            clean_inputs(pd.concat([raw, raw.iloc[:1]]), ['value'])

    def test_calendar_gap_does_not_become_previous_month(self):
        rows = pd.DataFrame({'branch_id': ['A', 'A', 'A'], PERSONNEL_TARGET: [100., 150., 175.],
                             'month': pd.to_datetime(['2024-01-01', '2024-03-01', '2024-04-01'])})
        result = add_history_and_split(rows, PERSONNEL_TARGET)
        self.assertTrue(result.previous_month_consumption.iloc[:2].isna().all())
        self.assertEqual(result.previous_month_consumption.iloc[2], 150)
        self.assertEqual(result.prior_consumption_mean.iloc[2], 125)

    def test_weather_can_only_see_prior_month_end(self):
        daily = pd.DataFrame({'location_id': 'L', 'date': pd.date_range('2024-01-01', '2024-03-31'), 't_mean_c': -5.})
        locations = pd.DataFrame({'location_id': ['L'], 'climate_profile': ['continental_cold']})
        key = pd.DataFrame({'location_id': ['L'], 'month': [pd.Timestamp('2024-02-01')]})
        expected = forecast_weather(key, daily, locations)
        daily.loc[daily.date.ge('2024-02-01'), 't_mean_c'] += 20
        pd.testing.assert_frame_equal(expected, forecast_weather(key, daily, locations))
        daily.loc[daily.date.eq('2024-01-31'), 't_mean_c'] += 5
        self.assertNotEqual(expected.hdd_18.iloc[0], forecast_weather(key, daily, locations).hdd_18.iloc[0])

    def test_ridge_prediction_precedes_target_update(self):
        months = pd.date_range('2024-01-01', periods=7, freq='MS')
        rows = pd.DataFrame({'branch_id': 'A', 'month': months, 'month_of_year': months.month, 'working_hours': 100,
                             'hdd_18': np.arange(7) * 90, 'heating_days': 20, 'target_consumption': np.arange(7) * 10.})
        before = history_features(rows, 'gas').local_ml
        rows.loc[4:, 'target_consumption'] = 100_000
        after = history_features(rows, 'gas').local_ml
        pd.testing.assert_series_equal(before.iloc[:5], after.iloc[:5])
        self.assertNotEqual(before.iloc[5], after.iloc[5])
