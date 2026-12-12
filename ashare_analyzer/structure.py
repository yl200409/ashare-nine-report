"""Explicit MACD divergence and bottom/top structure state machine.

This module deliberately works on one timeframe at a time.  DIF values from
different periods have different scales and must never be compared directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Sequence


class StructureState(str, Enum):
    NONE = "none"
    BOTTOM_RAW = "bottom_raw"
    BOTTOM_DIVERGENCE = "bottom_divergence"
    BOTTOM_INITIAL = "bottom_initial"
    BOTTOM_CONFIRMED = "bottom_confirmed"
    TOP_RAW = "top_raw"
    TOP_DIVERGENCE = "top_divergence"
    TOP_INITIAL = "top_initial"
    TOP_CONFIRMED = "top_confirmed"
    INVALID = "invalid"


@dataclass(frozen=True)
class FrozenThresholds:
    price_anchor: float
    dif_anchor: float
    lookback: int
    confirmation_price: float
    confirmation_dif: float
    direction: str


@dataclass(frozen=True)
class StructureResult:
    state: StructureState
    label: str
    price_anchor: float | None = None
    dif_anchor: float | None = None
    confirmation_price: float | None = None
    confirmation_dif: float | None = None
    is_executable: bool = False
    reason: str = ""


STRUCTURE_LABELS = {
    StructureState.NONE: "无结构",
    StructureState.BOTTOM_RAW: "底部原始信号",
    StructureState.BOTTOM_DIVERGENCE: "底部钝化",
    StructureState.BOTTOM_INITIAL: "底部结构初步形成",
    StructureState.BOTTOM_CONFIRMED: "底部结构确认",
    StructureState.TOP_RAW: "顶部原始信号",
    StructureState.TOP_DIVERGENCE: "顶部钝化",
    StructureState.TOP_INITIAL: "顶部结构初步形成",
    StructureState.TOP_CONFIRMED: "顶部结构确认",
    StructureState.INVALID: "结构失效",
}


def _finite_pair(closes: Sequence[float], difs: Sequence[float]) -> bool:
    return len(closes) == len(difs) and len(closes) >= 2


def frozen_thresholds(
    closes: Sequence[float],
    difs: Sequence[float],
    lookback: int,
) -> FrozenThresholds | None:
    """Freeze anchors at the divergence bar for later confirmation.

    The caller must persist this object; recomputing it after new bars arrive
    would move the threshold and introduce look-ahead bias.
    """

    if not _finite_pair(closes, difs) or lookback < 1 or len(closes) < lookback + 1:
        return None
    current_close = closes[-1]
    current_dif = difs[-1]
    prior_closes = closes[-lookback - 1 : -1]
    prior_difs = difs[-lookback - 1 : -1]
    if not prior_closes:
        return None
    prior_low = min(prior_closes)
    prior_high = max(prior_closes)
    prior_dif_low = min(prior_difs)
    prior_dif_high = max(prior_difs)
    latest_high = max(closes[-lookback:])
    latest_low = min(closes[-lookback:])
    if latest_low <= prior_low and current_dif > prior_dif_low:
        return FrozenThresholds(
            price_anchor=current_close,
            dif_anchor=current_dif,
            lookback=lookback,
            confirmation_price=prior_low,
            confirmation_dif=current_dif,
            direction="bottom",
        )
    if latest_high >= prior_high and current_dif < prior_dif_high:
        return FrozenThresholds(
            price_anchor=current_close,
            dif_anchor=current_dif,
            lookback=lookback,
            confirmation_price=prior_high,
            confirmation_dif=current_dif,
            direction="top",
        )
    return None


def classify_structure(
    closes: Sequence[float],
    difs: Sequence[float],
    lookback: int = 20,
    thresholds: FrozenThresholds | None = None,
) -> StructureResult:
    """Classify one timeframe without comparing absolute DIF across periods.

    The minimum executable chain is:
    price/DIF divergence -> DIF turn -> price and DIF confirmation.
    """

    if not _finite_pair(closes, difs):
        return StructureResult(StructureState.NONE, "数据不足，不能判断结构")

    active_thresholds = thresholds or frozen_thresholds(closes, difs, lookback)
    if active_thresholds is None:
        return StructureResult(StructureState.NONE, "未出现价格与 DIF 背离")

    latest_close = closes[-1]
    latest_dif = difs[-1]
    previous_dif = difs[-2]
    is_bottom = active_thresholds.direction == "bottom"
    if is_bottom:
        if (
            latest_close < active_thresholds.price_anchor
            and latest_dif < active_thresholds.dif_anchor
        ):
            return StructureResult(
                StructureState.INVALID,
                "底部结构失效：价格与 DIF 同步创新低",
                active_thresholds.price_anchor,
                active_thresholds.dif_anchor,
                active_thresholds.confirmation_price,
                active_thresholds.confirmation_dif,
                reason="冻结锚点已被价格和 DIF 同步跌破",
            )
        if latest_dif <= previous_dif:
            return StructureResult(
                StructureState.BOTTOM_DIVERGENCE,
                "底部钝化：价格创新低但 DIF 未创新低，DIF 尚未向上拐向",
                active_thresholds.price_anchor,
                active_thresholds.dif_anchor,
                active_thresholds.confirmation_price,
                active_thresholds.confirmation_dif,
                reason="等待 DIF 向上拐向",
            )
        if latest_dif < active_thresholds.dif_anchor:
            return StructureResult(
                StructureState.BOTTOM_INITIAL,
                "底部结构初步形成：DIF 向上拐向，但尚未达到冻结确认值",
                active_thresholds.price_anchor,
                active_thresholds.dif_anchor,
                active_thresholds.confirmation_price,
                active_thresholds.confirmation_dif,
                reason="等待收盘价和 DIF 同时达到冻结确认值",
            )
        confirmed = (
            latest_close >= active_thresholds.confirmation_price
            and latest_dif >= active_thresholds.confirmation_dif
        )
        return StructureResult(
            StructureState.BOTTOM_CONFIRMED if confirmed else StructureState.BOTTOM_INITIAL,
            "底部结构可执行确认" if confirmed else "底部结构初步形成，等待收盘确认",
            active_thresholds.price_anchor,
            active_thresholds.dif_anchor,
            active_thresholds.confirmation_price,
            active_thresholds.confirmation_dif,
            is_executable=confirmed,
            reason="收盘价与 DIF 均达到冻结阈值" if confirmed else "收盘确认不足",
        )

    if (
        latest_close > active_thresholds.price_anchor
        and latest_dif > active_thresholds.dif_anchor
    ):
        return StructureResult(
            StructureState.INVALID,
            "顶部结构失效：价格与 DIF 同步创新高",
            active_thresholds.price_anchor,
            active_thresholds.dif_anchor,
            active_thresholds.confirmation_price,
            active_thresholds.confirmation_dif,
            reason="冻结锚点已被价格和 DIF 同步突破",
        )
    if latest_dif >= previous_dif:
        return StructureResult(
            StructureState.TOP_DIVERGENCE,
            "顶部钝化：价格创新高但 DIF 未创新高，DIF 尚未向下拐向",
            active_thresholds.price_anchor,
            active_thresholds.dif_anchor,
            active_thresholds.confirmation_price,
            active_thresholds.confirmation_dif,
            reason="等待 DIF 向下拐向",
        )
    if latest_dif > active_thresholds.dif_anchor:
        return StructureResult(
            StructureState.TOP_INITIAL,
            "顶部结构初步形成：DIF 向下拐向，但尚未达到冻结确认值",
            active_thresholds.price_anchor,
            active_thresholds.dif_anchor,
            active_thresholds.confirmation_price,
            active_thresholds.confirmation_dif,
            reason="等待收盘价和 DIF 同时达到冻结确认值",
        )
    confirmed = (
        latest_close <= active_thresholds.confirmation_price
        and latest_dif <= active_thresholds.confirmation_dif
    )
    return StructureResult(
        StructureState.TOP_CONFIRMED if confirmed else StructureState.TOP_INITIAL,
        "顶部结构可执行确认" if confirmed else "顶部结构初步形成，等待收盘确认",
        active_thresholds.price_anchor,
        active_thresholds.dif_anchor,
        active_thresholds.confirmation_price,
        active_thresholds.confirmation_dif,
        is_executable=confirmed,
        reason="收盘价与 DIF 均达到冻结阈值" if confirmed else "收盘确认不足",
    )
