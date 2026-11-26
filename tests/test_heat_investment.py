import unittest

import pandas as pd

from heat_investment import add_local_context, compare_measures, investment_screen


class HeatInvestmentTests(unittest.TestCase):
    def setUp(self):
        self.registry = pd.DataFrame({"branch_id": ["B"], "location_id": ["L"], "weather_automation": ["no"]})
        self.cards = pd.DataFrame(dict(branch_id=["B"] * 12,
            report_month=[f"2025-{i:02d}" for i in range(1, 13)], assessment=["check_heating"] * 12,
            excess_price_status=["single_variable_rate"] * 12, variable_rate_rub_per_gcal=[100.] * 12,
            actual_gcal=[3.] * 12, alert_threshold_gcal=[2.] * 12, review_scope=["branch"] * 12))

    def test_local_alert_excludes_self_and_open_periods(self):
        cards = self.cards.iloc[:7].copy()
        cards["branch_id"] = list("ABCDEFG")
        cards["location_id"] = "L"
        cards["report_month"] = ["2025-01"] * 6 + [None]
        cards["assessment"] = ["check_heating"] * 3 + ["within_threshold"] * 3 + ["verify_readings"]
        self.assertEqual(add_local_context(cards).review_scope.iloc[0], "branch")
        cards.loc[3, "assessment"] = "check_heating"
        checked = add_local_context(cards)
        self.assertEqual(checked.review_scope.iloc[0], "location_and_branch")
        self.assertEqual(checked.other_branches_flagged.iloc[0], 3)
        self.assertTrue(pd.isna(checked.other_branches_scored.iloc[-1]))

    def test_threshold_amount_and_net_simple_payback(self):
        row = investment_screen(self.cards, self.registry, 2025, installation=1000,
                                annual_service=100, recoverable_share=.5).iloc[0]
        self.assertEqual((row.observed_above_bound_rub, row.annual_net_scenario_rub,
                          row.simple_payback_years), (1200, 500, 2))
        self.assertFalse(row.pays_back_in_one_year)
        costly = investment_screen(self.cards, self.registry, 2025, annual_service=2000).iloc[0]
        self.assertTrue(pd.isna(costly.simple_payback_years))

    def test_incomplete_or_unconfirmed_cases_do_not_produce_payback(self):
        self.cards.loc[0, "report_month"] = None
        row = investment_screen(self.cards, self.registry, 2025).iloc[0]
        self.assertEqual(row.status, "incomplete_year")
        self.assertTrue(pd.isna(row.pays_back_in_one_year))
        self.cards.loc[0, "report_month"] = "2025-01"
        self.cards.loc[1:, "assessment"] = "within_threshold"
        self.cards.loc[1:, "review_scope"] = "none"
        self.assertEqual(investment_screen(self.cards, self.registry, 2025).iloc[0].status, "inspect_one_event")
        self.cards["excess_price_status"] = "fixed_rent"
        row = investment_screen(self.cards, self.registry, 2025).iloc[0]
        self.assertEqual(row.status, "fixed_rent")
        self.assertTrue(pd.isna(row.simple_payback_years))

    def test_compare_measures_uses_one_screened_annual_basis(self):
        row = investment_screen(self.cards, self.registry, 2025).iloc[0]
        result = compare_measures(row, 5, regulation=(100, 20, .25), automation=(1000, 100, .5))
        self.assertEqual(result["heat_bill_reduction_basis_rub"], 1200)
        current, manual, automation = result["scenarios"]
        self.assertEqual(current["net_over_horizon_rub"], 0)
        self.assertEqual(manual["annual_net_scenario_rub"], 280)
        self.assertEqual(manual["net_over_horizon_rub"], 1300)
        self.assertEqual(automation["simple_payback_years"], 2)
        self.assertEqual(automation["net_over_horizon_rub"], 1500)

    def test_compare_distinguishes_fixed_rent_from_missing_data(self):
        for status, gross, balance in (("fixed_rent", 0, -200), ("check_tariff", None, None),
                                       ("incomplete_year", None, None), ("inspect_one_event", None, None)):
            with self.subTest(status=status):
                row = investment_screen(self.cards, self.registry, 2025).iloc[0].copy()
                row["status"] = status
                result = compare_measures(row, 5, regulation=(100, 20, .25), automation=(1000, 100, .5))
                manual = result["scenarios"][1]
                self.assertEqual(manual["annual_gross_scenario_rub"], gross)
                self.assertEqual(manual["net_over_horizon_rub"], balance)
                self.assertIsNone(manual["simple_payback_years"])

    def test_compare_rejects_invalid_scenario(self):
        row = investment_screen(self.cards, self.registry, 2025).iloc[0]
        for horizon, measure in ((0, (100, 20, .25)), (5, (-100, 20, .25)),
                                 (5, (100, float("inf"), .25)), (5, (100, 20, 1.1))):
            with self.subTest(horizon=horizon, measure=measure):
                with self.assertRaises(ValueError):
                    compare_measures(row, horizon, regulation=measure, automation=(1000, 100, .5))
