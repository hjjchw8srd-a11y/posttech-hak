from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd

from heat_leaderboard import month_bounds, peer_candidates, score_branches, score_territories, validate_intervals


def interval(i, branch_id, start, end, fact, area=100, source="observed"):
    days = (pd.Timestamp(end) - pd.Timestamp(start)).days
    return {
        "interval_id": i, "branch_id": branch_id, "start_date": start, "end_date": end,
        "duration_days": days, "branch_attributed_gcal": fact, "heated_area_used": area,
        "area_hdd": area * 15 * days, "hdd_per_day": 15, "area_source": source,
        "placement_type": "detached", "climate_profile": "cold",
    }


class LeaderboardTests(unittest.TestCase):
    def setUp(self):
        self.registry = pd.DataFrame({
            "branch_id": ["A", "B"], "climate_profile": ["cold", "cold"],
        })
        history = [
            interval(i, bid, "2024-01-01", "2024-04-01", 13.65)
            for i, bid in enumerate(["A", "P1", "P2", "P3", "P4", "P5"])
        ]
        history[0]["branch_attributed_gcal"] = 50
        self.frame = pd.DataFrame(history + [
            interval(6, "A", "2025-03-01", "2025-04-01", 0),
            interval(7, "B", "2025-02-01", "2025-04-01", 9),
        ])

    def test_exact_month_and_unchanged_expectation_after_fact_change(self):
        result = score_branches(self.registry, self.frame, "2025-03").set_index("branch_id")
        self.assertEqual(result.loc["A", "peer_ids"], "P1|P2|P3|P4|P5")
        self.assertEqual(result.loc["A", "index"], 0)
        self.assertAlmostEqual(result.loc["A", "expected_gcal"], 4.65)
        self.assertEqual(result.loc["B", "reason"], "missing_comparable_month")
        self.assertTrue(pd.isna(result.loc["B", "fact_gcal"]))
        self.frame.loc[6, "branch_attributed_gcal"] = 9.30
        self.frame.loc[7, "branch_attributed_gcal"] = 100
        changed = score_branches(self.registry, self.frame, "2025-03").set_index("branch_id")
        self.assertAlmostEqual(changed.loc["A", "index"], 200)
        self.assertEqual(result.loc["A", "expected_gcal"], changed.loc["A", "expected_gcal"])
        self.assertEqual(month_bounds("2025-12"), ("2025-12-01", "2026-01-01"))

    def test_too_few_peers_after_restricting_to_passport_areas(self):
        self.frame.loc[5, "area_source"] = "knn"
        result = score_branches(self.registry, self.frame, "2025-03", observed_only=True)
        self.assertEqual(result.loc[0, "peer_count"], 4)
        self.assertEqual(result.loc[0, "reason"], "insufficient_peers")

    def test_missing_area_and_zero_expectation_are_unranked(self):
        self.frame.loc[1:5, "branch_attributed_gcal"] = 0
        result = score_branches(self.registry, self.frame, "2025-03")
        self.assertEqual(result.loc[0, "reason"], "invalid_expectation")
        self.frame.loc[6, "heated_area_used"] = np.nan
        result = score_branches(self.registry, self.frame, "2025-03")
        self.assertEqual(result.loc[0, "reason"], "missing_area")

    def test_peer_area_boundaries_and_cap(self):
        branch = SimpleNamespace(
            branch_id="A", heated_area_used=100, placement_type="detached", climate_profile="cold"
        )
        pool = pd.DataFrame({
            "branch_id": [f"P{i:02}" for i in range(18)],
            "heated_area_used": [49, 50, 200, 201] + [101] * 14,
            "placement_type": "detached", "climate_profile": "cold",
        })
        candidates = peer_candidates(pool.iloc[:4], branch)
        self.assertEqual(set(candidates.branch_id), {"P01", "P02"})
        self.assertEqual(peer_candidates(pool, branch).branch_id.tolist()[:2], ["P04", "P05"])
        self.assertEqual(len(peer_candidates(pool, branch)), 15)

    def test_weighted_aggregation_and_publication_threshold(self):
        branches = pd.DataFrame({
            "branch_id": list("ABCDEFGH"),
            "location_id": ["L1", "L1", "L2", "L2", "L2", "L2", "L2", "L2"],
            "region_code": "R1",
            "rank": [1, 2, 3, 3, 3, 3, 3, pd.NA],
            "fact_gcal": [9, 110, 1, 1, 1, 1, 1, 77],
            "expected_gcal": [10, 100, 1, 1, 1, 1, 1, np.nan],
        })
        locations = score_territories(
            branches, pd.DataFrame({"location_id": ["L1", "L2"]}), "location_id", "2025-03",
        ).set_index("location_id")
        self.assertAlmostEqual(locations.loc["L1", "index"], 100 * 119 / 110)
        self.assertEqual(locations.loc["L1", "excess_heat_gcal"], 10)
        self.assertAlmostEqual(locations.loc["L1", "excess_heat_pct"], 100 * 10 / 110)
        self.assertTrue(pd.isna(locations.loc["L1", "excess_heat_rank"]))
        self.assertTrue(pd.isna(locations.loc["L1", "rank"]))
        self.assertEqual(locations.loc["L2", "rank"], 1)
        self.assertEqual(locations.loc["L2", "coverage"], 5 / 6)
        regions = score_territories(
            branches, pd.DataFrame({"region_code": ["R1"]}), "region_code", "2025-03",
        )
        self.assertAlmostEqual(regions.loc[0, "index"], 100 * 124 / 115)
        self.assertEqual(regions.loc[0, "scored_branches"], 7)

    def test_city_excess_rank_ignores_cancellation_and_normalizes_by_expected_heat(self):
        branches = pd.DataFrame({
            "branch_id": list("ABCDEFGHIJ"),
            "location_id": ["big"] * 5 + ["small"] * 5,
            "rank": 1,
            "fact_gcal": [120, 40, 80, 80, 80, 35, 15, 25, 25, 25],
            "expected_gcal": [80] * 5 + [25] * 5,
        })
        result = score_territories(
            branches, pd.DataFrame({"location_id": ["big", "small"]}), "location_id", "2025-12",
        ).set_index("location_id")
        self.assertEqual(result.loc["big", "excess_heat_gcal"], 40)
        self.assertEqual(result.loc["small", "excess_heat_gcal"], 10)
        self.assertEqual(result.loc["big", "excess_heat_pct"], 10)
        self.assertEqual(result.loc["small", "excess_heat_pct"], 8)
        self.assertEqual(result.loc["small", "excess_heat_rank"], 1)
        self.assertEqual(result.loc["big", "excess_heat_rank"], 2)

    def test_equal_indices_get_equal_rank(self):
        self.frame.loc[7] = interval(7, "B", "2025-03-01", "2025-04-01", 0)
        result = score_branches(self.registry, self.frame, "2025-03")
        self.assertEqual(result["rank"].tolist(), [1, 1])

    def test_intervals_must_not_overlap(self):
        self.frame.loc[7, "branch_id"] = "A"
        with self.assertRaisesRegex(ValueError, "overlapping"):
            validate_intervals(self.frame)
