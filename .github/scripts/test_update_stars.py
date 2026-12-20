import json
from datetime import date, timedelta
from unittest import TestCase
from xml.etree import ElementTree

from update_stars import DOCS, record, render


class StarChartTests(TestCase):
    day = date(2026, 1, 1)

    def test_first_zero_is_a_single_sample(self):
        svg = render(record([], self.day, 0))
        ElementTree.fromstring(svg)
        self.assertIn("首次采样", svg)
        self.assertEqual(svg.count("<circle"), 1)

    def test_daily_replacement_and_decrease(self):
        history = record(record([], self.day, 2), self.day, 3)
        self.assertEqual(len(history), 1)
        svg = render(record(history, self.day + timedelta(days=1), 1))
        self.assertIn("净变化 -2", svg)
        self.assertIn("L756.00", svg)

    def test_gaps_and_rolling_window(self):
        history = record([], self.day, 9)
        history = record(history, self.day + timedelta(days=20), 2)
        history = record(history, self.day + timedelta(days=365), 4)
        svg = render(history)
        self.assertEqual(len(history), 3)
        self.assertIn("净变化 +2", svg)
        self.assertNotIn("L756.00", svg)

    def test_bad_counts_do_not_replace_history(self):
        for invalid in (-1, None, True, "0"):
            with self.assertRaises(ValueError):
                record([], self.day, invalid)

    def test_checked_in_chart_matches_history(self):
        history = json.loads((DOCS / "stars.json").read_text(encoding="utf-8"))
        latest = history[-1]
        self.assertEqual(history, record(history, date.fromisoformat(latest["date"]), latest["stars"]))
        self.assertEqual((DOCS / "stars.svg").read_text(encoding="utf-8"), render(history))
