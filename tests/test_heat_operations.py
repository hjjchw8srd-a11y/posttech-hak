import unittest

import pandas as pd

from heat_peers import PeerRules, apply_rules, operating_months, route_reviews, score_month
from heat_quality import assess_quality


class HeatQualityTests(unittest.TestCase):
    def setUp(self):
        self.terms = dict(contract_id="C", branch_id="B", customer="ОПС", counterparty="Supplier",
            valid_from="2025-02-01T00:00Z", valid_to="2025-03-01T00:00Z", point="supply",
            parameter="temperature", unit="C", curve=[[-20, 80], [0, 60]],
            tolerance_c=2, minimum_hours=2, rate_rub_per_hour=300, episode_cap_rub=6000,
            accepted_source="logger", direct_claim_allowed=True, is_synthetic=True)
        self.a = self.measurement("a", 9, 12)
        self.b = self.measurement("b", 12, 15)
        self.complaint = dict(branch_id="B", contract_id="C", observed_at="2025-02-12T09:00Z")
        self.as_of = "2025-03-01T00:00Z"

    def measurement(self, key, start, end):
        return dict(observation_id=key, branch_id="B", contract_id="C", start=f"2025-02-12T{start:02}:00Z",
                    end=f"2025-02-12T{end:02}:00Z", point="supply", parameter="temperature",
                    unit="C", source="logger", measured_c=65, outdoor_c=-10, during_work=True)

    def test_contiguous_verified_intervals_and_payment_workflow(self):
        rows, drafts = assess_quality([self.terms], [self.b, self.a, self.a], [], self.as_of)
        row, = rows
        self.assertEqual((row["confirmed_hours"], row["claim_rub"], row["received_rub"]), (6, 1800, 0))
        self.assertEqual(drafts[0]["observation_ids"], ["a", "b"])
        key = row["episode_id"]
        for status, payment in (("counterparty_confirmed", 0), ("received", 1600)):
            workflow = [dict(episode_id=key, status=status, updated_at="2025-02-18T12:00Z",
                             received_rub=payment)]
            updated, _ = assess_quality([self.terms], [self.a, self.b], [], self.as_of, workflow)
            self.assertEqual((updated[0]["status"], updated[0]["claim_rub"], updated[0]["received_rub"]),
                             (status, 1800, payment))
            before, _ = assess_quality([self.terms], [self.a, self.b], [], "2025-02-16T00:00Z", workflow)
            self.assertEqual(before[0]["status"], "prepare_claim")

    def test_points_and_wrong_boundary_do_not_count(self):
        points = [self.measurement("a", 9, 9), self.measurement("b", 15, 15)]
        for observations in (points, [dict(self.a, point="inside"), dict(self.b, source="complaint")]):
            rows, drafts = assess_quality([self.terms], observations, [self.complaint], self.as_of)
            self.assertEqual(rows[0]["status"], "needs_measurements")
            self.assertIsNone(rows[0]["claim_rub"])
            self.assertFalse(drafts)
        rows, _ = assess_quality([self.terms], [dict(self.a, measured_c=70)], [self.complaint], self.as_of)
        self.assertEqual(rows[0]["status"], "inspect_building")

    def test_gap_breaks_episode_and_cap_applies_per_episode(self):
        a, b = self.measurement("a", 9, 10), self.measurement("b", 14, 15)
        rows, _ = assess_quality([self.terms], [a, b], [], self.as_of)
        self.assertEqual(rows[0]["status"], "below_minimum_duration")
        rows, _ = assess_quality([dict(self.terms, episode_cap_rub=900)], [self.a, self.b], [], self.as_of)
        self.assertEqual(rows[0]["claim_rub"], 900)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            assess_quality([self.terms], [self.a, self.measurement("c", 11, 15)], [], self.as_of)


class HeatPeerTests(unittest.TestCase):
    def test_same_month_peers_chronic_review_and_closed_branch(self):
        branches = pd.DataFrame(dict(branch_id=list("ABCDEFGHI"), location_id=["L1"] * 2 + ["L2"] * 7,
            heated_area_used=[100.] * 9, object_type="urban_standard", climate_profile="cold",
            heating_type="district", placement_type="standalone", weekly_schedule="mon_fri_9_18",
            accounting_boundary="branch_individual", meter_scope="heating_only", insulation_level="medium",
            window_type="double"))
        months = ["2025-01", "2025-02"]
        logs = pd.DataFrame([("I", "2025-02", 0)], columns=["branch_id", "month", "operating_hours"])
        operations = operating_months(branches, months, logs)
        actual = [3.5] + [1.] * 6 + [.7, 1.]
        frames = [pd.DataFrame(dict(branch_id=branches.branch_id, actual_gcal=actual, area_hdd=40000.,
                     hdd_per_day=15., cold_share=.8, start_date=start, end_date=end))
                  for start, end in [("2025-01-01", "2025-02-01"), ("2025-02-01", "2025-03-01")]]
        intervals = pd.concat(frames)
        raw = pd.concat([score_month(branches, intervals, operations, m) for m in months])
        routed, _ = route_reviews(apply_rules(raw, PeerRules()), pd.DataFrame())
        feb = routed[routed.month.eq("2025-02")].set_index("branch_id")
        self.assertEqual(feb.loc["A", "review_scope"], "inspect_building")
        self.assertEqual(feb.loc["A", "expected_gcal"], 1)
        self.assertNotIn("A", feb.loc["A", "peer_ids"].split("|"))
        self.assertNotIn("I", feb.loc["A", "peer_ids"].split("|"))
        self.assertEqual(feb.loc["I", "reason"], "modified_operations")
        self.assertTrue(pd.isna(feb.loc["H", "reason"]))
        case = pd.DataFrame([dict(branch_id="H", period_start="2025-02-12T09:00Z", status="prepare_claim")])
        reviewed, _ = route_reviews(apply_rules(raw, PeerRules()), case)
        h = reviewed[reviewed.month.eq("2025-02") & reviewed.branch_id.eq("H")].iloc[0]
        self.assertEqual(h.reason, "heat_quality_review")
        self.assertEqual(h.fact_gcal, .7)
        notices = pd.DataFrame([dict(location_id="L1", month="2025-02", notice="График подачи изменён")])
        _, cities = route_reviews(apply_rules(raw, PeerRules()), pd.DataFrame(), notices)
        self.assertEqual(cities.loc[cities.location_id.eq("L1"), "review_basis"].item(), "service_notice")
