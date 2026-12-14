from __future__ import annotations

import unittest
from datetime import date, timedelta

from ashare_analyzer.analysis import analyze, attach_market_constraint
from ashare_analyzer.models import Bar, DataQualityReport
from ashare_analyzer.nine_section import build_nine_section_report


def make_bars(closes: list[float], name: str = "synthetic") -> tuple[list[Bar], DataQualityReport]:
    start = date(2025, 1, 6)
    bars = [
        Bar(
            date=start + timedelta(days=index),
            open=close,
            high=close,
            low=close * 0.99,
            close=close,
            volume=100_000,
        )
        for index, close in enumerate(closes)
    ]
    quality = DataQualityReport(
        source=name,
        layout="tdx",
        valid_rows=len(bars),
        first_date=bars[0].date,
        last_date=bars[-1].date,
    )
    return bars, quality


class MarketIntegrationStageTests(unittest.TestCase):
    def test_below_all_index_forces_stock_position_to_zero(self) -> None:
        market_bars, market_quality = make_bars(
            [4000 - index * 10 for index in range(140)],
            "index",
        )
        market = analyze(
            market_bars,
            market_quality,
            "000001",
            "上证指数",
            "none",
        )
        cap = attach_market_constraint(market)
        self.assertEqual(cap.zone, "below_all")
        self.assertEqual(cap.cap_pct, 0)

        stock_bars, stock_quality = make_bars(
            [10 + index * 0.01 for index in range(140)],
            "stock",
        )
        stock = analyze(
            stock_bars,
            stock_quality,
            "600000",
            "示例股份",
            "none",
            market_cap_pct=cap.cap_pct,
            market_zone=cap.zone,
            market_basis=cap.basis,
            market_verified=True,
        )
        self.assertEqual(stock.final_position_pct, 0)
        self.assertEqual(stock.binding_constraint, "market")
        self.assertTrue(stock.market_verified)
        self.assertNotIn(
            "大盘四线约束未接入",
            "\n".join(stock.risks),
        )

        text = build_nine_section_report(stock, market=market)
        self.assertIn("大盘仓位上限 | 0%", text)
        self.assertIn("当前执行：min(已核验约束) = 0%", text)
        self.assertIn("已叠加大盘上限 0%", text)

    def test_index_cap_is_exposed_on_market_result(self) -> None:
        market_bars, market_quality = make_bars(
            [3000 + index for index in range(140)],
            "index",
        )
        market = analyze(
            market_bars,
            market_quality,
            "000001",
            "上证指数",
            "none",
        )
        cap = attach_market_constraint(market)
        self.assertEqual(cap.zone, "above_all")
        self.assertEqual(market.market_cap_pct, 80)
        self.assertTrue(market.market_verified)


if __name__ == "__main__":
    unittest.main()
