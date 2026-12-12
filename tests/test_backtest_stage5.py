from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from ashare_analyzer.backtest import (
    BacktestConfig,
    PointInTimeUniverse,
    load_point_in_time_universe,
    render_backtest,
    run_backtest,
    signal_trace,
)
from ashare_analyzer.models import Bar


def make_bars(closes: list[float]) -> list[Bar]:
    start = date(2026, 1, 5)
    return [
        Bar(
            date=start + timedelta(days=index),
            open=close,
            high=close * 1.01,
            low=close * 0.99,
            close=close,
            volume=100_000,
        )
        for index, close in enumerate(closes)
    ]


class BacktestStage5Tests(unittest.TestCase):
    def test_signal_trace_does_not_change_when_future_bars_are_removed(self) -> None:
        bars = make_bars([10 + index * 0.1 for index in range(120)])
        config = BacktestConfig(warmup_bars=20, stop_loss_pct=0.10)

        full_trace = signal_trace(bars, config)
        cut = 73
        prefix_trace = signal_trace(bars[:cut], config)

        self.assertEqual(full_trace[:cut], prefix_trace)
        self.assertEqual(len(prefix_trace), cut)

    def test_t_plus_one_prevents_same_day_round_trip(self) -> None:
        closes = [10 + index * 0.1 for index in range(120)]
        closes += [closes[-1] - index * 0.3 for index in range(1, 20)]
        result = run_backtest(
            make_bars(closes),
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10, t_plus_one=True),
        )

        self.assertTrue(result.t_plus_one_verified)
        for trade in result.trades:
            if trade.exit_date is not None:
                self.assertGreater(trade.exit_date, trade.entry_date)

    def test_t_plus_one_rejects_non_positive_holding_period(self) -> None:
        bars = make_bars([10 + index * 0.1 for index in range(120)])
        with self.assertRaisesRegex(ValueError, "T\\+1"):
            run_backtest(
                bars,
                BacktestConfig(warmup_bars=20, t_plus_one=False),
            )

    def test_point_in_time_universe_uses_latest_snapshot_not_future_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "universe.csv"
            path.write_text(
                "时点日期,代码,是否纳入\n"
                "2026-01-05,600000,1\n"
                "2026-02-01,600000,0\n"
                "2026-03-01,600000,1\n",
                encoding="utf-8",
            )
            universe = load_point_in_time_universe(path)

        self.assertIsInstance(universe, PointInTimeUniverse)
        self.assertTrue(universe.is_included(date(2026, 1, 20), "600000"))
        self.assertFalse(universe.is_included(date(2026, 2, 15), "600000"))
        self.assertTrue(universe.is_included(date(2026, 3, 15), "600000"))
        self.assertFalse(universe.is_included(date(2025, 12, 31), "600000"))

    def test_point_in_time_universe_rejects_duplicate_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "universe.csv"
            path.write_text(
                "时点日期,代码,是否纳入\n"
                "2026-01-05,600000,1\n"
                "2026-01-05,600000,0\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_point_in_time_universe(path)

    def test_backtest_records_audit_fields_and_discloses_missing_universe(self) -> None:
        bars = make_bars([10 + index * 0.1 for index in range(120)])
        result = run_backtest(
            bars,
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )

        self.assertTrue(result.lookahead_check)
        self.assertFalse(result.universe_verified)
        self.assertIn("幸存者偏差", result.survivorship_bias_disclosure)

    def test_backtest_report_contains_audit_status(self) -> None:
        bars = make_bars([10 + index * 0.1 for index in range(120)])
        result = run_backtest(
            bars,
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )
        report = render_backtest(result, "600000", "示例股份")

        self.assertIn("未来函数检查", report)
        self.assertIn("时点股票池", report)
        self.assertIn("幸存者偏差", report)
        self.assertEqual(report.count("未提供或未绑定时点股票池"), 1)

    def test_suspension_does_not_create_a_fill_price(self) -> None:
        closes = [10 + index * 0.1 for index in range(120)]
        bars = make_bars(closes)
        for index in (21, 22, 23):
            bars[index] = Bar(
                date=bars[index].date,
                open=bars[index].close,
                high=bars[index].close,
                low=bars[index].close,
                close=bars[index].close,
                volume=0,
            )
        result = run_backtest(
            bars,
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )

        self.assertIn("buy_limit_or_suspended", result.skipped_reasons)
        if result.trades:
            self.assertGreater(result.trades[0].entry_date, bars[23].date)


if __name__ == "__main__":
    unittest.main()
