from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from ashare_analyzer.models import Bar
from ashare_analyzer.timeframes import aggregate_bars


def make_30m(count: int) -> list[Bar]:
    start = datetime(2026, 1, 5, 9, 30)
    return [
        Bar(
            date=start + timedelta(minutes=30 * index),
            open=10 + index * 0.01,
            high=10.1 + index * 0.01,
            low=9.9 + index * 0.01,
            close=10 + index * 0.01,
            volume=100,
        )
        for index in range(count)
    ]


class TimeframeStructureTests(unittest.TestCase):
    def test_90_minute_groups_do_not_cross_lunch_break(self) -> None:
        bars = [
            Bar(datetime(2026, 1, 5, 11, 0), 10, 10.1, 9.9, 10, 100),
            Bar(datetime(2026, 1, 5, 11, 30), 10, 10.1, 9.9, 10, 100),
            Bar(datetime(2026, 1, 5, 13, 30), 10, 10.1, 9.9, 10, 100),
        ]
        with self.assertRaises(ValueError):
            aggregate_bars(bars, 3, "90m")

    def test_120_minute_groups_do_not_cross_lunch_break(self) -> None:
        bars = [
            Bar(datetime(2026, 1, 5, 10, 30), 10, 10.1, 9.9, 10, 100),
            Bar(datetime(2026, 1, 5, 11, 0), 10, 10.1, 9.9, 10, 100),
            Bar(datetime(2026, 1, 5, 13, 30), 10, 10.1, 9.9, 10, 100),
            Bar(datetime(2026, 1, 5, 14, 0), 10, 10.1, 9.9, 10, 100),
        ]
        with self.assertRaises(ValueError):
            aggregate_bars(bars, 4, "120m")
