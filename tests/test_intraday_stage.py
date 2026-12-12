from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from ashare_analyzer.models import Bar
from ashare_analyzer.structure import StructureState, classify_structure
from ashare_analyzer.timeframes import aggregate_bars


def make_intraday(count: int, minutes: int = 30) -> list[Bar]:
    start = datetime(2026, 1, 5, 13, 0)
    return [
        Bar(
            date=start + timedelta(minutes=minutes * index),
            open=10.0 + index * 0.01,
            high=10.1 + index * 0.01,
            low=9.9 + index * 0.01,
            close=10.0 + index * 0.01,
            volume=1000,
        )
        for index in range(count)
    ]


class IntradayStageTests(unittest.TestCase):
    def test_30m_bars_aggregate_to_60_90_120_minutes(self) -> None:
        bars = make_intraday(12)
        bars_60 = aggregate_bars(bars, 2, "60m")
        bars_90 = aggregate_bars(bars, 3, "90m")
        bars_120 = aggregate_bars(bars, 4, "120m")
        self.assertEqual(len(bars_60), 6)
        self.assertEqual(len(bars_90), 4)
        self.assertEqual(len(bars_120), 3)
        self.assertEqual(bars_60[0].open, bars[0].open)
        self.assertEqual(bars_60[0].close, bars[1].close)
        self.assertEqual(bars_60[0].high, max(bars[0].high, bars[1].high))
        self.assertEqual(bars_60[0].low, min(bars[0].low, bars[1].low))
        self.assertEqual(bars_60[0].volume, bars[0].volume + bars[1].volume)

    def test_incomplete_final_group_is_not_promoted(self) -> None:
        bars = make_intraday(5)
        result = aggregate_bars(bars, 4, "120m")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].date, bars[3].date)

    def test_each_period_has_an_independent_structure_state(self) -> None:
        closes = [10.0, 9.8, 9.6, 9.4, 9.2, 9.0, 8.8, 8.6]
        daily_difs = [-0.1, -0.2, -0.3, -0.4, -0.5, -0.4, -0.3, -0.2]
        minute_difs = [-1.0, -2.0, -3.0, -4.0, -5.0, -4.0, -3.0, -2.0]
        daily = classify_structure(closes, daily_difs, lookback=5)
        minute = classify_structure(closes, minute_difs, lookback=5)
        self.assertNotEqual(daily.dif_anchor, minute.dif_anchor)
        self.assertEqual(daily.state, minute.state)
