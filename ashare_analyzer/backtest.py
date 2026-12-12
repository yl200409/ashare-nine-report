"""Long-only daily backtest with explicit execution and data assumptions."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from statistics import mean
from typing import Sequence

from .indicators import calculate_indicators, channel_state
from .models import Bar


@dataclass(frozen=True)
class BacktestConfig:
    initial_cash: float = 100_000.0
    commission_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005
    slippage_rate: float = 0.0005
    max_position_pct: float = 0.30
    board: str = "main"
    lot_size: int = 100
    warmup_bars: int = 90
    stop_loss_pct: float = 0.03
    t_plus_one: bool = True


@dataclass
class Trade:
    entry_date: date
    exit_date: date | None
    entry_price: float
    exit_price: float | None
    shares: int
    entry_cost: float
    exit_proceeds: float | None
    pnl: float | None
    return_pct: float | None
    exit_reason: str
    holding_days: int


@dataclass
class BacktestResult:
    config: BacktestConfig
    start_date: date
    end_date: date
    initial_cash: float
    final_equity: float
    total_return_pct: float
    annualized_return_pct: float | None
    max_drawdown_pct: float
    win_rate_pct: float
    profit_loss_ratio: float | None
    trade_count: int
    completed_trades: int
    skipped_orders: int
    skipped_reasons: dict[str, int] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    equity_curve: list[tuple[date, float]] = field(default_factory=list)
    exposure_ratio: float = 0.0
    warnings: list[str] = field(default_factory=list)
    lookahead_check: bool = False
    t_plus_one_verified: bool = False
    universe_verified: bool = False
    universe_source: str = "未提供时点股票池"
    survivorship_bias_disclosure: str = ""


@dataclass(frozen=True)
class PointInTimeUniverse:
    """Point-in-time membership snapshots for survivorship-aware backtests."""

    snapshots: dict[date, dict[str, bool]]
    source: str = ""

    def is_included(self, as_of: date, code: str) -> bool:
        eligible = [day for day in self.snapshots if day <= as_of]
        if not eligible:
            return False
        return self.snapshots[max(eligible)].get(code, False)

    def snapshot_date(self, as_of: date) -> date | None:
        eligible = [day for day in self.snapshots if day <= as_of]
        return max(eligible) if eligible else None


def _decode_universe_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("时点股票池编码无法识别，请另存为 UTF-8 或 GB18030。")


def _parse_yes_no(value: str, row: int) -> bool:
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "是", "纳入"}:
        return True
    if normalized in {"0", "false", "no", "n", "否", "不纳入"}:
        return False
    raise ValueError(f"时点股票池第 {row} 行“是否纳入”无法识别：{value!r}")


def _parse_iso_date(value: str, row: int) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"时点股票池第 {row} 行日期无法识别：{value!r}") from exc


def load_point_in_time_universe(path: str | Path) -> PointInTimeUniverse:
    """Load `时点日期,代码,是否纳入` snapshots without future leakage.

    A date's membership is the latest snapshot at or before that date.  Dates
    before the first snapshot are treated as unverified/non-members.
    """

    source = Path(path)
    text = _decode_universe_text(source.read_bytes())
    sample_lines = [line for line in text.splitlines() if line.strip()][:20]
    delimiter = ","
    if sample_lines:
        counts = {
            candidate: sum(line.count(candidate) for line in sample_lines)
            for candidate in (",", "\t", ";", "|")
        }
        delimiter = max(counts, key=counts.get)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    rows = [(line, row) for line, row in enumerate(rows, start=1) if any(c.strip() for c in row)]
    if not rows:
        raise ValueError("时点股票池为空。")
    header = [cell.strip().lstrip("\ufeff") for cell in rows[0][1]]
    aliases = {
        "date": {"时点日期", "日期", "date"},
        "code": {"代码", "股票代码", "code"},
        "included": {"是否纳入", "纳入", "included"},
    }
    mapping: dict[str, int] = {}
    for index, name in enumerate(header):
        for field_name, names in aliases.items():
            if name in names and field_name not in mapping:
                mapping[field_name] = index
    missing = [field_name for field_name in aliases if field_name not in mapping]
    if missing:
        raise ValueError(f"时点股票池缺少必需列：{', '.join(missing)}")

    snapshots: dict[date, dict[str, bool]] = {}
    seen: set[tuple[date, str]] = set()
    for line, row in rows[1:]:
        if len(row) <= max(mapping.values()):
            raise ValueError(f"时点股票池第 {line} 行列数不足。")
        day = _parse_iso_date(row[mapping["date"]], line)
        code = row[mapping["code"]].strip()
        if not code:
            raise ValueError(f"时点股票池第 {line} 行代码为空。")
        key = (day, code)
        if key in seen:
            raise ValueError(f"时点股票池存在重复快照：{day.isoformat()} {code}")
        seen.add(key)
        snapshots.setdefault(day, {})[code] = _parse_yes_no(
            row[mapping["included"]], line
        )
    if not snapshots:
        raise ValueError("时点股票池没有有效快照。")
    return PointInTimeUniverse(snapshots=snapshots, source=str(source.resolve()))


def limit_pct(board: str) -> float:
    normalized = board.lower()
    if normalized in {"chinext", "star", "创业板", "科创板"}:
        return 0.20
    if normalized in {"st", "*st"}:
        return 0.05
    return 0.10


def _limit_price(previous_close: float, board: str, up: bool) -> float:
    factor = 1.0 + limit_pct(board) if up else 1.0 - limit_pct(board)
    return round(previous_close * factor + 1e-12, 2)


def _can_buy(bar: Bar, previous: Bar | None, board: str) -> bool:
    if bar.volume <= 0:
        return False
    if previous is None:
        return True
    return bar.open < _limit_price(previous.close, board, up=True) - 1e-9


def _can_sell(bar: Bar, previous: Bar | None, board: str) -> bool:
    if bar.volume <= 0:
        return False
    if previous is None:
        return True
    return bar.open > _limit_price(previous.close, board, up=False) + 1e-9


def _max_drawdown(curve: Sequence[tuple[date, float]]) -> float:
    peak = 0.0
    worst = 0.0
    for _, value in curve:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return abs(worst)


def _limit_band(bar: Bar, previous: Bar | None, board: str) -> tuple[float, float] | None:
    if previous is None:
        return None
    return (
        _limit_price(previous.close, board, up=False),
        _limit_price(previous.close, board, up=True),
    )


def signal_trace(
    bars: Sequence[Bar],
    config: BacktestConfig,
) -> list[tuple[date, str]]:
    """Return close-generated signal states for prefix-invariance auditing.

    Each item is `(bar_date, action)`, where action is `buy`, `sell`, or
    `none`.  The trace is intentionally computed only from the supplied
    prefix, making it usable as a no-look-ahead regression test.
    """

    ordered = sorted(bars, key=lambda item: item.date)
    rows = calculate_indicators(ordered)
    trace: list[tuple[date, str]] = []
    in_position = False
    for index, bar in enumerate(ordered):
        action = "none"
        state = channel_state(rows[index])
        if index >= config.warmup_bars:
            if not in_position and state == "above_both":
                action = "buy"
                in_position = True
            elif in_position and state == "below_both":
                action = "sell"
                in_position = False
        trace.append((bar.date, action))
    return trace


def run_backtest(
    bars: Sequence[Bar],
    config: BacktestConfig,
    universe: PointInTimeUniverse | None = None,
    code: str | None = None,
) -> BacktestResult:
    """Run a long-only, next-open execution backtest.

    Signals are evaluated after a bar closes.  Orders therefore execute at
    the next bar's open.  A position is entered after a close crosses above
    both short and long channel highs; it exits after a close falls below
    both channel lows or hits the stop-loss.  This is deliberately a simple
    transparent rule, not a claim that it reproduces every discretionary
    trend-following trade.
    """

    if not config.t_plus_one:
        raise ValueError("本系统强制遵守 A 股 T+1，不能关闭 t_plus_one。")
    ordered = sorted(bars, key=lambda item: item.date)
    if not ordered:
        raise ValueError("回测需要至少一根 K 线。")
    trace = signal_trace(ordered, config)
    prefix_ok = True
    for cut in range(config.warmup_bars + 1, len(ordered) + 1, max(1, len(ordered) // 20)):
        prefix = signal_trace(ordered[:cut], config)
        if prefix != trace[:cut]:
            prefix_ok = False
            break
    rows = calculate_indicators(ordered)
    cash = config.initial_cash
    shares = 0
    entry_price: float | None = None
    entry_date: date | None = None
    entry_cost = 0.0
    pending: tuple[str, str] | None = None
    trades: list[Trade] = []
    curve: list[tuple[date, float]] = []
    skipped = 0
    reasons: dict[str, int] = {}
    limit_anomalies = 0
    t_plus_one_ok = True
    universe_verified = universe is not None and bool(code)
    universe_source = universe.source if universe is not None else "未提供时点股票池"
    universe_snapshot_dates: set[date] = set()

    def skip(reason: str) -> None:
        nonlocal skipped
        skipped += 1
        reasons[reason] = reasons.get(reason, 0) + 1

    def buy(price: float, current_date: date) -> None:
        nonlocal cash, shares, entry_price, entry_date, entry_cost
        if entry_price is not None:
            return
        position_cash = min(cash, config.initial_cash * config.max_position_pct)
        affordable = int(
            position_cash / (price * (1 + config.commission_rate)) / config.lot_size
        )
        shares = affordable * config.lot_size
        if shares <= 0:
            skip("insufficient_cash_for_one_lot")
            return
        cost = shares * price * (1 + config.commission_rate)
        if cost > cash:
            shares = 0
            skip("insufficient_cash_for_one_lot")
            return
        cash -= cost
        entry_price = price
        entry_date = current_date
        entry_cost = cost

    def sell(price: float, current_date: date, reason: str) -> None:
        nonlocal cash, shares, entry_price, entry_date, entry_cost
        if entry_price is None or entry_date is None or shares <= 0:
            return
        proceeds = shares * price * (1 - config.commission_rate - config.stamp_duty_rate)
        cash += proceeds
        pnl = proceeds - entry_cost
        trades.append(
            Trade(
                entry_date=entry_date,
                exit_date=current_date,
                entry_price=entry_price,
                exit_price=price,
                shares=shares,
                entry_cost=entry_cost,
                exit_proceeds=proceeds,
                pnl=pnl,
                return_pct=pnl / entry_cost if entry_cost else None,
                exit_reason=reason,
                holding_days=(current_date - entry_date).days,
            )
        )
        shares = 0
        entry_price = None
        entry_date = None
        entry_cost = 0.0

    previous_bar: Bar | None = None
    pending_age = 0
    for index, bar in enumerate(ordered):
        # Execute yesterday's close signal at today's open.
        if pending is not None:
            action, reason = pending
            pending = None
            if action == "buy":
                if _can_buy(bar, previous_bar, config.board):
                    buy(bar.open * (1 + config.slippage_rate), bar.date)
                else:
                    skip("buy_limit_or_suspended")
                    pending_age += 1
                    if pending_age <= 1:
                        pending = (action, reason)
                    else:
                        pending_age = 0
            elif action == "sell":
                if _can_sell(bar, previous_bar, config.board):
                    sell(bar.open * (1 - config.slippage_rate), bar.date, reason)
                    pending_age = 0
                else:
                    skip("sell_limit_or_suspended")
                    pending_age += 1
                    if pending_age <= 3:
                        pending = (action, reason)
                    else:
                        pending_age = 0

        band = _limit_band(bar, previous_bar, config.board)
        if band is not None and not (band[0] - 0.011 <= bar.open <= band[1] + 0.011):
            limit_anomalies += 1

        # Stop-loss is evaluated at today's close for tomorrow's execution.
        if entry_price is not None and bar.close <= entry_price * (1 - config.stop_loss_pct):
            if pending is None:
                pending = ("sell", "stop_loss")

        row = rows[index]
        state = channel_state(row)
        universe_allows = True
        if universe is not None and code:
            snapshot = universe.snapshot_date(bar.date)
            if snapshot is not None:
                universe_snapshot_dates.add(snapshot)
            universe_allows = universe.is_included(bar.date, code)
        if index >= config.warmup_bars and pending is None and universe_allows:
            if entry_price is None and state == "above_both":
                pending = ("buy", "channel_breakout")
            elif entry_price is not None and state == "below_both":
                pending = ("sell", "channel_breakdown")

        equity = cash + shares * bar.close
        curve.append((bar.date, equity))
        previous_bar = bar

    if entry_price is not None and entry_date is not None:
        # The last close is used only for mark-to-market; no artificial exit.
        trades.append(
            Trade(
                entry_date=entry_date,
                exit_date=None,
                entry_price=entry_price,
                exit_price=None,
                shares=shares,
                entry_cost=entry_cost,
                exit_proceeds=None,
                pnl=None,
                return_pct=None,
                exit_reason="open_position",
                holding_days=(ordered[-1].date - entry_date).days,
            )
        )

    completed = [trade for trade in trades if trade.pnl is not None]
    if config.t_plus_one:
        for trade in completed:
            if trade.exit_date is not None and trade.exit_date <= trade.entry_date:
                t_plus_one_ok = False
                break
    wins = [trade.pnl for trade in completed if trade.pnl and trade.pnl > 0]
    losses = [trade.pnl for trade in completed if trade.pnl and trade.pnl < 0]
    win_rate = len(wins) / len(completed) if completed else 0.0
    if wins and losses:
        profit_loss = mean(wins) / abs(mean(losses))
    else:
        profit_loss = None
    final_equity = curve[-1][1] if curve else config.initial_cash
    days = (ordered[-1].date - ordered[0].date).days
    annualized = (
        (final_equity / config.initial_cash) ** (365.0 / days) - 1.0
        if days > 0 and final_equity > 0
        else None
    )
    exposure_days = 0
    for index, bar in enumerate(ordered):
        if index == 0:
            continue
        # Approximate: a position contributes exposure after an entry and
        # before its next exit; the open position is included at the end.
        if any(
            trade.entry_date <= bar.date
            and (trade.exit_date is None or bar.date < trade.exit_date)
            for trade in trades
        ):
            exposure_days += 1
    exposure_ratio = exposure_days / max(len(ordered) - 1, 1)
    warnings = [
        "回测仅使用本地 CSV 和收盘信号；订单默认下一交易日开盘成交。",
        "信号在收盘后产生；若信号日之后第一根 K 线缺失，执行价按下一根已观察 K 线开盘，"
        "不补造停牌日价格。",
        "涨跌停判断使用板块百分比阈值，未使用真实涨跌停价和逐笔成交。",
    ]
    if any(bar.volume == 0 for bar in ordered):
        warnings.append("样本含零成交量 K 线，相关订单按停牌未成交处理。")
    if limit_anomalies:
        warnings.append(
            f"有 {limit_anomalies} 根 K 线开盘价超出按前收计算的涨跌停区间；"
            "可能是复权衔接、板块阈值或数据错误。当前成交判断仍按开盘价执行，"
            "这部分结果必须人工复核。"
        )
    survivorship_disclosure = (
        "已加载时点股票池，但只对当前回测标的做纳入状态校验；"
        "尚未执行全市场逐日选股，不能声称完全消除幸存者偏差。"
        if universe_verified
        else "未提供或未绑定时点股票池：样本仅包含当前 CSV 中的股票，"
        "已退市、被并购或历史未上市标的可能被排除，存在幸存者偏差。"
    )
    warnings.append(survivorship_disclosure)

    return BacktestResult(
        config=config,
        start_date=ordered[0].date,
        end_date=ordered[-1].date,
        initial_cash=config.initial_cash,
        final_equity=final_equity,
        total_return_pct=final_equity / config.initial_cash - 1.0,
        annualized_return_pct=annualized,
        max_drawdown_pct=_max_drawdown(curve),
        win_rate_pct=win_rate * 100,
        profit_loss_ratio=profit_loss,
        trade_count=len(trades),
        completed_trades=len(completed),
        skipped_orders=skipped,
        skipped_reasons=reasons,
        trades=trades,
        equity_curve=curve,
        exposure_ratio=exposure_ratio,
        warnings=warnings,
        lookahead_check=prefix_ok,
        t_plus_one_verified=t_plus_one_ok,
        universe_verified=universe_verified,
        universe_source=universe_source,
        survivorship_bias_disclosure=survivorship_disclosure,
    )


def _fmt(value: float | None, digits: int = 3) -> str:
    return "不可计算" if value is None else f"{value:.{digits}f}"


def render_backtest(result: BacktestResult, code: str, name: str) -> str:
    lines = [
        f"# {code} {name} 历史回测摘要",
        "",
        "## 参数",
        f"- 区间：{result.start_date.isoformat()} 至 {result.end_date.isoformat()}",
        f"- 初始资金：{result.initial_cash:.2f}",
        f"- 佣金率：{result.config.commission_rate:.4%}；印花税：{result.config.stamp_duty_rate:.4%}；"
        f"滑点：{result.config.slippage_rate:.4%}",
        f"- 单股仓位上限：{result.config.max_position_pct:.0%}；"
        f"板块涨跌停阈值：{limit_pct(result.config.board):.0%}",
        "",
        "## 结果",
        f"- 期末权益：{result.final_equity:.2f}",
        f"- 总收益率：{result.total_return_pct:.2%}",
        f"- 年化收益率（按自然日折算）："
        f"{_fmt(None if result.annualized_return_pct is None else result.annualized_return_pct * 100, 2)}%",
        f"- 最大回撤：{result.max_drawdown_pct:.2%}",
        f"- 胜率：{result.win_rate_pct:.2f}%",
        f"- 盈亏比：{_fmt(result.profit_loss_ratio, 2)}",
        "- 胜率/盈亏比只统计已完成交易；未平仓交易计入期末权益，不计入胜负。",
        f"- 交易次数：{result.trade_count}（已完成 {result.completed_trades}）",
        f"- 持仓时间占比：{result.exposure_ratio:.2%}",
        f"- 未成交订单：{result.skipped_orders}",
        "",
        "## 审计",
        f"- 未来函数检查：{'通过' if result.lookahead_check else '未通过'}；"
        "逐前缀重算信号，截断未来 K 线后历史信号必须保持不变。",
        f"- T+1 检查：{'通过' if result.t_plus_one_verified else '未通过'}；"
        "入场日不能同日卖出。",
        f"- 时点股票池：{'已验证' if result.universe_verified else '未验证'}；"
        f"来源：{result.universe_source}",
        f"- 幸存者偏差：{result.survivorship_bias_disclosure}",
        "",
        "## 未成交原因",
    ]
    if result.skipped_reasons:
        lines.extend(f"- {key}: {value}" for key, value in result.skipped_reasons.items())
    else:
        lines.append("- 无")
    lines.extend(["", "## 交易明细"])
    if not result.trades:
        lines.append("- 无交易。")
    else:
        lines.append(
            "| 入场日 | 出场日 | 入场价 | 出场价 | 数量 | 盈亏 | 退出原因 |"
        )
        lines.append("|---|---|---:|---:|---:|---:|---|")
        for trade in result.trades:
            exit_date = trade.exit_date.isoformat() if trade.exit_date else "未平仓"
            exit_price = f"{trade.exit_price:.3f}" if trade.exit_price is not None else "-"
            lines.append(
                f"| {trade.entry_date.isoformat()} | {exit_date} | "
                f"{trade.entry_price:.3f} | {exit_price} | {trade.shares} | "
                f"{_fmt(trade.pnl, 2)} | {trade.exit_reason} |"
            )
    lines.extend(
        [
            "",
            "## 假设与偏差",
        ]
    )
    lines.extend(
        f"- {item}"
        for item in result.warnings
        if item != result.survivorship_bias_disclosure
    )
    lines.extend(
        [
            "- 未考虑分红送转的现金再投资；复权方式由输入 CSV 决定。",
            "- 回测结果不是未来收益保证，也不是实盘成交承诺。",
            "",
        ]
    )
    return "\n".join(lines)
