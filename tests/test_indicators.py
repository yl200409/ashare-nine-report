from __future__ import annotations

import unittest
from datetime import date, timedelta

from ashare_analyzer.indicators import (
    calculate_indicators,
    ema,
    nine_turn,
    slope_pct,
    sma,
)
from ashare_analyzer.models import Bar
from ashare_analyzer.timeframes import aggregate_weekly, complete_weeks


def make_bars(closes: list[float]) -> list[Bar]:
    start = date(2026, 1, 5)
    return [
        Bar(
            date=start + timedelta(days=index),
            open=close,
            high=close + 0.5,
            low=close - 0.5,
            close=close,
            volume=1000 + index,
        )
        for index, close in enumerate(closes)
    ]


class IndicatorTests(unittest.TestCase):
    def test_ema_seed_and_formula(self) -> None:
        result = ema([10.0, 11.0, 12.0], 3)
        self.assertEqual(result[0], 10.0)
        self.assertAlmostEqual(result[1], 10.5)
        self.assertAlmostEqual(result[2], 11.25)

    def test_sma_waits_for_full_window(self) -> None:
        result = sma([1.0, 2.0, 3.0, 4.0], 3)
        self.assertEqual(result[:2], [None, None])
        self.assertEqual(result[2], 2.0)
        self.assertEqual(result[3], 3.0)

    def test_nine_turn_requires_nine_consecutive_four_bar_comparisons(self) -> None:
        closes = [float(value) for value in range(1, 14)]
        up, down = nine_turn(closes)
        self.assertEqual(up[4], 1)
        self.assertEqual(up[9], 6)
        self.assertEqual(up[11], 8)
        self.assertEqual(up[12], 9)
        self.assertEqual(down[-1], 0)

    def test_nine_turn_resets_after_failed_comparison(self) -> None:
        closes = [1, 2, 3, 4, 5, 6, 7, 8, 4, 9]
        up, _ = nine_turn([float(value) for value in closes])
        self.assertEqual(up[8], 0)
        self.assertEqual(up[9], 1)

    def test_nine_turn_restarts_at_one_after_nine(self) -> None:
        closes = [float(value) for value in range(1, 18)]
        up, down = nine_turn(closes)
        self.assertEqual(up[12], 9)
        self.assertEqual(up[13], 1)
        self.assertEqual(up[14], 2)
        self.assertEqual(down[16], 0)

    def test_calculates_channels_and_no_future_data(self) -> None:
        bars = make_bars([float(10 + index * 0.1) for index in range(120)])
        rows = calculate_indicators(bars)
        self.assertEqual(len(rows), 120)
        self.assertAlmostEqual(
            rows[-1].short_high,
            ema([bar.high for bar in bars], 25)[-1],
        )
        self.assertAlmostEqual(
            rows[-1].long_low,
            ema([bar.low for bar in bars], 90)[-1],
        )
        self.assertIsNotNone(rows[-1].dif)
        self.assertIsNotNone(rows[-1].atr14)

    def test_ema_uses_all_history_and_slope_lookback(self) -> None:
        bars = make_bars([10.0] * 150 + [20.0] * 20)
        rows = calculate_indicators(bars)
        values = [row.short_high for row in rows]
        self.assertIsNotNone(values[-1])
        self.assertGreater(values[-1], values[-6])
        self.assertAlmostEqual(
            slope_pct(values, 5),
            values[-1] / values[-6] - 1.0,
        )

    def test_weekly_aggregation(self) -> None:
        bars = [
            Bar(date(2026, 1, 5), 10, 12, 9, 11, 100),
            Bar(date(2026, 1, 6), 11, 13, 10, 12, 120),
            Bar(date(2026, 1, 12), 12, 14, 11, 13, 140),
        ]
        weekly = aggregate_weekly(bars)
        self.assertEqual(len(weekly), 2)
        self.assertEqual(weekly[0].open, 10)
        self.assertEqual(weekly[0].high, 13)
        self.assertEqual(weekly[0].low, 9)
        self.assertEqual(weekly[0].close, 12)
        self.assertEqual(weekly[0].volume, 220)
        self.assertEqual(len(complete_weeks(weekly, date(2026, 1, 13))), 1)

if __name__ == "__main__":
    unittest.main()
