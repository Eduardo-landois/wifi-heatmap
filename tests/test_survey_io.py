"""Unit tests for survey_io.py. Run with: python -m unittest"""

import json
import os
import tempfile
import unittest

from PIL import Image

from survey_io import FOOTER_HEIGHT, export_png, load_survey, save_survey
from wifi_scanner import APReading, Sample


def ap(ssid, bssid, dbm, connected=False):
    """Small helper to build an APReading without typing every field."""
    return APReading(ssid=ssid, bssid=bssid, signal_percent=0, dbm=dbm,
                     channel=6, band="2.4 GHz", connected=connected)


SAMPLES = [
    Sample(x=10, y=20, timestamp=1000.0, readings=[
        ap("HomeNet", "aa:aa:aa:aa:aa:01", -55, connected=True),
        ap("Neighbor", "bb:bb:bb:bb:bb:01", -80),
    ]),
    Sample(x=90, y=60, timestamp=1001.0, readings=[
        ap("HomeNet", "aa:aa:aa:aa:aa:01", -85, connected=True),
    ]),
]


class TestSurveyFiles(unittest.TestCase):
    def setUp(self):
        # A fresh temp folder for every test; deleted automatically afterwards.
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = Image.new("RGB", (100, 80), "white")
        self.plan.putpixel((5, 5), (255, 0, 0))    # one red pixel, to prove the picture survives

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_save_then_load_gives_same_survey(self):
        save_survey(self.path("s.json"), SAMPLES, self.plan)
        samples, plan = load_survey(self.path("s.json"))
        self.assertEqual(samples, SAMPLES)          # dataclasses compare field by field
        self.assertEqual(plan.size, (100, 80))
        self.assertEqual(plan.getpixel((5, 5)), (255, 0, 0))

    def test_empty_survey_round_trip(self):
        save_survey(self.path("e.json"), [], self.plan)
        samples, _ = load_survey(self.path("e.json"))
        self.assertEqual(samples, [])

    def test_not_json_is_rejected(self):
        with open(self.path("bad.json"), "w") as f:
            f.write("this is not json")
        with self.assertRaises(ValueError):
            load_survey(self.path("bad.json"))

    def test_wrong_version_is_rejected(self):
        with open(self.path("old.json"), "w") as f:
            json.dump({"version": 99, "floor_plan": "", "samples": []}, f)
        with self.assertRaises(ValueError):
            load_survey(self.path("old.json"))

    def test_missing_field_is_rejected(self):
        with open(self.path("broken.json"), "w") as f:
            json.dump({"version": 1, "samples": []}, f)    # no floor_plan
        with self.assertRaises(ValueError):
            load_survey(self.path("broken.json"))


class TestExportPng(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = Image.new("RGB", (100, 80), "white")

    def test_png_has_map_plus_footer(self):
        out = os.path.join(self.tmp.name, "map.png")
        export_png(out, self.plan, SAMPLES, "connected", "", "Connected network")
        with Image.open(out) as img:
            self.assertEqual(img.format, "PNG")
            self.assertEqual(img.size, (100, 80 + FOOTER_HEIGHT))

    def test_no_points_is_an_error(self):
        out = os.path.join(self.tmp.name, "map.png")
        with self.assertRaises(ValueError):
            export_png(out, self.plan, [], "connected", "", "Connected network")
        self.assertFalse(os.path.exists(out))       # nothing half-written


if __name__ == "__main__":
    unittest.main()
