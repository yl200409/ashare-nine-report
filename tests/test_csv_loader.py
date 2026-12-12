from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ashare_analyzer.csv_loader import CsvFormatError, read_csv


SAMPLE = Path(__file__).resolve().parents[1] / "data" / "samples" / "demo_tdx.csv"


class CsvLoaderTests(unittest.TestCase):
    def test_reads_tdx_header_and_orders_dates(self) -> None:
        bars, report = read_csv(SAMPLE)
        self.assertGreater(len(bars), 80)
        self.assertEqual(report.valid_rows, len(bars))
        self.assertEqual(bars, sorted(bars, key=lambda bar: bar.date))
        self.assertEqual(bars[0].date.isoformat(), "2026-06-01")
        self.assertTrue(report.is_usable)

    def test_detects_duplicate_date(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,11,9,10.5,100\n"
            "2026-01-05,10.5,11,10,10.8,120\n"
            "2026-01-06,10.8,11.2,10.5,11,130\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.csv"
            path.write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(CsvFormatError, "重复日期"):
                read_csv(path)

    def test_detects_zero_volume_and_missing_weekday(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,11,9,10.5,100\n"
            "2026-01-07,10.5,11,10,10.8,0\n"
            "2026-01-08,10.8,11.2,10.5,11,130\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gaps.csv"
            path.write_text(text, encoding="utf-8")
            bars, report = read_csv(path)
        self.assertEqual(report.suspended_rows, ["2026-01-07"])
        self.assertEqual(
            [bar.date.isoformat() for bar in bars],
            ["2026-01-05", "2026-01-08"],
        )
        self.assertIn("2026-01-06", report.missing_weekdays)

    def test_rejects_inconsistent_ohlc(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,9.8,9.5,10.5,100\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.csv"
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(CsvFormatError):
                read_csv(path, strict=True)

    def test_supports_ochl_layout(self) -> None:
        text = (
            "2026-01-05,10,10.5,11,9,100\n"
            "2026-01-06,10.5,10.8,11.2,10,120\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ochl.csv"
            path.write_text(text, encoding="utf-8")
            bars, report = read_csv(path, layout="ochl")
        self.assertEqual(bars[0].close, 10.5)
        self.assertEqual(bars[0].high, 11)
        self.assertTrue(report.is_usable)

    def test_flags_large_price_jump(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,10.5,9.5,10,100\n"
            "2026-01-06,15,15.5,14.5,15,120\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jump.csv"
            path.write_text(text, encoding="utf-8")
            _, report = read_csv(path)
        self.assertIn("large_price_jump", {issue.code for issue in report.warnings})

    def test_reads_gbk_tab_delimited_xls_with_title_row(self) -> None:
        text = (
            "中国汽研 (601965)\n"
            "时间\t开盘\t最高\t最低\t收盘\t成交量\tDKTD.短线多\n"
            "2025/01/22\t16.41\t16.43\t15.98\t16.28\t3881174\t16.43\n"
            "2025/01/23\t16.37\t16.49\t15.96\t16.02\t7490822\t16.43\n"
            "#数据来源:通达信\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "601965.xls"
            path.write_bytes(text.encode("gb18030"))
            bars, report = read_csv(path)
        self.assertEqual(len(bars), 2)
        self.assertEqual(bars[0].date.isoformat(), "2025-01-22")
        self.assertEqual(bars[0].close, 16.28)
        self.assertTrue(report.is_usable)

    def test_rejects_real_binary_xls_with_clear_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "real.xls"
            path.write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 32)
            with self.assertRaisesRegex(CsvFormatError, "另存为"):
                read_csv(path)

    @unittest.skipUnless(
        (Path(__file__).resolve().parents[1] / "601965.xls").exists(),
        "local 601965 export is not present",
    )
    def test_reads_real_tdx_601965_export(self) -> None:
        path = Path(__file__).resolve().parents[1] / "601965.xls"
        bars, report = read_csv(path)
        self.assertEqual(report.valid_rows, 420)
        self.assertEqual(bars[0].date.isoformat(), "2025-01-22")
        self.assertEqual(bars[-1].date.isoformat(), "2026-10-21")
        self.assertTrue(report.is_usable)


if __name__ == "__main__":
    unittest.main()
