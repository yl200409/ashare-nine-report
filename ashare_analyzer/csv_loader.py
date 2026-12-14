"""Read and validate daily OHLCV CSV files without third-party packages."""

from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

from .models import Bar, DataQualityReport


class CsvFormatError(ValueError):
    """Raised when a CSV cannot be interpreted as daily OHLCV data."""


COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("日期", "date", "交易日期", "时间"),
    "open": ("开盘", "open", "开盘价"),
    "high": ("最高", "high", "最高价"),
    "low": ("最低", "low", "最低价"),
    "close": ("收盘", "close", "收盘价"),
    "volume": (
        "成交量",
        "volume",
        "vol",
        "成交量(手)",
        "成交量（手）",
        "成交量(股)",
        "成交量（股）",
    ),
    "amount": ("成交额", "amount", "turnover", "成交金额"),
}

TDX_LAYOUT = ("date", "open", "high", "low", "close", "volume")
OCHL_LAYOUT = ("date", "open", "close", "high", "low", "volume")

REQUIRED_FIELDS = ("date", "open", "high", "low", "close", "volume")

OLE_XLS_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")
ZIP_XLSX_SIGNATURE = b"PK\x03\x04"

DATA_CONTRACT_VERSION = "1.0"
VALID_ADJUSTMENTS = {"unknown", "qfq", "hfq", "none"}
VALID_VOLUME_UNITS = {"auto", "unknown", "hand", "share"}


def _decode_text(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16"), "utf-16"

    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise CsvFormatError("CSV 编码无法识别，请另存为 UTF-8 或 GB18030。")


def _normalize_header(value: str) -> str:
    return re.sub(r"[\s_\-()（）]", "", value.strip().lower())


def _field_for_header(header: str) -> str | None:
    normalized = _normalize_header(header)
    for canonical, aliases in COLUMN_ALIASES.items():
        if normalized in {_normalize_header(alias) for alias in aliases}:
            return canonical
    return None


def _parse_number(value: str, field: str, row_number: int) -> float:
    text = value.strip().replace(",", "").replace("，", "")
    if text.endswith("%"):
        raise CsvFormatError(f"第 {row_number} 行 {field} 不应包含百分号。")
    try:
        number = float(text)
    except ValueError as exc:
        raise CsvFormatError(f"第 {row_number} 行 {field} 不是有效数字：{value!r}") from exc
    if not math.isfinite(number):
        raise CsvFormatError(f"第 {row_number} 行 {field} 不是有限数字。")
    return number


def _parse_date(value: str, row_number: int) -> date:
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise CsvFormatError(f"第 {row_number} 行日期无法识别：{value!r}")


def _parse_intraday_datetime(value: str, row_number: int) -> datetime:
    text = value.strip()
    for fmt in (
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y.%m.%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y%m%d %H%M",
        "%Y%m%d %H:%M",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    raise CsvFormatError(
        f"第 {row_number} 行分钟时间无法识别：{value!r}；"
        "分钟 CSV 必须包含日期和时间。"
    )


def _header_mapping(
    header: Sequence[str], layout: str, row_number: int
) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for index, name in enumerate(header):
        field = _field_for_header(name)
        if field and field not in mapping:
            mapping[field] = index

    if all(field in mapping for field in REQUIRED_FIELDS):
        return mapping

    normalized_layout = layout.lower()
    if normalized_layout == "tdx":
        order = TDX_LAYOUT
    elif normalized_layout == "ochl":
        order = OCHL_LAYOUT
    else:
        raise CsvFormatError(f"未知 layout：{layout}，可用值为 tdx 或 ochl。")

    if len(header) < len(order):
        raise CsvFormatError(f"第 {row_number} 行列数不足，至少需要 6 列。")
    return {field: index for index, field in enumerate(order)}


def _looks_like_numeric_cell(value: str) -> bool:
    try:
        float(value.strip().replace(",", ""))
    except ValueError:
        return False
    return True


def _looks_like_date_cell(value: str) -> bool:
    try:
        _parse_date(value, 1)
    except CsvFormatError:
        return False
    return True


def _looks_like_datetime_cell(value: str) -> bool:
    try:
        _parse_intraday_datetime(value, 1)
    except CsvFormatError:
        return False
    return True


def _reject_binary_spreadsheet(raw: bytes, file_path: Path) -> None:
    if raw.startswith(OLE_XLS_SIGNATURE):
        raise CsvFormatError(
            f"{file_path.name} 是真正的 Excel 二进制工作簿，当前版本不能直接读取。"
            "请在 Excel/WPS 中另存为“CSV UTF-8（逗号分隔）”后再试。"
        )
    if raw.startswith(ZIP_XLSX_SIGNATURE):
        raise CsvFormatError(
            f"{file_path.name} 是 .xlsx 工作簿，当前版本不能直接读取。"
            "请在 Excel/WPS 中另存为“CSV UTF-8（逗号分隔）”后再试。"
        )


def _detect_delimiter(text: str) -> str:
    """Choose the delimiter used by a text export, with Tab taking priority."""

    sample_lines = [line for line in text.splitlines() if line.strip()][:30]
    sample = "\n".join(sample_lines)
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except csv.Error:
        counts = {
            delimiter: sum(line.count(delimiter) for line in sample_lines)
            for delimiter in (",", "\t", ";", "|")
        }
        delimiter, count = max(counts.items(), key=lambda item: item[1])
        return delimiter if count else ","


def _delimiter_label(delimiter: str) -> str:
    return "tab" if delimiter == "\t" else delimiter


def _header_score(row: Sequence[str]) -> int:
    fields = {field for field in (_field_for_header(cell) for cell in row) if field}
    if "date" not in fields:
        return 0
    return len(fields)


def _clean_rows(text: str, delimiter: str) -> list[tuple[int, list[str]]]:
    """Return non-empty, non-comment rows while preserving source line numbers."""

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[tuple[int, list[str]]] = []
    for line_number, row in enumerate(reader, start=1):
        if not row or all(not cell.strip() for cell in row):
            continue
        if row[0].lstrip().startswith("#"):
            # TDX commonly appends "#数据来源:通达信" after the last bar.
            continue
        rows.append((line_number, [cell.strip() for cell in row]))
    if not rows:
        raise CsvFormatError("CSV 没有数据行。")
    return rows


def _rows_from_text(
    text: str, delimiter: str, *, intraday: bool = False
) -> tuple[list[str], list[tuple[int, list[str]]]]:
    rows = _clean_rows(text, delimiter)

    # TDX text exports often put a stock title above the real header.  Search
    # a bounded preamble rather than treating the title as column names.
    for index, (_, row) in enumerate(rows[:20]):
        if _header_score(row) >= 4:
            return row, rows[index + 1 :]

    _, first = rows[0]
    if _looks_like_date_cell(first[0]) or (
        intraday and _looks_like_datetime_cell(first[0])
    ):
        # A headerless TDX export needs a synthetic header.  The first data
        # row must not be consumed as the header.
        return [f"__column_{index}" for index in range(len(first))], rows
    raise CsvFormatError(
        "在前 20 行中没有找到行情表头。至少需要包含日期、开盘、最高、最低、"
        "收盘、成交量；若文件没有表头，第一行应从日期开始。"
    )


def _volume_unit_from_header(header: Sequence[str], mapping: dict[str, int]) -> str:
    index = mapping.get("volume")
    if index is None or index >= len(header):
        return "unknown"
    normalized = _normalize_header(header[index])
    if normalized.endswith("手"):
        return "hand"
    if normalized.endswith("股"):
        return "share"
    return "unknown"


def _resolve_volume_unit(requested: str, header_unit: str) -> str:
    normalized = requested.strip().lower()
    if normalized not in VALID_VOLUME_UNITS:
        raise CsvFormatError(
            "成交量单位必须为 auto、hand 或 share（也接受 unknown）。"
        )
    if normalized == "auto":
        return header_unit
    if normalized == "unknown":
        return "unknown"
    if header_unit != "unknown" and header_unit != normalized:
        raise CsvFormatError(
            f"成交量单位冲突：命令行声明 {normalized}，表头声明 {header_unit}。"
        )
    return normalized


def _parse_open_flag(value: str, row_number: int) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "是", "交易日", "开市"}:
        return True
    if normalized in {"0", "false", "no", "n", "否", "非交易日", "休市"}:
        return False
    raise CsvFormatError(
        f"交易日历第 {row_number} 行“是否交易日”无法识别：{value!r}"
    )


def load_trading_calendar(path: str | Path) -> dict[date, bool]:
    """Load an explicit daily calendar: date -> whether the exchange is open."""

    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"找不到交易日历：{file_path}")

    raw = file_path.read_bytes()
    _reject_binary_spreadsheet(raw, file_path)
    text, _ = _decode_text(raw)
    delimiter = _detect_delimiter(text)
    rows = _clean_rows(text, delimiter)
    date_aliases = {_normalize_header(value) for value in ("日期", "交易日期", "date")}
    open_aliases = {
        _normalize_header(value)
        for value in ("是否交易日", "交易日", "is_open", "isopen", "open")
    }
    header_index: int | None = None
    date_index: int | None = None
    open_index: int | None = None
    for index, (_, row) in enumerate(rows[:20]):
        normalized = [_normalize_header(cell) for cell in row]
        found_date = next(
            (position for position, cell in enumerate(normalized) if cell in date_aliases),
            None,
        )
        found_open = next(
            (position for position, cell in enumerate(normalized) if cell in open_aliases),
            None,
        )
        if found_date is not None and found_open is not None:
            header_index = index
            date_index = found_date
            open_index = found_open
            break
    if header_index is None or date_index is None or open_index is None:
        raise CsvFormatError("交易日历必须包含“日期”和“是否交易日”两列。")

    calendar: dict[date, bool] = {}
    for row_number, row in rows[header_index + 1 :]:
        if max(date_index, open_index) >= len(row):
            raise CsvFormatError(f"交易日历第 {row_number} 行列数不足。")
        day = _parse_date(row[date_index], row_number)
        if day in calendar:
            raise CsvFormatError(f"交易日历存在重复日期：{day.isoformat()}")
        calendar[day] = _parse_open_flag(row[open_index], row_number)

    if not calendar:
        raise CsvFormatError("交易日历没有有效数据。")
    return calendar


def _calendar_is_complete(
    calendar: dict[date, bool], start: date, end: date
) -> bool:
    current = start
    while current <= end:
        if current not in calendar:
            return False
        current += timedelta(days=1)
    return True


def _read_bar(
    row: Sequence[str],
    mapping: dict[str, int],
    row_number: int,
    layout: str,
) -> Bar:
    def value(field: str) -> str:
        index = mapping[field]
        if index >= len(row):
            raise CsvFormatError(f"第 {row_number} 行缺少 {field} 列。")
        text = row[index]
        if text == "":
            raise CsvFormatError(f"第 {row_number} 行 {field} 为空。")
        return text

    parsed_date = _parse_date(value("date"), row_number)
    open_price = _parse_number(value("open"), "开盘", row_number)
    high = _parse_number(value("high"), "最高", row_number)
    low = _parse_number(value("low"), "最低", row_number)
    close = _parse_number(value("close"), "收盘", row_number)
    volume = _parse_number(value("volume"), "成交量", row_number)
    amount = None
    if "amount" in mapping and mapping["amount"] < len(row) and row[mapping["amount"]]:
        amount = _parse_number(row[mapping["amount"]], "成交额", row_number)

    if min(open_price, high, low, close) <= 0:
        raise CsvFormatError(f"第 {row_number} 行存在非正价格。")
    if volume < 0:
        raise CsvFormatError(f"第 {row_number} 行成交量为负。")
    if amount is not None and amount < 0:
        raise CsvFormatError(f"第 {row_number} 行成交额为负。")
    if high < max(open_price, close, low):
        raise CsvFormatError(f"第 {row_number} 行最高价低于开盘价、收盘价或最低价。")
    if low > min(open_price, close, high):
        raise CsvFormatError(f"第 {row_number} 行最低价高于开盘价、收盘价或最高价。")

    return Bar(
        date=parsed_date,
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=volume,
        amount=amount,
    )


def _read_intraday_bar(
    row: Sequence[str],
    mapping: dict[str, int],
    row_number: int,
) -> Bar:
    def value(field: str) -> str:
        index = mapping[field]
        if index >= len(row):
            raise CsvFormatError(f"第 {row_number} 行缺少 {field} 列。")
        text = row[index]
        if text == "":
            raise CsvFormatError(f"第 {row_number} 行 {field} 为空。")
        return text

    parsed_date = _parse_intraday_datetime(value("date"), row_number)
    open_price = _parse_number(value("open"), "开盘", row_number)
    high = _parse_number(value("high"), "最高", row_number)
    low = _parse_number(value("low"), "最低", row_number)
    close = _parse_number(value("close"), "收盘", row_number)
    volume = _parse_number(value("volume"), "成交量", row_number)
    amount = None
    if "amount" in mapping and mapping["amount"] < len(row) and row[mapping["amount"]]:
        amount = _parse_number(row[mapping["amount"]], "成交额", row_number)

    if min(open_price, high, low, close) <= 0:
        raise CsvFormatError(f"第 {row_number} 行存在非正价格。")
    if volume < 0:
        raise CsvFormatError(f"第 {row_number} 行成交量为负。")
    if amount is not None and amount < 0:
        raise CsvFormatError(f"第 {row_number} 行成交额为负。")
    if high < max(open_price, close, low):
        raise CsvFormatError(f"第 {row_number} 行最高价低于开盘价、收盘价或最低价。")
    if low > min(open_price, close, high):
        raise CsvFormatError(f"第 {row_number} 行最低价高于开盘价、收盘价或最高价。")

    return Bar(
        date=parsed_date,
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=volume,
        amount=amount,
    )


def _expected_weekdays(start: date, end: date) -> Iterable[date]:
    current = start
    while current <= end:
        if current.weekday() < 5:
            yield current
        current += timedelta(days=1)


def _price_jump_threshold(previous: Bar, current: Bar) -> float:
    # Main-board daily limit is 10%, growth-board 20%, ST 5%.
    # A 25% threshold catches obvious bad ticks without flagging normal limits.
    del previous
    del current
    return 0.25


def read_csv(
    path: str | Path,
    layout: str = "tdx",
    strict: bool = False,
    min_rows: int = 1,
    *,
    calendar_path: str | Path | None = None,
    volume_unit: str = "auto",
    adjust: str = "unknown",
) -> tuple[list[Bar], DataQualityReport]:
    """Read a daily OHLCV CSV and return validated bars plus a quality report.

    Input rows must be strictly date-ascending. Duplicate dates are blocking
    errors even in non-strict mode because silently selecting one row would
    change indicator values without an auditable rule.
    """

    file_path = Path(path)
    normalized_adjust = adjust.strip().lower()
    if normalized_adjust not in VALID_ADJUSTMENTS:
        raise CsvFormatError("复权方式必须为 qfq、hfq、none 或 unknown。")
    if volume_unit.strip().lower() not in VALID_VOLUME_UNITS:
        raise CsvFormatError("成交量单位必须为 auto、hand、share 或 unknown。")

    report = DataQualityReport(
        source=str(file_path),
        layout=layout,
        adjust=normalized_adjust,
    )
    if not file_path.exists():
        raise FileNotFoundError(f"找不到 CSV：{file_path}")
    if layout.lower() not in {"tdx", "ochl"}:
        raise CsvFormatError("layout 必须是 tdx 或 ochl。")

    raw = file_path.read_bytes()
    _reject_binary_spreadsheet(raw, file_path)
    text, encoding = _decode_text(raw)
    delimiter = _detect_delimiter(text)
    header, data_rows = _rows_from_text(text, delimiter)
    if not data_rows:
        raise CsvFormatError("CSV 没有行情数据。")

    report.encoding = encoding
    report.delimiter = _delimiter_label(delimiter)
    mapping = _header_mapping(header, layout, 1)
    report.volume_unit = _resolve_volume_unit(
        volume_unit, _volume_unit_from_header(header, mapping)
    )
    if report.volume_unit == "unknown":
        report.add(
            "warning",
            "volume_unit_unknown",
            "成交量单位未声明：请确认原始导出单位并在命令行用 --volume-unit 标注。",
        )

    parsed: list[Bar] = []
    seen_dates: dict[date, int] = {}
    previous_input_date: date | None = None
    report.total_rows = len(data_rows)

    for row_number, row in data_rows:
        try:
            bar = _read_bar(row, mapping, row_number, layout)
        except CsvFormatError as exc:
            report.add("error", "invalid_row", str(exc), row=row_number)
            if strict:
                raise
            continue

        if bar.date in seen_dates:
            first_row = seen_dates[bar.date]
            raise CsvFormatError(
                f"重复日期：{bar.date.isoformat()} 在第 {row_number} 行再次出现，"
                f"首次出现在第 {first_row} 行。"
            )

        if previous_input_date is not None and bar.date < previous_input_date:
            raise CsvFormatError(
                f"日期必须严格递增：第 {row_number} 行 {bar.date.isoformat()} "
                f"早于上一行 {previous_input_date.isoformat()}。"
            )

        seen_dates[bar.date] = row_number
        previous_input_date = bar.date
        if bar.volume == 0:
            report.suspended_rows.append(bar.date.isoformat())
            report.add(
                "warning",
                "zero_volume",
                "成交量为 0，可能是停牌或导出缺口；该 K 线不参与指标和信号计算。",
                row=row_number,
                date_value=bar.date.isoformat(),
            )
        else:
            parsed.append(bar)

    report.valid_rows = len(parsed)
    if parsed:
        report.first_date = parsed[0].date
        report.last_date = parsed[-1].date
        actual = {bar.date for bar in parsed}
        if calendar_path is not None:
            calendar = load_trading_calendar(calendar_path)
            report.calendar_verified = _calendar_is_complete(
                calendar, report.first_date, report.last_date
            )
            if not report.calendar_verified:
                report.add(
                    "warning",
                    "calendar_incomplete",
                    "交易日历未完整覆盖行情区间，不能据此确认停牌。",
                )

            current = report.first_date
            while current <= report.last_date:
                if current not in actual:
                    is_open = calendar.get(current)
                    if is_open is True:
                        report.missing_trading_days.append(current.isoformat())
                    elif is_open is False:
                        report.calendar_closed_days.append(current.isoformat())
                current += timedelta(days=1)

            if report.missing_trading_days:
                report.suspension_candidates.extend(report.missing_trading_days)
                report.add(
                    "warning",
                    "missing_trading_days",
                    "交易日历显示以下交易日没有行情，列为停牌或导出缺口候选："
                    + "、".join(report.missing_trading_days),
                )
        else:
            expected = set(_expected_weekdays(report.first_date, report.last_date))
            report.missing_weekdays = [
                item.isoformat() for item in sorted(expected - actual)
            ]
            if report.missing_weekdays:
                report.add(
                    "warning",
                    "missing_weekdays",
                    "存在未出现的周一至周五日期；可能来自节假日、停牌或导出缺行，"
                    "需用交易日历或原始行情复核。",
                )

    previous: Bar | None = None
    for bar in parsed:
        if previous is not None:
            change = abs(bar.close / previous.close - 1.0)
            if change > _price_jump_threshold(previous, bar):
                report.add(
                    "warning",
                    "large_price_jump",
                    f"收盘价相对上一有效行变动 {change:.1%}，请检查复权或拆股处理。",
                    date_value=bar.date.isoformat(),
                )
        previous = bar

    if report.valid_rows < min_rows:
        report.add(
            "error",
            "insufficient_rows",
            f"有效行情仅 {report.valid_rows} 行，少于要求的 {min_rows} 行。",
        )

    return parsed, report


def read_intraday_csv(
    path: str | Path,
    layout: str = "tdx",
    strict: bool = False,
    min_rows: int = 1,
    *,
    volume_unit: str = "auto",
    adjust: str = "unknown",
) -> tuple[list[Bar], DataQualityReport]:
    """Read a timestamped intraday CSV without daily-calendar assumptions.

    The returned ``Bar.date`` values are ``datetime`` objects.  The reader
    preserves the source order and rejects duplicate timestamps.  Session
    completeness is checked separately by the timeframe aggregators.
    """

    file_path = Path(path)
    normalized_adjust = adjust.strip().lower()
    if normalized_adjust not in VALID_ADJUSTMENTS:
        raise CsvFormatError("复权方式必须为 qfq、hfq、none 或 unknown。")
    if volume_unit.strip().lower() not in VALID_VOLUME_UNITS:
        raise CsvFormatError("成交量单位必须为 auto、hand、share 或 unknown。")

    report = DataQualityReport(
        source=str(file_path),
        layout=layout,
        adjust=normalized_adjust,
    )
    if not file_path.exists():
        raise FileNotFoundError(f"找不到 CSV：{file_path}")
    if layout.lower() not in {"tdx", "ochl"}:
        raise CsvFormatError("layout 必须是 tdx 或 ochl。")

    raw = file_path.read_bytes()
    _reject_binary_spreadsheet(raw, file_path)
    text, encoding = _decode_text(raw)
    delimiter = _detect_delimiter(text)
    header, data_rows = _rows_from_text(text, delimiter, intraday=True)
    if not data_rows:
        raise CsvFormatError("CSV 没有分钟行情数据。")

    report.encoding = encoding
    report.delimiter = _delimiter_label(delimiter)
    mapping = _header_mapping(header, layout, 1)
    report.volume_unit = _resolve_volume_unit(
        volume_unit, _volume_unit_from_header(header, mapping)
    )
    if report.volume_unit == "unknown":
        report.add(
            "warning",
            "volume_unit_unknown",
            "成交量单位未声明：请确认原始导出单位并在命令行用 --volume-unit 标注。",
        )

    parsed: list[Bar] = []
    seen_timestamps: dict[datetime, int] = {}
    previous_input: datetime | None = None
    report.total_rows = len(data_rows)

    for row_number, row in data_rows:
        try:
            bar = _read_intraday_bar(row, mapping, row_number)
        except CsvFormatError as exc:
            report.add("error", "invalid_row", str(exc), row=row_number)
            if strict:
                raise
            continue

        moment = bar.date
        if not isinstance(moment, datetime):
            raise CsvFormatError("分钟行情解析结果不是 datetime。")
        if moment in seen_timestamps:
            first_row = seen_timestamps[moment]
            raise CsvFormatError(
                f"重复分钟时间：{moment.isoformat()} 在第 {row_number} 行再次出现，"
                f"首次出现在第 {first_row} 行。"
            )
        if previous_input is not None and moment < previous_input:
            raise CsvFormatError(
                f"分钟时间必须严格递增：第 {row_number} 行 "
                f"{moment.isoformat()} 早于上一行 {previous_input.isoformat()}。"
            )

        seen_timestamps[moment] = row_number
        previous_input = moment
        if bar.volume == 0:
            report.suspended_rows.append(moment.isoformat())
            report.add(
                "warning",
                "zero_volume",
                "成交量为 0，可能是停牌或导出缺口；该 K 线不参与指标和信号计算。",
                row=row_number,
                date_value=moment.isoformat(),
            )
        else:
            parsed.append(bar)

    report.valid_rows = len(parsed)
    if parsed:
        report.first_date = parsed[0].date
        report.last_date = parsed[-1].date

    if report.valid_rows < min_rows:
        report.add(
            "error",
            "insufficient_rows",
            f"有效分钟行情仅 {report.valid_rows} 行，少于要求的 {min_rows} 行。",
        )
    return parsed, report


def build_quality_summary(
    report: DataQualityReport, bars: Sequence[Bar]
) -> dict[str, object]:
    """Build a deterministic, JSON-serializable quality artifact."""

    latest = bars[-1].date.isoformat() if bars else None
    summary = report.as_dict()
    summary.update(
        {
            "data_contract_version": DATA_CONTRACT_VERSION,
            "latest_date": latest,
            "bar_count": len(bars),
            "price_fields": ["open", "high", "low", "close"],
            "price_adjustment": report.adjust,
        }
    )
    return summary


def write_clean_csv(bars: Sequence[Bar], path: str | Path) -> None:
    """Write canonical UTF-8 CSV for reproducible downstream runs."""

    output = Path(path)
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
