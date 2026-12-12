from __future__ import annotations

import unittest
from datetime import timedelta
from pathlib import Path

from ashare_analyzer.analysis import analyze
from ashare_analyzer.csv_loader import read_csv
from ashare_analyzer.models import Bar
from ashare_analyzer.nine_section import build_nine_section_report


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "demo_tdx.csv"


class NineSectionReportTests(unittest.TestCase):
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
        self.text = build_nine_section_report(self.result)

    def test_all_nine_sections_exist(self) -> None:
        for heading in (
            "## 一、大盘仓位",
            "## 二、今日行情",
            "## 二·补 盈利能力指标",
            "## 三、DKTD 通道线",
            "## 四、资金面",
            "## 五、多周期结构",
            "## 六、操作建议",
            "## 七、三情景推演",
            "## 八、关键价位",
            "## 九、总结",
        ):
            self.assertIn(heading, self.text)

    def test_missing_external_sections_are_disclosed(self) -> None:
        self.assertIn("未完成核验", self.text)
        self.assertIn("未提供上证指数 CSV", self.text)
        self.assertIn("未提供资金流数据", self.text)
        self.assertIn("未提供基本面数据", self.text)

    def test_report_has_disclaimer_and_position_chain(self) -> None:
        self.assertIn("不构成投资建议", self.text)
        self.assertIn("仓位推导链", self.text)
        self.assertIn("单股规则上限", self.text)

    def test_no_empty_placeholder_parentheses(self) -> None:
        self.assertNotIn("无结构（）", self.text)
        self.assertNotIn("不可计算（）", self.text)


if __name__ == "__main__":
    unittest.main()
