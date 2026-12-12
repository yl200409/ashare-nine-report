"""Eastmoney fund-flow adapter backed by the optional efinance package.

The adapter deliberately does not merge fund-flow values into K-line bars.
It keeps the source and validation state explicit so downstream reports can
distinguish verified Eastmoney four-level flow from missing data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Sequence


SOURCE = "efinance"
DATA_SOURCE = "东方财富"

COL_DATE = "日期"
COL_CLOSE = "收盘价"
COL_CHANGE_PCT = "涨跌幅"
COL_MAIN = "主力净流入"
COL_SUPER_LARGE = "超大单净流入"
COL_LARGE = "大单净流入"
COL_MEDIUM = "中单净流入"
COL_SMALL = "小单净流入"
COL_MAIN_PCT = "主力净流入占比"

REQUIRED_COLUMNS = (
    COL_DATE,
    COL_MAIN,
    COL_SUPER_LARGE,
    COL_LARGE,
    COL_MEDIUM,
    COL_SMALL,
)

TOLERANCE = 0.01


class FundFlowError(Exception):
    """Base class for fund-flow adapter failures."""


class EfinanceUnavailableError(FundFlowError):
    """Raised when efinance or its runtime dependency is unavailable."""


class FundFlowDataError(FundFlowError):
    """Raised when source data cannot be normalized or fails validation."""


@dataclass(frozen=True)
class FundFlowRow:
    trade_date: date
    close: float | None
    change_pct: float | None
    main_net: float
    super_large_net: float
    large_net: float
    medium_net: float
    small_net: float
    main_net_pct: float | None

    @property
    def main_net_check(self) -> float:
        return self.super_large_net + self.large_net

    @property
    def four_level_sum(self) -> float:
        return (
            self.super_large_net
            + self.large_net
            + self.medium_net
            + self.small_net
        )

    @property
    def is_consistent(self) -> bool:
        return (
            abs(self.main_net - self.main_net_check) <= TOLERANCE
            and abs(self.four_level_sum) <= TOLERANCE
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date.isoformat(),
            "close": self.close,
            "change_pct": self.change_pct,
            "main_net": self.main_net,
            "super_large_net": self.super_large_net,
            "large_net": self.large_net,
            "medium_net": self.medium_net,
            "small_net": self.small_net,
            "main_net_pct": self.main_net_pct,
            "main_net_check": self.main_net_check,
            "four_level_sum": self.four_level_sum,
            "is_consistent": self.is_consistent,
        }


@dataclass(frozen=True)
class FundFlowResult:
    code: str
    source: str
    data_source: str
    fetched_at: datetime
    rows: tuple[FundFlowRow, ...]
    validation_status: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "source": self.source,
            "data_source": self.data_source,
            "fetched_at": self.fetched_at.isoformat(timespec="seconds"),
            "validation_status": self.validation_status,
            "rows": [row.as_dict() for row in self.rows],
        }


def _as_float(value: Any, field: str) -> float:
    if value is None or value == "":
        raise FundFlowDataError(f"{field} 缺失，不能估算或填零。")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise FundFlowDataError(f"{field} 不是有效数字：{value!r}") from exc
    if result != result or result in (float("inf"), float("-inf")):
        raise FundFlowDataError(f"{field} 不是有限数字：{value!r}")
    return result


def _as_optional_float(value: Any, field: str) -> float | None:
    if value is None or value == "":
        return None
    return _as_float(value, field)


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        raise FundFlowDataError("日期缺失，不能生成资金流记录。")
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise FundFlowDataError(f"日期无法解析：{value!r}")


def _records(frame: Any) -> list[Mapping[str, Any]]:
    """Convert a DataFrame or an iterable of mappings to plain records."""
    if frame is None:
        raise FundFlowDataError("efinance 返回空结果。")
    if hasattr(frame, "to_dict"):
        try:
            values = frame.to_dict(orient="records")
        except TypeError as exc:
            raise FundFlowDataError("efinance 返回值不是可识别的表格。") from exc
        if not isinstance(values, list):
            raise FundFlowDataError("efinance 返回值不是可识别的表格。")
        return values
    if isinstance(frame, (str, bytes, Mapping)):
        raise FundFlowDataError("efinance 返回值不是可识别的表格。")
    try:
        values = list(frame)
    except TypeError as exc:
        raise FundFlowDataError("efinance 返回值不是可识别的表格。") from exc
    if not all(isinstance(row, Mapping) for row in values):
        raise FundFlowDataError("efinance 返回值不是可识别的表格。")
    return values


def _check_columns(records: Sequence[Mapping[str, Any]]) -> None:
    if not records:
        raise FundFlowDataError("efinance 未返回资金流记录。")
    columns = set(records[0])
    missing = [column for column in REQUIRED_COLUMNS if column not in columns]
    if missing:
        raise FundFlowDataError(
            "efinance 返回字段缺少：" + "、".join(missing)
            + "；不按近似字段替代。"
        )


def _parse_record(record: Mapping[str, Any], row_number: int) -> FundFlowRow:
    try:
        trade_date = _as_date(record[COL_DATE])
        main_net = _as_float(record[COL_MAIN], COL_MAIN)
        super_large_net = _as_float(
            record[COL_SUPER_LARGE], COL_SUPER_LARGE
        )
        large_net = _as_float(record[COL_LARGE], COL_LARGE)
        medium_net = _as_float(record[COL_MEDIUM], COL_MEDIUM)
        small_net = _as_float(record[COL_SMALL], COL_SMALL)
        close = _as_optional_float(record.get(COL_CLOSE), COL_CLOSE)
        change_pct = _as_optional_float(
            record.get(COL_CHANGE_PCT), COL_CHANGE_PCT
        )
        main_net_pct = _as_optional_float(
            record.get(COL_MAIN_PCT), COL_MAIN_PCT
        )
    except FundFlowDataError as exc:
        raise FundFlowDataError(f"第 {row_number} 条资金流：{exc}") from exc
    return FundFlowRow(
        trade_date=trade_date,
        close=close,
        change_pct=change_pct,
        main_net=main_net,
        super_large_net=super_large_net,
        large_net=large_net,
        medium_net=medium_net,
        small_net=small_net,
        main_net_pct=main_net_pct,
    )


def validate_fund_flow_rows(
    frame: Any,
    source: str = SOURCE,
) -> tuple[FundFlowRow, ...]:
    """Normalize and validate Eastmoney four-level fund-flow rows.

    Every row must satisfy:
      main_net == super_large_net + large_net
      super_large_net + large_net + medium_net + small_net == 0

    Any inconsistency raises instead of silently repairing values.
    """
    records = _records(frame)
    _check_columns(records)
    rows: list[FundFlowRow] = []
    for index, record in enumerate(records, start=1):
        row = _parse_record(record, index)
        if abs(row.main_net - row.main_net_check) > TOLERANCE:
            raise FundFlowDataError(
                f"第 {index} 条资金流主力净额不成立："
                f"主力 {row.main_net:.2f} != "
                f"超大单 + 大单 {row.main_net_check:.2f}（{source}）。"
            )
        if abs(row.four_level_sum) > TOLERANCE:
            raise FundFlowDataError(
                f"第 {index} 条资金流四档合计不为零："
                f"{row.four_level_sum:.2f}（{source}）。"
            )
        rows.append(row)
    rows.sort(key=lambda row: row.trade_date)
    return tuple(rows)


def _load_history_bill(code: str) -> Any:
    """Load raw history bill rows from efinance.

    Imported lazily so the core package remains usable without pandas or
    network dependencies.
    """
    try:
        import efinance as ef
    except ImportError as exc:
        raise EfinanceUnavailableError(
            "未安装 efinance。请先运行 `pip install efinance`；"
            "安装后仍需联网访问东方财富公开接口。"
        ) from exc
    try:
        return ef.stock.get_history_bill(code)
    except Exception as exc:
        raise FundFlowDataError(
            f"efinance 获取 {code} 资金流失败：{exc}；"
            "本次东方财富四档资金流未完成核验。"
        ) from exc


def fetch_fund_flow(
    code: str,
    days: int = 5,
    *,
    loader: Any | None = None,
) -> FundFlowResult:
    """Fetch and validate the latest ``days`` Eastmoney flow rows.

    ``loader`` is injectable for offline tests. The default loader imports
    efinance lazily. No fallback source is substituted automatically.
    """
    normalized_code = str(code).strip()
    if not normalized_code:
        raise ValueError("股票代码不能为空。")
    if days <= 0:
        raise ValueError("days 必须为正整数。")
    load = loader or _load_history_bill
    frame = load(normalized_code)
    rows = validate_fund_flow_rows(frame, source=SOURCE)
    selected = rows[-days:]
    if not selected:
        raise FundFlowDataError("efinance 未返回可用资金流记录。")
    return FundFlowResult(
        code=normalized_code,
        source=SOURCE,
        data_source=DATA_SOURCE,
        fetched_at=datetime.now(),
        rows=selected,
        validation_status="已核验：主力净额=超大单+大单；四档合计=0",
    )


def format_fund_flow_table(result: FundFlowResult) -> str:
    """Render a compact Chinese table for reports or CLI output."""
    lines = [
        f"代码：{result.code}；数据源：{result.data_source}（{result.source}）",
        f"抓取时间：{result.fetched_at.isoformat(timespec='seconds')}",
        f"核验状态：{result.validation_status}",
        "",
        "| 日期 | 收盘 | 涨跌幅 | 主力净额 | 超大单 | 大单 | 中单 | 小单 | 主力占比 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result.rows:
        lines.append(
            "| "
            + " | ".join(
                (
                    row.trade_date.isoformat(),
                    _fmt(row.close),
                    _fmt_pct(row.change_pct),
                    f"{row.main_net:.2f}",
                    f"{row.super_large_net:.2f}",
                    f"{row.large_net:.2f}",
                    f"{row.medium_net:.2f}",
                    f"{row.small_net:.2f}",
                    _fmt_pct(row.main_net_pct),
                )
            )
            + " |"
        )
    total = sum(row.main_net for row in result.rows)
    positive = sum(1 for row in result.rows if row.main_net > 0)
    lines.extend(
        (
            "",
            f"区间主力净额合计：{total:.2f}；净流入天数：{positive}/{len(result.rows)}。",
            "单位沿用 efinance 返回口径；不得把通达信 OHLCV 反推为主力四档。",
        )
    )
    return "\n".join(lines)


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _fmt_pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}%"
