from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd

from export_heat_cards import BILL_EFFECTS, bill_terms, estimate_cost, explain_bill, export
from heat_investment import main as investment_main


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
        row.end_date = "2025-04-01"
        tariffs["contract"][0]["variable_tariff_rub_per_gcal"] = None
        self.assertEqual(estimate_cost(row, tariffs), (None, None, "rate_unavailable"))

    def test_fixed_rent_has_zero_marginal_cost(self):
        row = SimpleNamespace(payment_scheme="fixed_rent_all_inclusive", excess_gcal=10)
        self.assertEqual(estimate_cost(row, {}), (0.0, 0.0, "fixed_rent"))

    def test_bill_comparison_rejects_midmonth_rate_change(self):
        row = SimpleNamespace(
            payment_scheme="two_part_gcal", cost_status="exact", contract_id="contract",
            start_date="2025-03-01", end_date="2025-04-01", months_spanned=1,
            cost_rub=267.90, branch_attributed_gcal=2,
        )
        first = dict(valid_from="2025-03-01", valid_to="2025-03-16",
                     fixed_part_rub_per_month="21.00", variable_tariff_rub_per_gcal="123.45")
        second = dict(first, valid_from="2025-03-16", valid_to="2025-04-01",
                      variable_tariff_rub_per_gcal="140.80")
        full = dict(first, valid_to="2025-04-01")
        previous = bill_terms(row, {"contract": [full]})
        self.assertIsNotNone(previous)
        self.assertEqual(explain_bill(bill_terms(row, {"contract": [first, second]}), previous,
                         has_prior=True, has_month=True), ("insufficient_bill_data", None, None, None, None, None))
        self.assertIsNone(bill_terms(row, {"contract": [full, second]}))
        row.cost_rub = 268.90
        self.assertIsNone(bill_terms(row, {"contract": [full]}))


class ExportHeatFinanceTests(unittest.TestCase):
    def test_demo_cards_annual_screen_and_calculator(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as tmp:
            output = Path(tmp)
            archive = root / "data" / "synthetic" / "leaderboard-demo.zip"
            with redirect_stdout(io.StringIO()):
                export(archive, output)
            cards = pd.read_csv(output / "cards.csv")
            monthly = cards.dropna(subset=["report_month"]).set_index(["branch_id", "report_month"])
            self.assertTrue(monthly.index.is_unique)
            charge = monthly.loc[("OPS-0389", "2025-07"), :]
            self.assertEqual(charge.heat_assessment, "within_threshold")
            self.assertEqual(charge.bill_change_status, "fixed_charge_increase")
            self.assertEqual(charge[list(BILL_EFFECTS)].tolist(), [0., 0., 515.21])
            self.assertEqual(charge.bill_change_rub, 515.21)
            fixed = monthly.loc[("OPS-1499", "2025-09"), :]
            self.assertEqual(fixed.heat_assessment, "check_heating")
            self.assertEqual((fixed.cost_rub, fixed.excess_rub), (32605.21, 0.))
            matched = cards[cards.bill_change_rub.notna()]
            summed = matched[[*BILL_EFFECTS, "bill_rounding_rub"]].sum(axis=1).round(2)
            pd.testing.assert_series_equal(summed, matched.bill_change_rub, check_names=False)
            pd.testing.assert_series_equal((matched.cost_rub - matched.prior_bill_rub).round(2),
                                           matched.bill_change_rub, check_names=False)

            def compare(branch):
                result = io.StringIO()
                with patch("sys.argv", ["heat_investment.py", branch, "--investment-csv",
                                       str(output / "investment.csv")]), redirect_stdout(result):
                    investment_main()
                return json.loads(result.getvalue())

            fixed_year = compare("OPS-0228")
            self.assertEqual(fixed_year["heat_bill_reduction_basis_rub"], 0.)
            self.assertEqual(fixed_year["scenarios"][1]["annual_gross_scenario_rub"], 0.)
            self.assertEqual(fixed_year["scenarios"][2]["status"], "already_installed")
            manual = compare("OPS-1673")["scenarios"][1]
            self.assertEqual((manual["annual_gross_scenario_rub"], manual["annual_net_scenario_rub"]),
                             (6.93, -1493.07))
            self.assertIsNone(manual["simple_payback_years"])
            showcase = compare("OPS-1086")
            self.assertEqual([m["simple_payback_years"] for m in showcase["scenarios"]], [None, 1.32, 3.87])
