from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ashare_analyzer.csv_loader import CsvFormatError, read_intraday_csv
from ashare_analyzer.models import Bar
from ashare_analyzer.timeframes import (
    SESSION_30M_TIMES,
    aggregate_30m_to_60m,
    aggregate_30m_to_90m,
    aggregate_30m_to_120m,
    validate_30m_session,
)


def make_day(day: date, start_price: float = 10.0) -> list[Bar]:
    bars: list[Bar] = []
    for index, clock in enumerate(SESSION_30M_TIMES):
        price = start_price + index * 0.01
        bars.append(
            Bar(
                date=datetime.combine(day, clock),
                open=price,
                high=price + 0.02,
                low=price - 0.02,
                close=price + 0.01,
                volume=100 + index,
            )
        )
    return bars


class IntradaySessionStageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.bars = make_day(date(2026, 1, 5)) + make_day(
            date(2026, 1, 6), start_price=10.2
        )

    def test_60m_uses_four_session_groups_per_day(self) -> None:
        result = aggregate_30m_to_60m(self.bars)
        self.assertEqual(len(result), 8)
        self.assertEqual(
            [bar.date.strftime("%H:%M") for bar in result[:4]],
            ["10:30", "11:30", "14:00", "15:00"],
        )
        self.assertEqual(result[0].volume, 100 + 101)
        self.assertEqual(result[0].open, self.bars[0].open)
        self.assertEqual(result[0].close, self.bars[1].close)
        self.assertEqual(result[0].high, max(self.bars[0].high, self.bars[1].high))
        self.assertEqual(result[0].low, min(self.bars[0].low, self.bars[1].low))

    def test_90m_uses_fixed_cut_points_and_two_bar_last_group(self) -> None:
        result = aggregate_30m_to_90m(self.bars)
        self.assertEqual(len(result), 6)
        self.assertEqual(
            [bar.date.strftime("%H:%M") for bar in result[:3]],
            ["11:00", "14:00", "15:00"],
        )
        self.assertEqual(result[0].volume, 100 + 101 + 102)
        self.assertEqual(result[1].volume, 103 + 104 + 105)
        self.assertEqual(result[2].volume, 106 + 107)
        self.assertEqual(result[1].open, self.bars[3].open)
        self.assertEqual(result[1].close, self.bars[5].close)

    def test_120m_fallback_uses_half_day_groups(self) -> None:
        result = aggregate_30m_to_120m(self.bars)
        self.assertEqual(len(result), 4)
        self.assertEqual(
            [bar.date.strftime("%H:%M") for bar in result[:2]],
            ["11:30", "15:00"],
        )
        self.assertEqual(result[0].volume, sum(bar.volume for bar in self.bars[:4]))
        self.assertEqual(result[1].volume, sum(bar.volume for bar in self.bars[4:8]))

    def test_incomplete_group_is_dropped_not_shifted(self) -> None:
        incomplete = [bar for bar in self.bars if bar.date.time() != time(15, 0)]
        self.assertEqual(len(aggregate_30m_to_60m(incomplete)), 6)
        self.assertEqual(len(aggregate_30m_to_90m(incomplete)), 4)
        self.assertEqual(len(aggregate_30m_to_120m(incomplete)), 2)
        warnings = validate_30m_session(incomplete)
        self.assertTrue(any("15:00" in warning for warning in warnings))

    def test_intraday_csv_preserves_datetime_and_rejects_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "30m.csv"
            lines = ["日期,开盘,最高,最低,收盘,成交量"]
            for bar in self.bars:
                lines.append(
                    f"{bar.date:%Y-%m-%d %H:%M},{bar.open},{bar.high},"
                    f"{bar.low},{bar.close},{bar.volume}"
                )
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            bars, quality = read_intraday_csv(path, volume_unit="hand", adjust="qfq")
            self.assertTrue(quality.is_usable)
            self.assertEqual(len(bars), 16)
            self.assertIsInstance(bars[0].date, datetime)
            self.assertEqual(bars[0].date.strftime("%H:%M"), "10:00")
            self.assertEqual(len(aggregate_30m_to_60m(bars)), 8)

            duplicate = Path(tmp) / "duplicate.csv"
            duplicate.write_text(
                "\n".join(lines + [lines[-1]]) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(CsvFormatError):
                read_intraday_csv(duplicate)


if __name__ == "__main__":
    unittest.main()
