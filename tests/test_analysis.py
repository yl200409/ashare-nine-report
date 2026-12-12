from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from ashare_analyzer.analysis import analyze
from ashare_analyzer.csv_loader import read_csv
from ashare_analyzer.models import Bar, DataQualityReport
from ashare_analyzer.report import build_report, save_report


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "demo_tdx.csv"


class AnalysisTests(unittest.TestCase):
    def test_analysis_is_deterministic_and_bounded(self) -> None:
        bars, quality = read_csv(SAMPLE)
        first = analyze(bars, quality, "600000", "示例股份", "qfq")
        second = analyze(bars, quality, "600000", "示例股份", "qfq")
        self.assertEqual(first.latest.date, bars[-1].date)
        self.assertEqual(first.latest.close, bars[-1].close)
        self.assertEqual(first.final_position_pct, second.final_position_pct)
        self.assertGreaterEqual(first.final_position_pct, 0)
        self.assertLessEqual(first.final_position_pct, 30)
        self.assertIn(first.region, {
            "above_both", "below_both", "long_up_short_down",
            "short_up_long_down", "crossed", "short_down_long_up",
            "insufficient_data",
        })

    def test_report_contains_required_sections(self) -> None:
        bars, quality = read_csv(SAMPLE)
        result = analyze(bars, quality, "600000", "示例股份", "qfq")
        text = build_report(result)
        for heading in (
            "最新有效行情日期",
            "趋势与通道",
            "支撑位与压力位",
            "已持仓",
            "未持仓",
            "三情景推演",
            "关键价位",
            "仓位管理",
            "分阶段仓位计划",
            "数据质量明细",
        ):
            self.assertIn(heading, text)
        for stage in ("试仓", "加仓", "减仓", "退出"):
            self.assertIn(f"| {stage} |", text)
        self.assertEqual(
            [step.stage for step in result.position_plan],
            ["试仓", "加仓", "减仓", "退出"],
        )
        self.assertIn("仓位约束链", text)
        self.assertIn("大盘四线约束未接入单股分析入口", text)
        self.assertNotIn("无结构（）", text)
        self.assertIn("不构成投资建议", text)
        with tempfile.TemporaryDirectory() as tmp:
            path = save_report(text, Path(tmp) / "report.txt")
            self.assertTrue(path.exists())
            self.assertIn("示例股份", path.read_text(encoding="utf-8-sig"))

    def test_insufficient_long_window_is_disclosed(self) -> None:
        bars, quality = read_csv(SAMPLE)
        short_bars = bars[:40]
        result = analyze(short_bars, quality, "600000", "示例股份", "qfq")
        text = build_report(result)
        self.assertIn("未达到 90 根预热要求", text)
        self.assertEqual(result.final_position_pct, 0)
        self.assertEqual(result.region, "insufficient_data")
        self.assertNotIn("重新站稳短线多", text)
        self.assertNotIn("收盘跌破短线空", text)
        self.assertNotIn("长线多", text.split("## 支撑位与压力位", 1)[1].split("## 交易计划", 1)[0])

    def test_below_both_bottom_candidate_is_capped_trial(self) -> None:
        # A falling channel followed by a completed low-nine must not turn
        # into an unrestricted reversal position.
        # Stop on a completed 9/9, not on the following restart bar.
        closes = [30 - index * 0.1 for index in range(121)]
        bars = []
        for index, close in enumerate(closes):
            bars.append(
                Bar(
                    date=date(2026, 1, 5) + timedelta(days=index),
                    open=close,
                    high=close * 1.01,
                    low=close * 0.99,
                    close=close,
                    volume=100_000,
                )
            )
        result = analyze(
            bars,
            DataQualityReport(source="synthetic", layout="tdx", valid_rows=len(bars)),
            "TEST",
            "合成样本",
            "none",
        )
        self.assertEqual(result.region, "below_both")
        self.assertIsNotNone(result.weekly_latest)
        self.assertTrue(result.latest.nine_down_active)
        self.assertEqual(result.latest.nine_down, 9)
        self.assertEqual(result.region_base_pct, 10)
        self.assertEqual(result.structure_cap_pct, 20)
        self.assertEqual(result.final_position_pct, 10)
        self.assertLessEqual(result.final_position_pct, 30)
        self.assertLessEqual(result.region_base_pct, 10)
        self.assertEqual(result.position_plan[0].stage, "试仓")
        self.assertEqual(result.position_plan[0].target, "≤10%")
        self.assertIsNotNone(result.daily_structure)
        self.assertIn("market", result.position_components)
        self.assertIn(result.binding_constraint, {
            "market", "trend", "structure", "fundamental", "single_stock",
        })


if __name__ == "__main__":
    unittest.main()
