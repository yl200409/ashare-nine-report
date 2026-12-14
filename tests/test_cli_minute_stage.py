from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from ashare_analyzer.cli import main
from ashare_analyzer.timeframes import SESSION_30M_TIMES


SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "demo_tdx.csv"


class CliMinuteStageTests(unittest.TestCase):
    def test_nine_report_consumes_market_and_30m_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            market = root / "market.csv"
            minute = root / "minute30.csv"
            output = root / "report.md"

            market_lines = ["日期,开盘,最高,最低,收盘,成交量"]
            start = date(2025, 1, 6)
            for index in range(140):
                close = 3000 + index
                day = start + timedelta(days=index)
                market_lines.append(
                    f"{day},{close},{close},{close * 0.99:.2f},{close},100000"
                )
            market.write_text("\n".join(market_lines) + "\n", encoding="utf-8")

            minute_lines = ["日期,开盘,最高,最低,收盘,成交量"]
            for day_offset in range(2):
                day = date(2026, 1, 5) + timedelta(days=day_offset)
                for index, clock in enumerate(SESSION_30M_TIMES):
                    price = 10 + day_offset * 0.2 + index * 0.01
                    moment = datetime.combine(day, clock)
                    minute_lines.append(
                        f"{moment:%Y-%m-%d %H:%M},{price},{price + 0.02},"
                        f"{price - 0.02},{price + 0.01},1000"
                    )
            minute.write_text("\n".join(minute_lines) + "\n", encoding="utf-8")

            code = main(
                [
                    "nine-report",
                    "--csv",
                    str(SAMPLE),
                    "--code",
                    "600000",
                    "--name",
                    "示例股份",
                    "--volume-unit",
                    "hand",
                    "--adjust",
                    "qfq",
                    "--market-csv",
                    str(market),
                    "--minute-csv",
                    str(minute),
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, 0)
            text = output.read_text(encoding="utf-8-sig")
            self.assertIn("可执行大盘区域", text)
            self.assertIn("大盘仓位上限", text)
            self.assertIn("60 分钟", text)
            self.assertIn("90 分钟", text)
            self.assertIn("120 分钟", text)
            self.assertNotIn("60 分钟 | 未接入", text)
            self.assertIn("样本 8 根", text)
            self.assertIn("样本 6 根", text)
            self.assertIn("样本 4 根", text)


if __name__ == "__main__":
    unittest.main()
