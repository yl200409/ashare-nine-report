from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ashare_analyzer.csv_loader import read_csv
from ashare_analyzer.tdx2db_bridge import (
    Tdx2dbBridgeError,
    export_daily_csv,
    inspect_database,
)


def create_database(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE daily_data (
                id INTEGER PRIMARY KEY,
                code TEXT NOT NULL,
                market INTEGER NOT NULL,
                datetime DATETIME,
                date DATETIME NOT NULL,
                open REAL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                amount REAL,
                ma5 REAL
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO daily_data
                (code, market, datetime, date, open, high, low, close, volume, amount)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("601965", 1, "2026-01-05", "2026-01-05", 10, 11, 9.5, 10.5, 100, 1050),
                ("601965", 1, "2026-01-06", "2026-01-06", 10.5, 11.2, 10.2, 11, 120, 1300),
                ("600000", 1, "2026-01-05", "2026-01-05", 8, 9, 7.8, 8.8, 200, 1760),
            ],
        )


class Tdx2dbBridgeTests(unittest.TestCase):
    def test_inspect_database_reports_daily_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            database = Path(tmp) / "tdx_data.db"
            create_database(database)
            summary = inspect_database(database)
        self.assertIn("daily_data", summary["tables"])
        self.assertEqual(summary["daily_data"]["rows"], 3)
        self.assertEqual(summary["daily_data"]["codes"], 2)
        self.assertEqual(summary["daily_data"]["earliest"], "2026-01-05")

    def test_exports_canonical_csv_readable_by_existing_loader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "tdx_data.db"
            output = root / "601965.csv"
            audit_path = root / "601965.audit.json"
            create_database(database)

            audit = export_daily_csv(
                database,
                "sh601965",
                output,
                audit_json=audit_path,
            )
            bars, quality = read_csv(
                output,
                volume_unit="hand",
                adjust="none",
                strict=True,
            )
            saved_audit = json.loads(audit_path.read_text(encoding="utf-8"))

        self.assertEqual(audit.exported_rows, 2)
        self.assertTrue(audit.usable)
        self.assertEqual([bar.close for bar in bars], [10.5, 11.0])
        self.assertTrue(quality.is_usable)
        self.assertEqual(quality.volume_unit, "hand")
        self.assertEqual(quality.adjust, "none")
        self.assertEqual(saved_audit["adjust"], "none")
        self.assertEqual(saved_audit["volume_unit"], "hand")

    def test_date_range_is_inclusive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "tdx_data.db"
            output = root / "range.csv"
            create_database(database)
            audit = export_daily_csv(
                database,
                "601965",
                output,
                start_date="2026-01-06",
                end_date="2026-01-06",
            )
        self.assertEqual(audit.exported_rows, 1)
        self.assertEqual(audit.first_date, "2026-01-06")

    def test_rejects_duplicate_dates_instead_of_selecting_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "tdx_data.db"
            output = root / "duplicate.csv"
            create_database(database)
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    """
                    INSERT INTO daily_data
                        (code, market, datetime, date, open, high, low, close, volume, amount)
                    VALUES ('601965', 1, '2026-01-05', '2026-01-05',
                            10, 11, 9.5, 10.5, 100, 1050)
                    """
                )
            audit = export_daily_csv(database, "601965", output)
        self.assertFalse(audit.usable)
        self.assertEqual(audit.duplicate_dates, ["2026-01-05"])

    def test_does_not_fill_null_or_invalid_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "tdx_data.db"
            output = root / "invalid.csv"
            create_database(database)
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    """
                    INSERT INTO daily_data
                        (code, market, datetime, date, open, high, low, close, volume, amount)
                    VALUES ('601965', 1, '2026-01-07', '2026-01-07',
                            NULL, 11, 10, 10.5, 100, 1050)
                    """
                )
            audit = export_daily_csv(database, "601965", output)
        self.assertFalse(audit.usable)
        self.assertIn("2026-01-07", audit.null_rows)

    def test_missing_database_and_missing_table_are_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing.db"
            with self.assertRaises(FileNotFoundError):
                inspect_database(missing)

            empty = root / "empty.db"
            with closing(sqlite3.connect(empty)):
                pass
            with self.assertRaisesRegex(Tdx2dbBridgeError, "daily_data"):
                inspect_database(empty)


if __name__ == "__main__":
    unittest.main()
