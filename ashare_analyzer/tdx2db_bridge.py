"""Export tdx2db SQLite daily bars into the project's canonical CSV format.

The core analyzer intentionally depends only on the standard library. This
module therefore reads SQLite directly with ``sqlite3`` instead of importing
tdx2db, pandas, or SQLAlchemy. tdx2db remains an optional, external ingestion
tool.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Iterable


class Tdx2dbBridgeError(ValueError):
    """Raised when a tdx2db SQLite source cannot be exported safely."""


@dataclass
class Tdx2dbExportAudit:
    source: str
    code: str
    table_rows: int
    exported_rows: int
    first_date: str | None = None
    last_date: str | None = None
    duplicate_dates: list[str] = field(default_factory=list)
    null_rows: list[str] = field(default_factory=list)
    invalid_price_rows: list[str] = field(default_factory=list)
    invalid_ohlc_rows: list[str] = field(default_factory=list)
    negative_rows: list[str] = field(default_factory=list)
    zero_volume_rows: list[str] = field(default_factory=list)
    amount_missing_rows: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return (
            self.exported_rows > 0
            and not self.duplicate_dates
            and not self.null_rows
            and not self.invalid_price_rows
            and not self.invalid_ohlc_rows
            and not self.negative_rows
        )

    def as_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["usable"] = self.usable
        payload["adjust"] = "none"
        payload["volume_unit"] = "hand"
        return payload


@dataclass(frozen=True)
class Tdx2dbDailyRow:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float | None


_REQUIRED_COLUMNS = frozenset(
    {"code", "date", "open", "high", "low", "close", "volume", "amount"}
)


def _normalize_code(code: str) -> str:
    normalized = code.strip().lower()
    if normalized.startswith(("sh", "sz")) and len(normalized) == 8:
        normalized = normalized[2:]
    if len(normalized) != 6 or not normalized.isdigit():
        raise Tdx2dbBridgeError("股票代码必须是 6 位数字，或 sh/sz 加 6 位数字。")
    return normalized


def _parse_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise Tdx2dbBridgeError(f"tdx2db 日期无法识别：{value!r}")


def _as_float(value: object, field_name: str) -> float:
    if value is None:
        raise Tdx2dbBridgeError(f"tdx2db 字段 {field_name} 为 NULL。")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise Tdx2dbBridgeError(
            f"tdx2db 字段 {field_name} 不是有效数字：{value!r}"
        ) from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise Tdx2dbBridgeError(f"tdx2db 字段 {field_name} 不是有限数字。")
    return number


def _connect_read_only(database: str | Path) -> sqlite3.Connection:
    path = Path(database).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"找不到 tdx2db SQLite 数据库：{path}")
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def inspect_database(database: str | Path) -> dict[str, object]:
    """Return schema and row counts without changing the database."""

    path = Path(database).expanduser().resolve()
    connection = _connect_read_only(path)
    try:
        tables = [
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        if "daily_data" not in tables:
            raise Tdx2dbBridgeError(
                "数据库中不存在 daily_data 表；请先运行 tdx2db daily --db-only。"
            )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(daily_data)")
        }
        missing = sorted(_REQUIRED_COLUMNS - columns)
        if missing:
            raise Tdx2dbBridgeError(
                "daily_data 缺少必需列：" + ", ".join(missing)
            )
        summary = connection.execute(
            "SELECT COUNT(*) AS rows, COUNT(DISTINCT code) AS codes, "
            "MIN(date) AS earliest, MAX(date) AS latest FROM daily_data"
        ).fetchone()
        return {
            "database": str(path),
            "tables": tables,
            "daily_data": {
                "rows": summary["rows"],
                "codes": summary["codes"],
                "earliest": summary["earliest"],
                "latest": summary["latest"],
            },
        }
    finally:
        connection.close()


def _query_rows(
    connection: sqlite3.Connection,
    code: str,
    start_date: str | None,
    end_date: str | None,
) -> list[sqlite3.Row]:
    clauses = ["code = ?"]
    parameters: list[object] = [code]
    if start_date:
        clauses.append("date >= ?")
        parameters.append(start_date)
    if end_date:
        clauses.append("date <= ?")
        parameters.append(end_date + " 23:59:59")
    sql = (
        "SELECT date, open, high, low, close, volume, amount "
        "FROM daily_data WHERE "
        + " AND ".join(clauses)
        + " ORDER BY date"
    )
    return list(connection.execute(sql, parameters))


def audit_rows(code: str, rows: Iterable[sqlite3.Row]) -> tuple[list[Tdx2dbDailyRow], Tdx2dbExportAudit]:
    """Validate rows without filling, sorting, or silently dropping values."""

    source_rows = list(rows)
    audit = Tdx2dbExportAudit(
        source="tdx2db SQLite daily_data",
        code=code,
        table_rows=len(source_rows),
        exported_rows=0,
    )
    parsed: list[Tdx2dbDailyRow] = []
    seen: set[date] = set()

    for row in source_rows:
        try:
            day = _parse_date(row["date"])
        except Tdx2dbBridgeError:
            audit.null_rows.append(str(row["date"]))
            continue
        label = day.isoformat()
        if day in seen:
            audit.duplicate_dates.append(label)
            continue
        seen.add(day)

        values: dict[str, float | None] = {}
        for name in ("open", "high", "low", "close", "volume", "amount"):
            raw = row[name]
            if raw is None:
                values[name] = None
                if name == "amount":
                    audit.amount_missing_rows.append(label)
                else:
                    audit.null_rows.append(label)
                continue
            try:
                values[name] = _as_float(raw, name)
            except Tdx2dbBridgeError:
                audit.null_rows.append(label)
                values[name] = None

        if any(values[name] is None for name in ("open", "high", "low", "close", "volume")):
            continue
        open_price = float(values["open"])
        high = float(values["high"])
        low = float(values["low"])
        close = float(values["close"])
        volume = float(values["volume"])
        amount = None if values["amount"] is None else float(values["amount"])

        if min(open_price, high, low, close) <= 0:
            audit.invalid_price_rows.append(label)
            continue
        if high < max(open_price, close, low) or low > min(open_price, close, high):
            audit.invalid_ohlc_rows.append(label)
            continue
        if volume < 0 or (amount is not None and amount < 0):
            audit.negative_rows.append(label)
            continue
        if volume == 0:
            audit.zero_volume_rows.append(label)

        parsed.append(
            Tdx2dbDailyRow(
                date=day,
                open=open_price,
                high=high,
                low=low,
                close=close,
                volume=volume,
                amount=amount,
            )
        )

    parsed.sort(key=lambda item: item.date)
    audit.exported_rows = len(parsed)
    if parsed:
        audit.first_date = parsed[0].date.isoformat()
        audit.last_date = parsed[-1].date.isoformat()
    if audit.zero_volume_rows:
        audit.warnings.append(
            "零成交量行已保留在导出 CSV；下游 ashare_analyzer 会将其列为停牌候选并剔除。"
        )
    if audit.amount_missing_rows:
        audit.warnings.append("部分成交额为 NULL；未用估算值填充。")
    if audit.table_rows != len(parsed):
        audit.warnings.append(
            f"数据库 {audit.table_rows} 行，严格校验后导出 {len(parsed)} 行；"
            "差异明细见审计字段，未静默补值。"
        )
    return parsed, audit


def export_daily_csv(
    database: str | Path,
    code: str,
    output_csv: str | Path,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    audit_json: str | Path | None = None,
) -> Tdx2dbExportAudit:
    """Export one stock's unadjusted daily bars to canonical UTF-8 CSV."""

    normalized_code = _normalize_code(code)
    for name, value in (("start_date", start_date), ("end_date", end_date)):
        if value:
            try:
                _parse_date(value)
            except Tdx2dbBridgeError as exc:
                raise Tdx2dbBridgeError(f"{name} 格式无效：{value!r}") from exc
    if start_date and end_date and start_date > end_date:
        raise Tdx2dbBridgeError("start_date 不能晚于 end_date。")

    connection = _connect_read_only(database)
    try:
        rows = _query_rows(connection, normalized_code, start_date, end_date)
    finally:
        connection.close()
    bars, audit = audit_rows(normalized_code, rows)
    if not bars:
        raise Tdx2dbBridgeError(
            f"tdx2db 中没有 {normalized_code} 在指定区间内的有效日线数据。"
        )

    output = Path(output_csv).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["日期", "开盘", "最高", "最低", "收盘", "成交量", "成交额"])
        for bar in bars:
            writer.writerow(
                [
                    bar.date.isoformat(),
                    f"{bar.open:.4f}".rstrip("0").rstrip("."),
                    f"{bar.high:.4f}".rstrip("0").rstrip("."),
                    f"{bar.low:.4f}".rstrip("0").rstrip("."),
                    f"{bar.close:.4f}".rstrip("0").rstrip("."),
                    f"{bar.volume:.4f}".rstrip("0").rstrip("."),
                    "" if bar.amount is None else f"{bar.amount:.4f}".rstrip("0").rstrip("."),
                ]
            )

    audit.source = str(Path(database).expanduser().resolve())
    if audit_json:
        audit_path = Path(audit_json).expanduser().resolve()
        audit_path.parent.mkdir(parents=True, exist_ok=True)
        audit_path.write_text(
            json.dumps(audit.as_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return audit
