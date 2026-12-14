"""Rule-based single-stock analysis for the A-share trend/structure framework."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from .divergence import (
    DivergenceScan,
    DivergenceStatus,
    analyze_divergence,
)
from .indicators import (
    IndicatorRow,
    calculate_indicators,
    channel_state,
    slope_pct,
)
from .models import Bar, DataQualityReport
from .position import (
    MARKET_ZONES,
    MarketCapResult,
    PositionInputs,
    calculate_position,
    market_cap_from_channel,
)
from .structure import (
    STRUCTURE_LABELS,
    StructureResult,
    StructureState,
    classify_structure,
)
from .timeframes import aggregate_weekly, complete_weeks


REGION_LABELS = {
    "above_both": "双趋势之上",
    "below_both": "双趋势之下",
    "long_up_short_down": "长多短空",
    "short_up_long_down": "短多长空",
    "short_down_long_up": "短线破位、长线仍在上方",
    "crossed": "四线交错",
    "insufficient_data": "数据不足",
}

REGION_BASE_POSITION = {
    "above_both": 80,
    "long_up_short_down": 60,
    "short_up_long_down": 40,
    "below_both": 0,
    "short_down_long_up": 20,
    "crossed": 20,
    "insufficient_data": 0,
}

SINGLE_STOCK_CAP_PCT = 30
TRIAL_POSITION_PCT = 10
BOTTOM_TRIAL_POSITION_PCT = 10


@dataclass(frozen=True)
class Level:
    name: str
    price: float
    basis: str


@dataclass(frozen=True)
class PositionStep:
    stage: str
    trigger: str
    target: str
    basis: str


@dataclass
class TimeframeAnalysis:
    """Computed rows and divergence state for one auxiliary timeframe."""

    name: str
    source: str
    bars: list[Bar]
    rows: list[IndicatorRow]
    latest: IndicatorRow
    divergence: DivergenceScan
    minimum_bars: int

    @property
    def data_sufficient(self) -> bool:
        return len(self.bars) >= self.minimum_bars


@dataclass
class AnalysisResult:
    code: str
    name: str
    adjust: str
    bars: list[Bar]
    quality: DataQualityReport
    rows: list[IndicatorRow]
    latest: IndicatorRow
    weekly_rows: list[IndicatorRow]
    weekly_latest: IndicatorRow | None
    region: str
    weekly_region: str
    trend_base_pct: int
    region_base_pct: int
    structure_cap_pct: int
    final_position_pct: int
    action: str
    structure: str
    nine_turn: str
    trend_text: str
    channel_text: str
    supports: list[Level] = field(default_factory=list)
    resistances: list[Level] = field(default_factory=list)
    observation_conditions: list[str] = field(default_factory=list)
    reduce_conditions: list[str] = field(default_factory=list)
    exit_conditions: list[str] = field(default_factory=list)
    position_plan: list[PositionStep] = field(default_factory=list)
    invalidation: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    daily_structure: StructureResult | None = None
    daily_divergence: DivergenceScan | None = None
    timeframe_results: dict[str, TimeframeAnalysis] = field(default_factory=dict)
    market_cap_pct: int | None = None
    market_zone: str = "insufficient_data"
    market_basis: str = "未完成核验"
    market_verified: bool = False
    position_components: dict[str, int] = field(default_factory=dict)
    binding_constraint: str = ""


def _pct(value: float | None) -> str:
    return "不可计算" if value is None else f"{value:.2%}"


def _num(value: float | None, digits: int = 3) -> str:
    return "不可计算" if value is None else f"{value:.{digits}f}"


def _is_finite(value: float | None) -> bool:
    return value is not None


def _trend_label(rows: Sequence[IndicatorRow], index: int) -> str:
    row = rows[index]
    if row.ema5 is None or row.ema20 is None or row.ema60 is None:
        return "均线数据不足"
    if row.ema5 > row.ema20 > row.ema60:
        return "多头排列"
    if row.ema5 < row.ema20 < row.ema60:
        return "空头排列"
    return "均线交织"


def _slope_direction(value: float | None) -> str:
    if value is None:
        return "不可计算"
    if value > 0.0005:
        return "向上"
    if value < -0.0005:
        return "向下"
    return "走平"


def _structure(row: IndicatorRow, previous: IndicatorRow | None) -> str:
    if row.dif is None or row.dea is None or row.macd_hist is None:
        return "DIF 数据不足，不能确认结构"
    if previous is None or previous.dif is None:
        return "缺少前一根 DIF，不能确认拐向"
    direction = "向上拐向" if row.dif > previous.dif else (
        "向下拐向" if row.dif < previous.dif else "走平"
    )
    zero = "零轴上方" if row.dif > 0 else ("零轴下方" if row.dif < 0 else "零轴附近")
    return f"DIF {row.dif:.4f}，{direction}，{zero}；DEA {row.dea:.4f}，柱 {row.macd_hist:.4f}"


def _nine_turn_text(row: IndicatorRow) -> str:
    if row.nine_up_active:
        return "日线高九完成（9/9），仅作波段风险提示，不等于单独卖出"
    if row.nine_down_active:
        return "日线低九完成（9/9），仅作波段机会提示，不等于单独买入"
    if row.nine_up:
        return f"日线上升九转计数中：{row.nine_up}/9，未构成九转信号"
    if row.nine_down:
        return f"日线下降九转计数中：{row.nine_down}/9，未构成九转信号"
    return "日线九转无有效计数"


def _support_resistance(
    bars: Sequence[Bar],
    rows: Sequence[IndicatorRow],
    latest: IndicatorRow,
    window: int = 60,
) -> tuple[list[Level], list[Level]]:
    recent = bars[-window:]
    recent_rows = rows[-window:]
    close = latest.close
    candidates: list[Level] = []

    for label, value, basis in (
        ("短线多", latest.short_high, "EMA(最高价,25) 当前值"),
        ("短线空", latest.short_low, "EMA(最低价,25) 当前值"),
        ("长线多", latest.long_high, "EMA(最高价,90) 当前值"),
        ("长线空", latest.long_low, "EMA(最低价,90) 当前值"),
    ):
        if _is_finite(value):
            candidates.append(Level(label, float(value), basis))

    prior_highs = sorted(
        {bar.high for bar in recent[:-1]},
        reverse=True,
    )
    prior_lows = sorted({bar.low for bar in recent[:-1]})
    if prior_highs:
        candidates.append(
            Level("近60日最高", prior_highs[0], "最近 60 根有效日线（不含当日）的最高价")
        )
    if prior_lows:
        candidates.append(
            Level("近60日最低", prior_lows[0], "最近 60 根有效日线（不含当日）的最低价")
        )

    # ATR gives a volatility-based stop reference, not a prediction.
    if latest.atr14 is not None:
        candidates.append(
            Level("ATR14下沿", close - 1.5 * latest.atr14, "收盘价减 1.5 倍 ATR14")
        )

    supports = [item for item in candidates if item.price < close]
    resistances = [item for item in candidates if item.price > close]
    supports.sort(key=lambda item: item.price, reverse=True)
    resistances.sort(key=lambda item: item.price)
    return supports[:4], resistances[:4]


def _structure_cap(region: str, latest: IndicatorRow) -> int:
    """Conservative structure cap from the local position rules."""

    if region == "above_both":
        # No confirmed top structure is inferred from a single DIF print.
        return 80
    if region in {"long_up_short_down", "short_up_long_down"}:
        return 60 if region == "long_up_short_down" else 40
    if region == "below_both":
        # A completed low-nine is only a candidate.  The 20% structure cap
        # leaves room for the separately capped trial position; the final
        # position is still limited to 10% below both channels.
        return 20 if latest.nine_down_active else 0
    return 20


def _region_base(region: str, top_risk: bool, bottom_risk: bool) -> int:
    base = REGION_BASE_POSITION.get(region, 20)
    if region == "above_both" and top_risk:
        return min(base, 40)
    if region == "below_both" and bottom_risk:
        # The four-zone trend base is zero below both channels.  A confirmed
        # bottom candidate may open a separate, strictly capped trial position.
        return BOTTOM_TRIAL_POSITION_PCT
    return base


def _position_plan(
    region: str,
    latest: IndicatorRow,
    final_position: int,
    top_risk: bool,
    bottom_risk: bool,
    long_ready: bool,
) -> list[PositionStep]:
    """Build an explicit trial/add/reduce/exit ladder.

    The ladder is a decision tree, not a forecast.  A stage only becomes
    actionable after its stated close confirmation.
    """

    if not long_ready:
        return [
            PositionStep("试仓", "长线通道未完成 90 根预热，不试仓。", "0%", "数据预热约束"),
            PositionStep("加仓", "无加仓计划。", "0%", "数据预热约束"),
            PositionStep("减仓", "当前不建立仓位，无减仓动作。", "0%", "数据预热约束"),
            PositionStep("退出", "无持仓；若已有外部持仓，按自身止损纪律处理。", "0%", "风险控制"),
        ]

    short_high = latest.short_high
    short_low = latest.short_low
    long_high = latest.long_high
    long_low = latest.long_low
    if None in (short_high, short_low, long_high, long_low):
        return [
            PositionStep("试仓", "通道数据不完整，不试仓。", "0%", "指标数据不足"),
            PositionStep("加仓", "无加仓计划。", "0%", "指标数据不足"),
            PositionStep("减仓", "无持仓，不生成减仓动作。", "0%", "指标数据不足"),
            PositionStep("退出", "无持仓；不生成方向性交易指令。", "0%", "指标数据不足"),
        ]

    trial_cap = min(final_position, TRIAL_POSITION_PCT)
    if region == "below_both" and bottom_risk:
        trial_trigger = (
            "已出现完整低九或底部候选；下一交易日收盘不创新低，"
            "且 DIF 不低于候选日 DIF，才可按试探仓处理。"
        )
        trial_target = f"≤{trial_cap}%"
        trial_basis = "双趋势之下只允许受控试探，不把反弹当反转"
    elif region in {"short_up_long_down", "crossed", "short_down_long_up"}:
        trial_trigger = (
            f"连续 2 个交易日收盘站上短线多 {short_high:.3f}，且第二日不跌回，"
            "才可按试探仓处理。"
        )
        trial_target = f"≤{trial_cap}%"
        trial_basis = "趋势尚未完全共振，先小仓验证"
    elif region == "long_up_short_down":
        trial_trigger = (
            f"已有持仓维持；未持仓者等待重新站上短线多 {short_high:.3f} 并连续 2 日确认。"
        )
        trial_target = "0% 新增"
        trial_basis = "长线仍在上方，但短线尚未修复"
    elif region == "above_both":
        trial_trigger = (
            f"不追高；回踩短线多 {short_high:.3f} 或短线空 {short_low:.3f} 附近止跌，"
            "且收盘重新站上短线多后再评估。"
        )
        trial_target = "0% 新增"
        trial_basis = "趋势已确认，避免在通道上沿追价"
    else:
        trial_trigger = "当前区域不满足试仓确认条件。"
        trial_target = "0%"
        trial_basis = "区域或数据状态不明确"

    if region == "above_both":
        add_trigger = (
            f"已有底仓时，回踩短线多 {short_high:.3f} 不破且收盘重新站上短线多，"
            "可分两次加仓。"
        )
        add_target = f"≤{final_position}%"
        add_basis = "双趋势之上，趋势优先；不因单日冲高追买"
    elif region == "long_up_short_down":
        add_trigger = (
            f"收盘重新站上短线多 {short_high:.3f} 连续 2 日，且短线多/空斜率转上，"
            "才可加仓。"
        )
        add_target = f"≤{final_position}%"
        add_basis = "长线趋势尚在，等待短线修复"
    elif region == "short_up_long_down":
        add_trigger = (
            f"收盘站上长线多 {long_high:.3f} 连续 2 日，且短线多与长线多同步上行，"
            "才可加仓。"
        )
        add_target = f"≤{final_position}%"
        add_basis = "短线转强但长线尚未确认"
    elif region == "below_both":
        add_trigger = (
            "本轮不设计逆势加仓；只有收盘站上长线多并连续 2 日确认后，"
            "才重新建立新的仓位计划。"
        )
        add_target = "0% 加仓"
        add_basis = "长线趋势仍空，禁止用加仓摊薄亏损"
    else:
        add_trigger = (
            f"收盘站上短线多 {short_high:.3f} 后，再等待长线多 {long_high:.3f} 收复确认。"
        )
        add_target = f"≤{final_position}%"
        add_basis = "先修复短周期，再确认长周期"

    if region == "below_both":
        reduce_trigger = (
            f"试探仓建立后，收盘跌破短线空 {short_low:.3f} 或跌回试仓日低点，"
            "先减半；次日仍不能收回则退出。"
        )
        reduce_target = "减半，随后 0%"
        reduce_basis = "双趋势之下试仓失败不补仓"
    elif top_risk:
        reduce_trigger = (
            f"出现高九且 DIF 向下拐向，或收盘跌破短线空 {short_low:.3f} 后次日未收回，"
            "先减波段仓。"
        )
        reduce_target = "减至当前仓位的 50%，且不超过 20%"
        reduce_basis = "顶部风险只减仓，不据此做空"
    else:
        reduce_trigger = (
            f"收盘跌破短线空 {short_low:.3f}，且下一交易日不能收回，先减仓。"
        )
        reduce_target = "减至当前仓位的 50%，且不超过 15%"
        reduce_basis = "短线趋势转弱，先降低暴露"

    exit_trigger = (
        f"收盘跌破长线空 {long_low:.3f} 并确认，或单笔亏损达到 3%，"
        "或结构失效，退出全部仓位。"
    )
    return [
        PositionStep("试仓", trial_trigger, trial_target, trial_basis),
        PositionStep("加仓", add_trigger, add_target, add_basis),
        PositionStep("减仓", reduce_trigger, reduce_target, reduce_basis),
        PositionStep("退出", exit_trigger, "0%", "趋势失效或风险上限触发"),
    ]


def _has_top_risk(rows: Sequence[IndicatorRow], lookback: int = 20) -> bool:
    """Detect a basic top divergence or a confirmed high-nine top risk.

    This is intentionally narrow: price makes a new closing high over the
    lookback while DIF fails to exceed its prior peak, or a high-nine has
    completed with DIF turning down.
    """

    if len(rows) < lookback + 2:
        return False
    latest = rows[-1]
    if latest.nine_up_active and rows[-2].dif is not None and latest.dif is not None:
        if latest.dif < rows[-2].dif:
            return True
    recent = rows[-lookback - 1 : -1]
    prior_closes = [row.close for row in recent]
    prior_difs = [row.dif for row in recent if row.dif is not None]
    if not prior_closes or not prior_difs or latest.dif is None:
        return False
    if latest.close >= max(prior_closes) and latest.dif < max(prior_difs):
        return True
    return False


def _has_bottom_risk(rows: Sequence[IndicatorRow], lookback: int = 20) -> bool:
    if len(rows) < lookback + 2:
        return False
    latest = rows[-1]
    if latest.nine_down_active:
        # A completed low-nine is itself a candidate signal in the local
        # rules.  DIF turning up strengthens it but is not a prerequisite.
        return True
    recent = rows[-lookback - 1 : -1]
    prior_closes = [row.close for row in recent]
    prior_difs = [row.dif for row in recent if row.dif is not None]
    if not prior_closes or not prior_difs or latest.dif is None:
        return False
    if latest.close <= min(prior_closes) and latest.dif > min(prior_difs):
        return True
    return False


def _long_channel_ready(bars: Sequence[Bar]) -> bool:
    # EMA is mathematically defined from the first row, but a 90-period
    # channel is not treated as warmed up until 90 observations exist.
    return len(bars) >= 90


def analyze_timeframe(
    bars: Sequence[Bar],
    name: str,
    source: str,
    minimum_bars: int,
) -> TimeframeAnalysis:
    """Calculate indicators and full divergence for one timeframe."""

    ordered = sorted(bars, key=lambda item: item.date)
    if len(ordered) < 2:
        raise ValueError(f"{name} 至少需要 2 根 K 线。")
    rows = calculate_indicators(ordered)
    divergence = analyze_divergence(
        [row.close for row in rows],
        [float(row.dif) for row in rows],
        [float(row.dea) for row in rows],
        [float(row.macd_hist) for row in rows],
        [row.date for row in rows],
    )
    return TimeframeAnalysis(
        name=name,
        source=source,
        bars=list(ordered),
        rows=rows,
        latest=rows[-1],
        divergence=divergence,
        minimum_bars=minimum_bars,
    )


def market_constraint_from_result(market: AnalysisResult) -> MarketCapResult:
    """Translate an index result into an executable market cap."""

    if market.region == "insufficient_data":
        return MarketCapResult(
            "insufficient_data",
            0,
            "上证指数长线通道未完成 90 根预热，不能给出可执行大盘上限",
        )
    latest = market.latest
    values = (
        latest.close,
        latest.short_high,
        latest.short_low,
        latest.long_high,
        latest.long_low,
    )
    if any(value is None for value in values):
        return MarketCapResult(
            "insufficient_data",
            0,
            "上证指数四线数据不完整，不能给出可执行大盘上限",
        )
    channel = market_cap_from_channel(
        close=float(latest.close),
        short_high=float(latest.short_high),
        short_low=float(latest.short_low),
        long_high=float(latest.long_high),
        long_low=float(latest.long_low),
    )
    cap = min(channel.cap_pct, market.structure_cap_pct)
    basis = channel.basis
    if cap < channel.cap_pct:
        basis += f"；指数结构/风控上限进一步降至 {cap}%"
    return MarketCapResult(channel.zone, cap, basis)


def attach_market_constraint(market: AnalysisResult) -> MarketCapResult:
    """Attach the executable market cap to an index analysis result."""

    result = market_constraint_from_result(market)
    market.market_cap_pct = result.cap_pct
    market.market_zone = result.zone
    market.market_basis = result.basis
    market.market_verified = result.zone != "insufficient_data"
    return result


def _action(region: str, final_position: int) -> str:
    if region == "insufficient_data":
        return "数据不足，暂不给出方向性结论"
    if region == "below_both" and final_position > 0:
        return "仅允许受控试探，不把反弹当反转"
    if region == "above_both":
        return "持有/回踩观察，不追高"
    if region == "long_up_short_down":
        return "持有为主，等待重新站上短线多"
    if region == "short_up_long_down":
        return "轻仓试探，站上长线多再加"
    if region == "below_both":
        return "空仓观望" if final_position == 0 else "严格控仓观察"
    return "降低仓位，等待方向确认"


def analyze(
    bars: Sequence[Bar],
    quality: DataQualityReport,
    code: str,
    name: str,
    adjust: str = "unknown",
    *,
    market_cap_pct: int | None = None,
    market_zone: str | None = None,
    market_basis: str = "",
    market_verified: bool | None = None,
) -> AnalysisResult:
    if len(bars) < 2:
        raise ValueError("至少需要 2 根有效日线才能分析。")
    ordered = sorted(bars, key=lambda item: item.date)
    rows = calculate_indicators(ordered)
    latest = rows[-1]
    long_ready = _long_channel_ready(ordered)
    weekly = aggregate_weekly(ordered)
    confirmed_weekly = complete_weeks(weekly, latest.date)
    weekly_rows = calculate_indicators(confirmed_weekly) if confirmed_weekly else []
    weekly_latest = weekly_rows[-1] if weekly_rows else None
    region = channel_state(latest)
    weekly_region = channel_state(weekly_latest) if weekly_latest else "insufficient_data"
    top_risk = _has_top_risk(rows)
    bottom_risk = _has_bottom_risk(rows)
    trend_base = REGION_BASE_POSITION.get(region, 20)
    base = _region_base(region, top_risk, bottom_risk)
    cap = _structure_cap(region, latest)
    if region == "above_both" and top_risk:
        cap = min(cap, 40)
    if region == "below_both" and bottom_risk:
        cap = min(30, max(cap, BOTTOM_TRIAL_POSITION_PCT))
    # Never promote a not-yet-warmed 90-day channel to a trend conclusion.
    if not long_ready:
        region = "insufficient_data"
        weekly_region = "insufficient_data"
        trend_base = 0
        base = 0
        cap = 0
    daily_structure = classify_structure(
        [row.close for row in rows],
        [row.dif if row.dif is not None else 0.0 for row in rows],
        lookback=20,
    )
    daily_divergence = analyze_divergence(
        [row.close for row in rows],
        [float(row.dif) for row in rows],
        [float(row.dea) for row in rows],
        [float(row.macd_hist) for row in rows],
        [row.date for row in rows],
    )
    if daily_structure.state in {
        StructureState.BOTTOM_CONFIRMED,
        StructureState.TOP_CONFIRMED,
    }:
        cap = min(cap, 30 if daily_structure.state == StructureState.BOTTOM_CONFIRMED else 10)
    if daily_divergence.top.status == DivergenceStatus.ACTIVE:
        cap = min(cap, 40 if region == "above_both" else 20)
    if daily_divergence.top.structure_formed:
        cap = min(cap, 40 if region == "above_both" else 20)
    if (
        region == "below_both"
        and daily_divergence.bottom.status == DivergenceStatus.ACTIVE
    ):
        cap = min(30, max(cap, BOTTOM_TRIAL_POSITION_PCT))
    if region == "below_both" and daily_divergence.bottom.structure_formed:
        cap = min(30, max(cap, BOTTOM_TRIAL_POSITION_PCT))
    # This entry point has no index input.  The market cap remains an explicit
    # 100% placeholder in the diagnostic chain and is disclosed as unverified
    # rather than silently pretending a verified 0% market constraint.
    actual_market_cap = 100 if market_cap_pct is None else market_cap_pct
    actual_market_zone = (
        "insufficient_data" if market_zone is None else market_zone
    )
    if actual_market_zone not in MARKET_ZONES:
        raise ValueError(f"未知大盘区域：{actual_market_zone}")
    actual_market_verified = (
        market_cap_pct is not None if market_verified is None else market_verified
    )
    actual_market_basis = market_basis or (
        "大盘约束未完成核验" if not actual_market_verified else "已核验大盘四区"
    )
    position_result = calculate_position(
        PositionInputs(
            market_zone=actual_market_zone,
            market_cap_pct=actual_market_cap,
            trend_base_pct=base,
            structure_cap_pct=cap,
            fundamental_adjustment_pct=30,
            single_stock_cap_pct=SINGLE_STOCK_CAP_PCT,
        )
    )
    # The index constraint is not available in the single-stock entry point.
    # Keep the internal components visible while refusing to claim executable
    # stock exposure without an independently validated market cap.
    final_position = position_result.execution_pct
    supports, resistances = _support_resistance(ordered, rows, latest)
    observation: list[str] = []
    reduce: list[str] = []
    exits: list[str] = []
    invalidation: list[str] = []
    risks: list[str] = []
    if not long_ready:
        # Do not present a 90-day line as a confirmed level before warm-up.
        supports = [item for item in supports if item.name not in {"长线多", "长线空"}]
        resistances = [item for item in resistances if item.name not in {"长线多", "长线空"}]

    trend_text = (
        f"日线 {_trend_label(rows, len(rows) - 1)}；"
        f"EMA5/20/60 = {_num(latest.ema5)}/{_num(latest.ema20)}/{_num(latest.ema60)}"
    )
    channel_text = (
        f"短线多/空 = {_num(latest.short_high)}/{_num(latest.short_low)}；"
        f"长线多/空 = {_num(latest.long_high)}/{_num(latest.long_low)}；"
        f"5日斜率：短多 {_pct(slope_pct([row.short_high for row in rows]))}，"
        f"短空 {_pct(slope_pct([row.short_low for row in rows]))}，"
        f"长多 {_pct(slope_pct([row.long_high for row in rows]))}，"
        f"长空 {_pct(slope_pct([row.long_low for row in rows]))}"
    )
    structure = _structure(latest, rows[-2] if len(rows) > 1 else None)
    structure += (
        f"；独立结构状态机：{STRUCTURE_LABELS[daily_structure.state]}"
        + (f"（{daily_structure.reason}）" if daily_structure.reason else "")
    )
    if daily_divergence.primary is not None:
        primary = daily_divergence.primary
        structure += (
            f"；完整分段钝化：{primary.label}"
            f"（{primary.reason}）"
        )
    nine_text = _nine_turn_text(latest)
    if top_risk:
        structure += "；检测到价格新高而 DIF 未同步创新高/高九拐向，按顶部风险降级"
    if bottom_risk:
        structure += "；检测到价格新低而 DIF 未同步创新低/低九拐向，按底部候选降级"

    if region in {"short_up_long_down", "crossed", "short_down_long_up"}:
        observation.append(
            f"日线收盘站上短线多 {latest.short_high:.3f} 且随后不跌回，可考虑小仓试探；"
            "不能只凭盘中穿越。"
        )
    if long_ready and latest.long_high is not None and region != "above_both":
        observation.append(
            f"日线收盘站上长线多 {latest.long_high:.3f}，且短多/长多同步走平转上，"
            "才具备提高仓位的条件。"
        )
    if region == "below_both":
        observation.append("当前在双趋势之下，不把反弹当作反转；等待重新站上短线多后再评估。")
    if latest.nine_down_active:
        observation.append("低九完成只作为候选，需与 DIF 向上拐向或趋势收复共振。")
    if region == "above_both" and not observation:
        observation.append(
            "已在双趋势之上，不追高；等待回踩短线多或短线空附近止跌后再评估加仓。"
        )

    if long_ready and latest.short_low is not None:
        if region == "below_both":
            reduce.append(
                f"若反弹到短线多 {latest.short_high:.3f} 附近受阻并跌回，"
                "结束反弹仓位；不在双趋势之下补仓摊薄。"
            )
        else:
            reduce.append(
                f"收盘跌破短线空 {latest.short_low:.3f}，且次日不能收回，先减仓。"
            )
    if long_ready and latest.long_low is not None:
        if region == "below_both":
            reduce.append(
                f"已在长线空 {latest.long_low:.3f} 下方，保持防守；"
                "只有重新收复并站稳才重新评估。"
            )
        else:
            reduce.append(
                f"收盘跌破长线空 {latest.long_low:.3f}，视为长期趋势转弱，降至防守仓位。"
            )
    if latest.nine_up_active:
        reduce.append("高九完成且 DIF 向下拐向时，减波段仓，不单独清仓。")

    exits.extend(
        [
            "单笔亏损达到 3%，无条件退出。",
            "底部结构形成后 DIF 再次向下拐向并创新低，结构失效退出。",
            "收盘跌破关键支撑且无法在下一交易日收回，按趋势破位退出。",
        ]
    )
    if supports and region != "insufficient_data":
        nearest = supports[0]
        exits.insert(
            0,
            f"最近支撑 {nearest.name} {nearest.price:.3f} 失守且收盘确认，作为首要退出参考。",
        )
        invalidation.append(
            f"收盘有效跌破 {nearest.price:.3f}（{nearest.name}）会使当前支撑判断失效。"
        )
    if region != "insufficient_data" and latest.short_high is not None:
        if region in {"above_both", "long_up_short_down"}:
            invalidation.append(
                f"收盘跌破短线空 {latest.short_low:.3f} 会否定当前偏强/持有判断。"
            )
        else:
            invalidation.append(
                f"重新站稳短线多 {latest.short_high:.3f} 会否定当前偏弱/观望判断。"
            )
    if region != "insufficient_data" and latest.long_low is not None:
        invalidation.append(
            f"长线空 {latest.long_low:.3f} 被收盘跌破，会强化长期空头判断。"
        )

    if not long_ready:
        exits = ["长线通道未预热，不建立仓位，因此当前没有可执行的多头退出条件。"]
    if quality.warnings:
        risks.append(
            f"数据质量存在 {len(quality.warnings)} 条警告，结论需在原始行情复核后使用。"
        )
    if not actual_market_verified:
        risks.append(
            "大盘四线约束未接入单股分析入口，仓位链中的大盘上限 100% 仅为占位，不可执行。"
        )
    else:
        risks.append(
            f"大盘约束已核验：{actual_market_basis}，大盘上限 {actual_market_cap}%。"
        )
    if not long_ready:
        risks.insert(
            0,
            f"日线仅 {len(rows)} 根，未达到 90 根预热要求；"
            "本次不给出长线趋势和仓位结论，建议仓位强制为 0%。",
        )
    if len(rows) < 250:
        risks.insert(
            1 if not long_ready else 0,
            f"日线样本为 {len(rows)} 根，少于 250 根；EMA 从首根数据播种，"
            "与行情软件的长历史预热结果可能存在差异。",
        )
    if not weekly_latest:
        risks.append("周线没有完整周数据，周线方向未参与结论。")
    risks.append("未使用基本面、资金流和公告排雷；本报告只覆盖价格与成交量规则。")
    if region == "above_both" and top_risk:
        risks.append("双趋势之上但出现顶部风险证据；只按减仓处理，不据此做空。")
    if region == "below_both" and bottom_risk:
        risks.append("双趋势之下即使出现底部候选，也只允许受控试探，不能逆势重仓。")

    position_plan = _position_plan(
        region,
        latest,
        final_position,
        top_risk,
        bottom_risk,
        long_ready,
    )

    return AnalysisResult(
        code=code,
        name=name,
        adjust=adjust,
        bars=list(ordered),
        quality=quality,
        rows=rows,
        latest=latest,
        weekly_rows=weekly_rows,
        weekly_latest=weekly_latest,
        region=region,
        weekly_region=weekly_region,
        trend_base_pct=trend_base,
        region_base_pct=base,
        structure_cap_pct=cap,
        final_position_pct=final_position,
        action=_action(region, final_position),
        structure=structure,
        nine_turn=nine_text,
        trend_text=trend_text,
        channel_text=channel_text,
        supports=supports,
        resistances=resistances,
        observation_conditions=observation,
        reduce_conditions=reduce,
        exit_conditions=exits,
        position_plan=position_plan,
        invalidation=invalidation,
        risks=risks,
        daily_structure=daily_structure,
        daily_divergence=daily_divergence,
        market_cap_pct=actual_market_cap,
        market_zone=actual_market_zone,
        market_basis=actual_market_basis,
        market_verified=actual_market_verified,
        position_components=position_result.components,
        binding_constraint=position_result.binding_constraint,
    )
