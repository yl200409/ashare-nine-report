from __future__ import annotations

import unittest
from datetime import date, timedelta

from ashare_analyzer.backtest import BacktestConfig, run_backtest
from ashare_analyzer.models import Bar


def make_bars(closes: list[float], volumes: list[float] | None = None) -> list[Bar]:
    start = date(2026, 1, 5)
    result: list[Bar] = []
    for index, close in enumerate(closes):
        volume = 100_000 if volumes is None else volumes[index]
        result.append(
            Bar(
                date=start + timedelta(days=index),
                open=close,
                high=close * 1.01,
                low=close * 0.99,
                close=close,
                volume=volume,
            )
        )
    return result


class BacktestTests(unittest.TestCase):
    def test_limit_up_open_blocks_buy(self) -> None:
        closes = [10 + index * 0.1 for index in range(120)]
        bars = make_bars(closes)
        bars[21] = Bar(
            date=bars[21].date,
            open=bars[20].close * 1.10,
            high=bars[20].close * 1.10,
            low=bars[20].close * 1.10,
            close=bars[20].close * 1.10,
            volume=100_000,
        )
        result = run_backtest(
            bars,
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )
        self.assertIn("buy_limit_or_suspended", result.skipped_reasons)

    def test_limit_down_open_blocks_sell(self) -> None:
        closes = [10 + index * 0.1 for index in range(120)]
        bars = make_bars(closes)
        # The rising series enters after the channel breakout near index 20.
        # A sharp close at index 30 creates a stop-loss sell signal; the next
        # bar opens at the main-board limit-down price and must not be sold.
        trigger_index = 30
        bars[trigger_index] = Bar(
            date=bars[trigger_index].date,
            open=10.5,
            high=10.6,
            low=9.9,
            close=10.0,
            volume=100_000,
        )
        limit_down = round(bars[trigger_index].close * 0.90, 2)
        bars[trigger_index + 1] = Bar(
            date=bars[trigger_index + 1].date,
            open=limit_down,
            high=limit_down,
            low=limit_down,
            close=limit_down,
            volume=100_000,
        )
        result = run_backtest(
            bars,
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.03),
        )
        self.assertIn("sell_limit_or_suspended", result.skipped_reasons)

    def test_next_open_execution_and_costs(self) -> None:
        # A rising series triggers above_both; a later fall triggers exit.
        closes = [10 + index * 0.1 for index in range(120)]
        closes += [closes[-1] - index * 0.3 for index in range(1, 20)]
        result = run_backtest(
            make_bars(closes),
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )
        self.assertGreaterEqual(result.trade_count, 1)
        if result.trades:
            trade = result.trades[0]
            self.assertIsNotNone(trade.exit_date)
            self.assertGreater(trade.entry_cost, trade.entry_price * trade.shares)
            self.assertLessEqual(
                trade.entry_cost,
                result.initial_cash * result.config.max_position_pct + 1e-6,
            )

    def test_zero_volume_blocks_order(self) -> None:
        closes = [10 + index * 0.1 for index in range(120)]
        volumes = [100_000] * len(closes)
        volumes[21] = 0
        volumes[22] = 0
        result = run_backtest(
            make_bars(closes, volumes),
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )
        self.assertIn("buy_limit_or_suspended", result.skipped_reasons)

    def test_result_metrics_are_bounded(self) -> None:
        closes = [10 + index * 0.1 for index in range(120)]
        result = run_backtest(
            make_bars(closes),
            BacktestConfig(warmup_bars=20, stop_loss_pct=0.10),
        )
        self.assertGreaterEqual(result.max_drawdown_pct, 0)
        self.assertLessEqual(result.max_drawdown_pct, 1)
        self.assertGreaterEqual(result.win_rate_pct, 0)
        self.assertLessEqual(result.win_rate_pct, 100)
        self.assertGreaterEqual(result.exposure_ratio, 0)
        self.assertLessEqual(result.exposure_ratio, 1)


if __name__ == "__main__":
    unittest.main()
