from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from ashare_analyzer.cli import build_parser, main
from ashare_analyzer.fund_flow import EfinanceUnavailableError


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "demo_tdx.csv"


class CliTests(unittest.TestCase):
    def test_backtest_help_can_be_rendered(self) -> None:
        parser = build_parser()
        backtest = parser._subparsers._group_actions[0].choices["backtest"]
        help_text = backtest.format_help()
        self.assertIn("收盘止损阈值", help_text)

    def test_validate_analyze_chart_backtest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "report.txt"
            chart = root / "chart.svg"
            backtest = root / "backtest.txt"
            self.assertEqual(
                main(["validate", "--csv", str(SAMPLE)]),
                0,
            )
            self.assertEqual(
                main([
                    "analyze", "--csv", str(SAMPLE), "--code", "600000",
                    "--name", "示例股份", "--output", str(report),
                    "--chart", str(chart),
                ]),
                0,
            )
            self.assertTrue(report.exists())
            self.assertIn("<svg", chart.read_text(encoding="utf-8"))
            self.assertEqual(
                main([
                    "backtest", "--csv", str(SAMPLE), "--code", "600000",
                    "--name", "示例股份", "--output", str(backtest),
                    "--warmup", "20",
                ]),
                0,
            )
            self.assertTrue(backtest.exists())

    def test_nine_report_cli_generates_markdown(self) -> None:
        example = Path(__file__).resolve().parents[1] / "examples" / "demo_tdx.csv"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "nine.md"
            code = main(
                [
                    "nine-report",
                    "--csv",
                    str(example),
                    "--code",
                    "600000",
                    "--name",
                    "示例股份",
                    "--volume-unit",
                    "hand",
                    "--adjust",
                    "qfq",
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, 0)
            text = output.read_text(encoding="utf-8-sig")
            self.assertIn("## 一、大盘仓位", text)
            self.assertIn("未完成核验", text)

    def test_fund_flow_help_and_missing_dependency_error(self) -> None:
        parser = build_parser()
        fund_flow = parser._subparsers._group_actions[0].choices["fund-flow"]
        self.assertIn("--code", fund_flow.format_help())
        with patch(
            "ashare_analyzer.cli.fetch_fund_flow",
            side_effect=EfinanceUnavailableError("请安装 efinance"),
        ):
            with self.assertRaises(SystemExit) as raised:
                main(["fund-flow", "--code", "600438"])
        self.assertEqual(raised.exception.code, 2)

    def test_validate_json_emits_data_contract_summary(self) -> None:
        output = StringIO()
        with redirect_stdout(output):
            code = main(
                [
                    "validate",
                    "--csv",
                    str(SAMPLE),
                    "--adjust",
                    "qfq",
                    "--json",
                ]
            )
        self.assertEqual(code, 0)
        json_text = output.getvalue().split("\n{", 1)[-1]
        if not json_text.startswith("{"):
            json_text = "{" + json_text
        payload = json.loads(json_text)
        self.assertEqual(payload["data_contract_version"], "1.0")
        self.assertEqual(payload["adjust"], "qfq")
        self.assertEqual(payload["latest_date"], "2026-09-30")

    def test_common_data_quality_options_are_exposed(self) -> None:
        parser = build_parser()
        choices = parser._subparsers._group_actions[0].choices
        for name in ("validate", "analyze", "chart", "backtest"):
            with self.subTest(name=name):
                help_text = choices[name].format_help()
                self.assertIn("--calendar", help_text)
                self.assertIn("--volume-unit", help_text)
                self.assertIn("--adjust", help_text)

    def test_backtest_accepts_point_in_time_universe_and_reports_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            universe = root / "universe.csv"
            backtest = root / "backtest.txt"
            universe.write_text(
                "时点日期,代码,是否纳入\n"
                "2026-01-01,600000,1\n"
                "2026-09-30,600000,1\n",
                encoding="utf-8",
            )
            output = StringIO()
            with redirect_stdout(output):
                code = main(
                    [
                        "backtest",
                        "--csv",
                        str(SAMPLE),
                        "--code",
                        "600000",
                        "--name",
                        "示例股份",
                        "--output",
                        str(backtest),
                        "--warmup",
                        "20",
                        "--universe",
                        str(universe),
                    ]
                )
            self.assertEqual(code, 0)
            text = backtest.read_text(encoding="utf-8-sig")
            self.assertIn("时点股票池：已验证", text)
            self.assertIn("未来函数检查：通过", text)
            self.assertIn("T+1 检查：通过", text)

    def test_backtest_rejects_disabling_t_plus_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backtest = Path(tmp) / "backtest.txt"
            with self.assertRaises(SystemExit) as raised:
                main(
                    [
                        "backtest",
                        "--csv",
                        str(SAMPLE),
                        "--code",
                        "600000",
                        "--name",
                        "示例股份",
                        "--output",
                        str(backtest),
                        "--warmup",
                        "20",
                        "--no-t-plus-one",
                    ]
                )
            self.assertEqual(raised.exception.code, 2)
            self.assertFalse(backtest.exists())


if __name__ == "__main__":
    unittest.main()
