from types import SimpleNamespace
import unittest

from export_heat_cards import estimate_cost


class EstimateCostTests(unittest.TestCase):
    def test_uses_variable_rate_for_two_part_bill(self):
        row = SimpleNamespace(
            payment_scheme="two_part_gcal", cost_status="exact", contract_id="contract",
            start_date="2025-03-01", end_date="2025-04-01", excess_gcal=2.5,
        )
        tariffs = {"contract": [{
            "valid_from": "2025-01-01", "valid_to": "2025-04-01",
            "variable_tariff_rub_per_gcal": 2435.95,
        }]}
        self.assertEqual(estimate_cost(row, tariffs), (2435.95, 6089.88, "single_variable_rate"))
        row.end_date = "2025-05-01"
        self.assertEqual(estimate_cost(row, tariffs), (None, None, "rate_unavailable"))
        self.assertEqual(estimate_cost(row, {}), (None, None, "rate_unavailable"))

    def test_fixed_rent_has_zero_marginal_cost(self):
        row = SimpleNamespace(payment_scheme="fixed_rent_all_inclusive", excess_gcal=10)
        self.assertEqual(estimate_cost(row, {}), (0.0, 0.0, "fixed_rent"))
