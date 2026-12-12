from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from ashare_analyzer.fund_flow import (
    EfinanceUnavailableError,
    FundFlowDataError,
    fetch_fund_flow,
    format_fund_flow_table,
    validate_fund_flow_rows,
)


def make_rows() -> list[dict[str, object]]:
    return [
        {
            "日期": "2026-10-22",
            "收盘价": 12.34,
            "涨跌幅": 1.23,
            "主力净流入": 100.0,
            "超大单净流入": 60.0,
            "大单净流入": 40.0,
            "中单净流入": -30.0,
            "小单净流入": -70.0,
            "主力净流入占比": 2.5,
        },
        {
            "日期": "2026-10-23",
            "收盘价": 12.56,
            "涨跌幅": 1.78,
            "主力净流入": -40.0,
            "超大单净流入": -20.0,
            "大单净流入": -20.0,
            "中单净流入": 10.0,
            "小单净流入": 30.0,
            "主力净流入占比": -1.0,
        },
    ]


class FundFlowTests(unittest.TestCase):
    def test_maps_and_validates_four_level_flow(self) -> None:
        rows = validate_fund_flow_rows(make_rows(), source="efinance")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].trade_date, date(2026, 10, 22))
        self.assertEqual(rows[0].main_net, 100.0)
        self.assertEqual(rows[0].super_large_net, 60.0)
        self.assertEqual(rows[0].large_net, 40.0)
        self.assertTrue(rows[0].is_consistent)
        self.assertTrue(rows[1].is_consistent)

    def test_rejects_main_net_that_does_not_equal_large_levels(self) -> None:
        frame = make_rows()
        frame[0]["主力净流入"] = 99.0
        with self.assertRaisesRegex(FundFlowDataError, "主力净额"):
            validate_fund_flow_rows(frame, source="efinance")

    def test_rejects_rows_that_do_not_sum_to_zero(self) -> None:
        frame = make_rows()
        frame[1]["小单净流入"] = 31.0
        with self.assertRaisesRegex(FundFlowDataError, "四档合计"):
            validate_fund_flow_rows(frame, source="efinance")

    def test_rejects_missing_required_column(self) -> None:
        frame = make_rows()
        for row in frame:
            del row["超大单净流入"]
        with self.assertRaisesRegex(FundFlowDataError, "超大单净流入"):
            validate_fund_flow_rows(frame, source="efinance")

    def test_rejects_missing_optional_values_only_in_table(self) -> None:
        frame = make_rows()
        frame[0]["收盘价"] = None
        rows = validate_fund_flow_rows(frame, source="efinance")
        self.assertIsNone(rows[0].close)

    def test_rejects_invalid_date_and_non_numeric_value(self) -> None:
        frame = make_rows()
        frame[0]["日期"] = "not-a-date"
        with self.assertRaisesRegex(FundFlowDataError, "日期"):
            validate_fund_flow_rows(frame, source="efinance")

        frame = make_rows()
        frame[0]["主力净流入"] = "bad"
        with self.assertRaisesRegex(FundFlowDataError, "主力净流入"):
            validate_fund_flow_rows(frame, source="efinance")

    def test_fetch_returns_latest_five_rows_in_date_order(self) -> None:
        frame = [
            {
                "日期": f"2026-10-{day:02d}",
                "收盘价": 10.0 + day,
                "涨跌幅": 0.0,
                "主力净流入": 10.0,
                "超大单净流入": 6.0,
                "大单净流入": 4.0,
                "中单净流入": -4.0,
                "小单净流入": -6.0,
            }
            for day in range(1, 8)
        ]
        with patch("ashare_analyzer.fund_flow._load_history_bill", return_value=frame):
            result = fetch_fund_flow("600438", days=5)
        self.assertEqual(len(result.rows), 5)
        self.assertEqual(result.rows[0].trade_date, date(2026, 10, 3))
        self.assertEqual(result.rows[-1].trade_date, date(2026, 10, 7))
        self.assertEqual(result.source, "efinance")
        self.assertEqual(result.data_source, "东方财富")

    def test_table_preserves_units_and_validation_note(self) -> None:
        with patch(
            "ashare_analyzer.fund_flow._load_history_bill",
            return_value=make_rows(),
        ):
            result = fetch_fund_flow("600438")
        text = format_fund_flow_table(result)
        self.assertIn("主力净额=超大单+大单", text)
        self.assertIn("不得把通达信 OHLCV 反推为主力四档", text)
        self.assertIn("2026-10-23", text)

    def test_missing_efinance_has_actionable_error(self) -> None:
        with patch(
            "ashare_analyzer.fund_flow._load_history_bill",
            side_effect=EfinanceUnavailableError("请安装 efinance"),
        ):
            with self.assertRaisesRegex(EfinanceUnavailableError, "efinance"):
                fetch_fund_flow("600438")

    def test_requires_positive_day_count(self) -> None:
        with self.assertRaisesRegex(ValueError, "days"):
            fetch_fund_flow("600438", days=0)

    def test_loader_failure_is_labeled_as_unverified(self) -> None:
        with patch(
            "ashare_analyzer.fund_flow._load_history_bill",
            side_effect=FundFlowDataError("东方财富接口断连"),
        ):
            with self.assertRaisesRegex(FundFlowDataError, "未完成核验|东方财富"):
                fetch_fund_flow("600438")


if __name__ == "__main__":
    unittest.main()
