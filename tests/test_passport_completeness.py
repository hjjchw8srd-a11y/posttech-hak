import csv
from io import BytesIO, StringIO
import unittest
from zipfile import ZipFile

from export_passport_completeness import BRANCH_COLUMNS, LOCATION_COLUMNS, PUBLIC_ROOT, build_report
from tools.energy_dataset.config import DESCRIPTIVE_PASSPORT_FIELDS, NOT_APPLICABLE_TOKEN


def write_table(archive, name, columns, rows):
    with StringIO(newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
        archive.writestr(f"{PUBLIC_ROOT}/{name}.csv", stream.getvalue())


class PassportCompletenessTests(unittest.TestCase):
    def test_counts_applicable_cells_and_flags_missing_required_data(self):
        passport = dict.fromkeys(DESCRIPTIVE_PASSPORT_FIELDS, "known")
        passport.update(filial_id="F1", filial_name="Branch office", location_id="L1", synthetic_address="Demo")
        with ZipFile(BytesIO(), "w") as archive:
            write_table(archive, "branches", BRANCH_COLUMNS + DESCRIPTIVE_PASSPORT_FIELDS, [
                dict(passport, branch_id="A", insulation_level="", adjacent_heated_spaces=NOT_APPLICABLE_TOKEN),
                dict(passport, branch_id="B", heated_area_m2=" ", weather_automation="no", insulation_level="none"),
            ])
            write_table(archive, "locations", LOCATION_COLUMNS, [
                dict(location_id="L1", settlement_name="City", region_code="01", region_name="Region"),
            ])
            reports, network = build_report(archive)

        first, second = reports["branches"]
        self.assertEqual(first["missing_fields"], "insulation_level")
        self.assertEqual(first["applicable_fields"], 13)
        self.assertEqual(second["missing_required_fields"], "heated_area_m2")
        self.assertEqual(network["applicable_fields"], 27)
        self.assertEqual(network["filled_fields"], 25)
        self.assertEqual(network["completion_pct"], 92.5926)
        self.assertEqual(network["branches_missing_required"], 1)
        self.assertEqual(reports["filials"][0]["completion_pct"], network["completion_pct"])
        self.assertEqual(reports["regions"][0]["region_code"], "01")
