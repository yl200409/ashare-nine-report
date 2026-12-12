from __future__ import annotations

import unittest
from datetime import date, timedelta
from pathlib import Path

from ashare_analyzer.analysis import analyze
from ashare_analyzer.csv_loader import read_csv
from ashare_analyzer.models import Bar
from ashare_analyzer.report import build_report


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "demo_tdx.csv"


class ReportStageTests(unittest.TestCase):
    def setUp(self) -> None:
        bars, quality = read_csv(SAMPLE, adjust="qfq", volume_unit="hand")
        start = bars[0].date
        extra = [
            Bar(
                date=start - timedelta(days=30 - index),
                open=9.0,
                high=9.1,
                low=8.9,
                close=9.0,
                volume=90_000,
            )
            for index in range(20)
        ]
        bars = extra + bars
        self.assertGreaterEqual(len(bars), 90)
        self.result = analyze(bars, quality, "600000", "示例股份", "qfq")
        self.text = build_report(self.result)

    def test_report_has_data_cutoff_and_missing_disclosure(self) -> None:
        self.assertIn("数据截止", self.text)
        self.assertIn("最新有效行情日期", self.text)
        self.assertIn("未完成停牌确认", self.text)

    def test_report_has_held_and_unheld_columns(self) -> None:
        self.assertIn("### 已持仓", self.text)
        self.assertIn("### 未持仓", self.text)

    def test_report_has_three_scenarios_with_numbers(self) -> None:
        for heading in ("上涨情景", "震荡情景", "下跌情景"):
            self.assertIn(heading, self.text)
        self.assertIn("触发条件", self.text)

    def test_report_has_key_levels_and_risk_disclaimer(self) -> None:
        self.assertIn("## 关键价位", self.text)
        self.assertIn("涨停价参考", self.text)
        self.assertIn("止损位", self.text)
        self.assertIn("不构成投资建议", self.text)

    def test_no_placeholder_empty_parentheses(self) -> None:
        self.assertNotIn("无结构（）", self.text)
        self.assertNotIn("不可计算（）", self.text)
