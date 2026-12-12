from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from ashare_analyzer.csv_loader import (
    CsvFormatError,
    build_quality_summary,
    load_trading_calendar,
    read_csv,
)


def write_text(root: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    path = root / name
    path.write_text(text, encoding=encoding)
    return path


def write_calendar(root: Path, rows: list[tuple[str, str]]) -> Path:
    path = root / "trading_calendar.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["日期", "是否交易日", "交易所"])
        for day, is_open in rows:
            writer.writerow([day, is_open, "SSE"])
    return path


class QualityStageTests(unittest.TestCase):
    def test_accepts_utf16_tab_separated_text_xls(self) -> None:
        text = (
            "日期\t开盘\t最高\t最低\t收盘\t成交量\n"
            "2026-01-05\t10\t11\t9\t10.5\t100\n"
            "2026-01-06\t10.5\t11.2\t10\t11\t120\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "utf16.xls"
            path.write_bytes(text.encode("utf-16"))
            bars, report = read_csv(path)
        self.assertEqual(len(bars), 2)
        self.assertTrue(report.is_usable)
        self.assertEqual(report.encoding, "utf-16")
        self.assertEqual(report.delimiter, "tab")

    def test_rejects_duplicate_date_even_in_non_strict_mode(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,11,9,10.5,100\n"
            "2026-01-05,10.5,11,10,10.8,120\n"
            "2026-01-06,10.8,11.2,10.5,11,130\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp), "duplicate.csv", text)
            with self.assertRaisesRegex(CsvFormatError, "重复日期"):
                read_csv(path)

    def test_rejects_unsorted_input_instead_of_silently_sorting(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-06,10.5,11.2,10,11,120\n"
            "2026-01-05,10,11,9,10.5,100\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp), "unsorted.csv", text)
            with self.assertRaisesRegex(CsvFormatError, "递增"):
                read_csv(path)

    def test_classifies_gaps_with_trading_calendar(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,11,9,10.5,100\n"
            "2026-01-06,10.5,11.2,10,11,120\n"
            "2026-01-08,10.8,11.2,10.5,11,130\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_text(root, "bars.csv", text)
            calendar = write_calendar(
                root,
                [
                    ("2026-01-05", "1"),
                    ("2026-01-06", "1"),
                    ("2026-01-07", "0"),
                    ("2026-01-08", "1"),
                ],
            )
            bars, report = read_csv(path, calendar_path=calendar)
        self.assertEqual(len(bars), 3)
        self.assertEqual(report.missing_trading_days, [])
        self.assertEqual(report.calendar_closed_days, ["2026-01-07"])
        self.assertEqual(report.missing_weekdays, [])
        self.assertTrue(report.calendar_verified)

    def test_calendar_marks_open_missing_day_as_suspension_candidate(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,11,9,10.5,100\n"
            "2026-01-07,10.5,11.2,10,11,120\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_text(root, "bars.csv", text)
            calendar = write_calendar(
                root,
                [
                    ("2026-01-05", "1"),
                    ("2026-01-06", "1"),
                    ("2026-01-07", "1"),
                ],
            )
            _, report = read_csv(path, calendar_path=calendar)
        self.assertEqual(report.missing_trading_days, ["2026-01-06"])
        self.assertEqual(report.suspension_candidates, ["2026-01-06"])

    def test_volume_unit_aliases_are_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hand = write_text(
                root,
                "hand.csv",
                "日期,开盘,最高,最低,收盘,成交量(手)\n"
                "2026-01-05,10,11,9,10.5,100\n",
            )
            _, hand_report = read_csv(hand)
            share = write_text(
                root,
                "share.csv",
                "日期,开盘,最高,最低,收盘,成交量(股)\n"
                "2026-01-05,10,11,9,10.5,10000\n",
            )
            _, share_report = read_csv(share)
        self.assertEqual(hand_report.volume_unit, "hand")
        self.assertEqual(share_report.volume_unit, "share")

    def test_explicit_volume_unit_conflict_is_rejected(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量(手)\n"
            "2026-01-05,10,11,9,10.5,100\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp), "conflict.csv", text)
            with self.assertRaisesRegex(CsvFormatError, "成交量单位"):
                read_csv(path, volume_unit="share")

    def test_missing_volume_unit_is_disclosed(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量\n"
            "2026-01-05,10,11,9,10.5,100\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp), "unknown-unit.csv", text)
            _, report = read_csv(path)
        self.assertEqual(report.volume_unit, "unknown")
        self.assertIn("volume_unit_unknown", {issue.code for issue in report.warnings})

    def test_adjustment_must_be_a_known_mode(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量(手)\n"
            "2026-01-05,10,11,9,10.5,100\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp), "adjust.csv", text)
            _, report = read_csv(path, adjust="qfq")
            self.assertEqual(report.adjust, "qfq")
            with self.assertRaisesRegex(CsvFormatError, "复权"):
                read_csv(path, adjust="forward")

    def test_calendar_loader_rejects_duplicate_dates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_calendar(
                Path(tmp),
                [
                    ("2026-01-05", "1"),
                    ("2026-01-05", "0"),
                ],
            )
            with self.assertRaisesRegex(CsvFormatError, "重复"):
                load_trading_calendar(path)

    def test_quality_summary_is_json_serializable(self) -> None:
        text = (
            "日期,开盘,最高,最低,收盘,成交量(手)\n"
            "2026-01-05,10,11,9,10.5,100\n"
            "2026-01-06,10.5,11.2,10,11,120\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp), "summary.csv", text)
            bars, report = read_csv(path, adjust="qfq")
        summary = build_quality_summary(report, bars)
        encoded = json.dumps(summary, ensure_ascii=False)
        self.assertIn("data_contract_version", summary)
        self.assertEqual(summary["data_contract_version"], "1.0")
        self.assertEqual(summary["adjust"], "qfq")
        self.assertEqual(summary["volume_unit"], "hand")
        self.assertEqual(summary["latest_date"], "2026-01-06")
        self.assertIn("issues", json.loads(encoded))


if __name__ == "__main__":
    unittest.main()
