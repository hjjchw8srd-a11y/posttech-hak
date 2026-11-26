from decimal import Decimal
import unittest

from export_resource_usage import consumption, heat_meter, rates, synthetic_meters, work_time


class ResourceUsageTests(unittest.TestCase):
    def setUp(self):
        self.branch = {
            "branch_id": "OPS-1", "location_id": "L1", "object_type": "urban_standard",
            "weekly_schedule": "mon_fri_9_18", "heating_type": "central_water",
            "total_area_m2": "100", "heated_area_m2": "80",
        }
        self.weather = {("L1", month): 500 for month in range(1, 13)}
        self.tariffs = rates("77")
        self.meter = {"meter_id": "M1", "accounting_boundary": "branch_individual", "meter_scope": "heating_only"}

    def test_counters_line_up_across_independent_monthly_exports(self):
        _, nov = synthetic_meters(self.branch, 11, self.weather, self.tariffs)
        visitors, dec = synthetic_meters(self.branch, 12, self.weather, self.tariffs)
        self.assertGreater(visitors, 0)
        for resource, reading in dec.items():
            self.assertEqual(nov[resource]["closing"], reading["opening"])
            self.assertEqual(reading["usage"], reading["closing"] - reading["opening"])
            self.assertEqual(reading["rate_rub"], self.tariffs[resource])

    def test_electric_heat_uses_weather_without_a_second_heat_charge(self):
        _, ordinary = synthetic_meters(self.branch, 1, self.weather, self.tariffs)
        electric = dict(self.branch, heating_type="electric_only")
        _, heated = synthetic_meters(electric, 1, self.weather, self.tariffs)
        self.assertGreater(heated["electricity"]["usage"], ordinary["electricity"]["usage"])
        self.assertEqual(heated["water"], ordinary["water"])
        self.assertEqual(heat_meter(electric, None, None)["status"], "heating_in_electricity")
        self.assertIsNone(heat_meter(electric, None, None)["cost_rub"])

    def test_zero_heat_and_fixed_payment_preserved(self):
        interval = {
            "start_reading_gcal": "5.000", "end_reading_gcal": "5.000",
            "branch_attributed_gcal": "0.000", "meter_id": "M1",
            "payment_scheme": "fixed_rent_all_inclusive", "cost_status": "exact", "cost_rub": "500.00",
        }
        row = heat_meter(self.branch, self.meter, interval)
        self.assertEqual(row["usage"], Decimal(0))
        self.assertEqual(row["status"], "measured")
        self.assertEqual(row["cost_rub"], "500.00")

    def test_shared_mixed_and_incomplete_heat_do_not_count_as_zero(self):
        for meter, status in [
            (None, "no_heat_meter"),
            (dict(self.meter, accounting_boundary="whole_building_shared"), "shared_meter"),
            (dict(self.meter, meter_scope="heating_and_dhw"), "heat_and_hot_water"),
            (self.meter, "missing_month_boundary"),
        ]:
            row = heat_meter(self.branch, meter, None)
            self.assertEqual(row["status"], status)
            self.assertIsNone(row["usage"])

    def test_calendar_and_meter_invariants(self):
        self.assertEqual(work_time(2025, 2, "mon_fri_9_18"), (20, 180))
        self.assertEqual(work_time(2025, 2, "rural_3d_week"), (12, 60))
        with self.assertRaises(ValueError):
            consumption(Decimal("101.005"), Decimal("101.004"))
