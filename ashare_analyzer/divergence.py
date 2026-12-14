"""Full MACD divergence engine based on golden/death-cross segments.

The legacy :mod:`ashare_analyzer.structure` module is retained for backward
compatibility.  This module implements the stricter methodology used by the
nine-section report:

* MACD is split by golden/death crosses, never by an arbitrary lookback.
* Top divergence compares successive golden-cross segments using closing
  prices and DIF peaks.
* Bottom divergence compares successive death-cross segments using closing
  prices and DIF troughs.
* A signal is ``active`` only when all four conditions are true.  A signal
  with the price/DIF divergence but without two consecutive red/green bars or
  without DIF still trending is ``pending`` rather than ``none``.
* DIF peaks are compared after the documented base-10 normalisation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Sequence


DateLike = date | datetime


class DivergenceStatus(str, Enum):
    NONE = "none"
    PENDING = "pending"
    ACTIVE = "active"


class DivergenceDirection(str, Enum):
    TOP = "top"
    BOTTOM = "bottom"


@dataclass(frozen=True)
class MacdSegment:
    """One interval between two same-direction MACD crosses."""

    direction: DivergenceDirection
    start_index: int
    end_index: int
    start_date: DateLike
    end_date: DateLike
    highest_close: float
    highest_close_date: DateLike
    lowest_close: float
    lowest_close_date: DateLike
    dif_peak: float
    dif_peak_date: DateLike
    dif_trough: float
    dif_trough_date: DateLike
    dif_peak_normalized: int
    dif_trough_normalized: int
    bar_count: int


@dataclass(frozen=True)
class DivergenceSignal:
    """Result for one direction on one timeframe."""

    direction: DivergenceDirection
    status: DivergenceStatus
    label: str
    current: MacdSegment | None
    previous: MacdSegment | None
    previous2: MacdSegment | None
    price_new_extreme: bool
    dif_diverged: bool
    alternate_peak: bool
    bars_continuous: bool
    dif_still_trending: bool
    structure_formed: bool
    structure_invalidated: bool
    lock_degree: float | None
    lock_state: str
    reason: str
    current_dif: float
    current_price_anchor: float | None
    previous_price_anchor: float | None
    prior_peak_dif: float | None
    prior_peak_normalized: int | None
    current_peak_normalized: int | None
    conditions: tuple[bool, bool, bool, bool]


@dataclass(frozen=True)
class DivergenceScan:
    """Both directions plus the segment/cross context for one timeframe."""

    top: DivergenceSignal
    bottom: DivergenceSignal
    primary: DivergenceSignal | None
    golden_segments: tuple[MacdSegment, ...]
    death_segments: tuple[MacdSegment, ...]
    latest_cross: str
    latest_cross_date: DateLike | None

    @property
    def active(self) -> tuple[DivergenceSignal, ...]:
        return tuple(
            signal
            for signal in (self.top, self.bottom)
            if signal.status == DivergenceStatus.ACTIVE
        )

    @property
    def pending(self) -> tuple[DivergenceSignal, ...]:
        return tuple(
            signal
            for signal in (self.top, self.bottom)
            if signal.status == DivergenceStatus.PENDING
        )


def normalize_dif(value: float) -> int:
    """Apply the documented base-10 DIF normalisation.

    ``PDIF = INTPART(LOG10(|DIF|)) - 1`` and
    ``MDIF = INTPART(DIF / 10**PDIF)``.  Zero is defined as zero.
    """

    if value == 0 or not math.isfinite(value):
        return 0
    # ``INTPART`` in the source formula truncates toward zero; using floor
    # here would make 0.8 normalise to 80 while 1.2 normalises to 12 and
    # reverse a genuine new high.
    power = int(math.log10(abs(value))) - 1
    scaled = value / (10.0**power)
    return int(scaled + math.copysign(1e-9, scaled))


def _safe_date(dates: Sequence[DateLike] | None, index: int) -> DateLike:
    if dates is not None and index < len(dates):
        return dates[index]
    return index  # type: ignore[return-value]


def _cross_events(
    difs: Sequence[float], deas: Sequence[float]
) -> list[tuple[str, int]]:
    events: list[tuple[str, int]] = []
    for index in range(1, len(difs)):
        previous_dif = difs[index - 1]
        previous_dea = deas[index - 1]
        current_dif = difs[index]
        current_dea = deas[index]
        if previous_dif <= previous_dea and current_dif > current_dea:
            events.append(("golden", index))
        elif previous_dif >= previous_dea and current_dif < current_dea:
            events.append(("death", index))
    return events


def _build_segments(
    starts: Sequence[int],
    direction: DivergenceDirection,
    closes: Sequence[float],
    difs: Sequence[float],
    dates: Sequence[DateLike] | None,
) -> tuple[MacdSegment, ...]:
    if not starts:
        return ()
    segments: list[MacdSegment] = []
    last_index = len(closes) - 1
    for position, start in enumerate(starts):
        end = starts[position + 1] - 1 if position + 1 < len(starts) else last_index
        if end < start:
            continue
        segment_closes = closes[start : end + 1]
        segment_difs = difs[start : end + 1]
        if not segment_closes or not segment_difs:
            continue
        high = max(segment_closes)
        low = min(segment_closes)
        high_offset = segment_closes.index(high)
        low_offset = segment_closes.index(low)
        dif_peak = max(segment_difs)
        dif_trough = min(segment_difs)
        peak_offset = segment_difs.index(dif_peak)
        trough_offset = segment_difs.index(dif_trough)
        segments.append(
            MacdSegment(
                direction=direction,
                start_index=start,
                end_index=end,
                start_date=_safe_date(dates, start),
                end_date=_safe_date(dates, end),
                highest_close=high,
                highest_close_date=_safe_date(dates, start + high_offset),
                lowest_close=low,
                lowest_close_date=_safe_date(dates, start + low_offset),
                dif_peak=dif_peak,
                dif_peak_date=_safe_date(dates, start + peak_offset),
                dif_trough=dif_trough,
                dif_trough_date=_safe_date(dates, start + trough_offset),
                dif_peak_normalized=normalize_dif(dif_peak),
                dif_trough_normalized=normalize_dif(dif_trough),
                bar_count=end - start + 1,
            )
        )
    return tuple(segments)


def _lock_state(direction: DivergenceDirection, degree: float | None) -> str:
    if degree is None:
        return "不可计算"
    if degree <= 0:
        return "DIF 已越过前峰，钝化失效"
    if degree < 0.10:
        return "容易消失"
    if degree <= 0.30:
        return "拉锯区"
    return "钝化锁死"


def _lock_degree(
    direction: DivergenceDirection,
    current_dif: float,
    previous: MacdSegment | None,
) -> float | None:
    if previous is None or current_dif == 0:
        return None
    if direction == DivergenceDirection.TOP:
        return (previous.dif_peak - current_dif) / abs(current_dif)
    return (current_dif - previous.dif_trough) / abs(current_dif)


def _top_signal(
    closes: Sequence[float],
    difs: Sequence[float],
    hists: Sequence[float],
    dates: Sequence[DateLike] | None,
    segments: tuple[MacdSegment, ...],
) -> DivergenceSignal:
    current = segments[-1] if segments else None
    previous = segments[-2] if len(segments) >= 2 else None
    previous2 = segments[-3] if len(segments) >= 3 else None
    latest_dif = difs[-1]
    latest_hist = hists[-1]
    previous_hist = hists[-2] if len(hists) >= 2 else 0.0
    bars_continuous = latest_hist > 0 and previous_hist > 0
    dif_still_trending = latest_dif >= difs[-2]

    price_new_extreme = bool(
        current and previous and current.highest_close > previous.highest_close
    )
    dif_diverged = bool(
        current
        and previous
        and current.dif_peak_normalized < previous.dif_peak_normalized
    )
    alternate_peak = bool(
        current
        and previous
        and previous2
        and current.highest_close > previous2.highest_close
        and previous2.highest_close > previous.highest_close
        and current.dif_peak_normalized < previous2.dif_peak_normalized
    )
    core = (price_new_extreme and dif_diverged) or alternate_peak
    active = core and bars_continuous and dif_still_trending
    status = (
        DivergenceStatus.ACTIVE
        if active
        else DivergenceStatus.PENDING
        if core
        else DivergenceStatus.NONE
    )

    if status == DivergenceStatus.ACTIVE:
        label = "顶部钝化（已亮）"
    elif status == DivergenceStatus.PENDING:
        label = "顶部钝化（待亮）"
    elif price_new_extreme and previous is not None and current is not None:
        if current.dif_peak_normalized >= previous.dif_peak_normalized:
            label = "无顶部钝化（DIF 同步创新高）"
        else:
            label = "无顶部钝化"
    else:
        label = "无顶部钝化"

    previous_ch1: float | None = None
    if current is not None:
        before_latest = closes[current.start_index : len(closes) - 1]
        if before_latest:
            previous_ch1 = max(before_latest)
        elif previous is not None:
            previous_ch1 = previous.highest_close
    structure_formed = bool(
        core
        and previous_ch1 is not None
        and latest_dif < difs[-2]
        and closes[-1] < previous_ch1
    )
    structure_invalidated = bool(
        price_new_extreme
        and current
        and previous
        and current.dif_peak_normalized >= previous.dif_peak_normalized
    )
    degree = _lock_degree(DivergenceDirection.TOP, latest_dif, previous)
    lock_state = _lock_state(DivergenceDirection.TOP, degree)

    reasons: list[str] = []
    if current is None or previous is None:
        reasons.append("金叉分段不足两段，不能比较顶部钝化")
    else:
        reasons.append(
            f"CH1 {current.highest_close:.3f} vs CH2 {previous.highest_close:.3f}"
        )
        reasons.append(
            f"MDIFH1 {current.dif_peak_normalized} vs MDIFH2 "
            f"{previous.dif_peak_normalized}"
        )
    reasons.append("红柱连续两根" if bars_continuous else "红柱未连续两根")
    reasons.append("DIF 仍在上行" if dif_still_trending else "DIF 未继续上行")
    if structure_formed:
        reasons.append("DIF 掉头且收盘跌破前一段 CH1，顶部结构形成")
    if structure_invalidated:
        reasons.append("DIF 已越过前峰，原顶部钝化失效")

    return DivergenceSignal(
        direction=DivergenceDirection.TOP,
        status=status,
        label=label,
        current=current,
        previous=previous,
        previous2=previous2,
        price_new_extreme=price_new_extreme,
        dif_diverged=dif_diverged,
        alternate_peak=alternate_peak,
        bars_continuous=bars_continuous,
        dif_still_trending=dif_still_trending,
        structure_formed=structure_formed,
        structure_invalidated=structure_invalidated,
        lock_degree=degree,
        lock_state=lock_state,
        reason="；".join(reasons),
        current_dif=latest_dif,
        current_price_anchor=current.highest_close if current else None,
        previous_price_anchor=previous.highest_close if previous else None,
        prior_peak_dif=previous.dif_peak if previous else None,
        prior_peak_normalized=(
            previous.dif_peak_normalized if previous else None
        ),
        current_peak_normalized=(
            current.dif_peak_normalized if current else None
        ),
        conditions=(
            price_new_extreme,
            dif_diverged or alternate_peak,
            bars_continuous,
            dif_still_trending,
        ),
    )


def _bottom_signal(
    closes: Sequence[float],
    difs: Sequence[float],
    hists: Sequence[float],
    dates: Sequence[DateLike] | None,
    segments: tuple[MacdSegment, ...],
) -> DivergenceSignal:
    del dates
    current = segments[-1] if segments else None
    previous = segments[-2] if len(segments) >= 2 else None
    previous2 = segments[-3] if len(segments) >= 3 else None
    latest_dif = difs[-1]
    latest_hist = hists[-1]
    previous_hist = hists[-2] if len(hists) >= 2 else 0.0
    bars_continuous = latest_hist < 0 and previous_hist < 0
    dif_still_trending = latest_dif <= difs[-2]

    price_new_extreme = bool(
        current and previous and current.lowest_close < previous.lowest_close
    )
    dif_diverged = bool(
        current
        and previous
        and current.dif_trough_normalized > previous.dif_trough_normalized
    )
    alternate_peak = bool(
        current
        and previous
        and previous2
        and current.lowest_close < previous2.lowest_close
        and previous2.lowest_close < previous.lowest_close
        and current.dif_trough_normalized > previous2.dif_trough_normalized
    )
    core = (price_new_extreme and dif_diverged) or alternate_peak
    active = core and bars_continuous and dif_still_trending
    status = (
        DivergenceStatus.ACTIVE
        if active
        else DivergenceStatus.PENDING
        if core
        else DivergenceStatus.NONE
    )

    if status == DivergenceStatus.ACTIVE:
        label = "底部钝化（已亮）"
    elif status == DivergenceStatus.PENDING:
        label = "底部钝化（待亮）"
    elif price_new_extreme and previous is not None and current is not None:
        if current.dif_trough_normalized <= previous.dif_trough_normalized:
            label = "无底部钝化（DIF 同步创新低）"
        else:
            label = "无底部钝化"
    else:
        label = "无底部钝化"

    previous_cl1: float | None = None
    if current is not None:
        before_latest = closes[current.start_index : len(closes) - 1]
        if before_latest:
            previous_cl1 = min(before_latest)
        elif previous is not None:
            previous_cl1 = previous.lowest_close
    structure_formed = bool(
        core
        and previous_cl1 is not None
        and latest_dif > difs[-2]
        and closes[-1] > previous_cl1
    )
    structure_invalidated = bool(
        price_new_extreme
        and current
        and previous
        and current.dif_trough_normalized <= previous.dif_trough_normalized
    )
    degree = _lock_degree(DivergenceDirection.BOTTOM, latest_dif, previous)
    lock_state = _lock_state(DivergenceDirection.BOTTOM, degree)

    reasons: list[str] = []
    if current is None or previous is None:
        reasons.append("死叉分段不足两段，不能比较底部钝化")
    else:
        reasons.append(
            f"CL1 {current.lowest_close:.3f} vs CL2 {previous.lowest_close:.3f}"
        )
        reasons.append(
            f"MDIFL1 {current.dif_trough_normalized} vs MDIFL2 "
            f"{previous.dif_trough_normalized}"
        )
    reasons.append("绿柱连续两根" if bars_continuous else "绿柱未连续两根")
    reasons.append("DIF 仍在下行" if dif_still_trending else "DIF 未继续下行")
    if structure_formed:
        reasons.append("DIF 掉头且收盘站上前一段 CL1，底部结构形成")
    if structure_invalidated:
        reasons.append("DIF 已跌破前谷，原底部钝化失效")

    return DivergenceSignal(
        direction=DivergenceDirection.BOTTOM,
        status=status,
        label=label,
        current=current,
        previous=previous,
        previous2=previous2,
        price_new_extreme=price_new_extreme,
        dif_diverged=dif_diverged,
        alternate_peak=alternate_peak,
        bars_continuous=bars_continuous,
        dif_still_trending=dif_still_trending,
        structure_formed=structure_formed,
        structure_invalidated=structure_invalidated,
        lock_degree=degree,
        lock_state=lock_state,
        reason="；".join(reasons),
        current_dif=latest_dif,
        current_price_anchor=current.lowest_close if current else None,
        previous_price_anchor=previous.lowest_close if previous else None,
        prior_peak_dif=previous.dif_trough if previous else None,
        prior_peak_normalized=(
            previous.dif_trough_normalized if previous else None
        ),
        current_peak_normalized=(
            current.dif_trough_normalized if current else None
        ),
        conditions=(
            price_new_extreme,
            dif_diverged or alternate_peak,
            bars_continuous,
            dif_still_trending,
        ),
    )


def analyze_divergence(
    closes: Sequence[float],
    difs: Sequence[float],
    deas: Sequence[float],
    hists: Sequence[float],
    dates: Sequence[DateLike] | None = None,
) -> DivergenceScan:
    """Analyse one timeframe without comparing it to another timeframe."""

    if not (len(closes) == len(difs) == len(deas) == len(hists)):
        raise ValueError("收盘价、DIF、DEA、柱长度必须一致。")
    if dates is not None and len(dates) != len(closes):
        raise ValueError("日期长度必须与行情长度一致。")
    if len(closes) < 2:
        empty_top = _empty_signal(DivergenceDirection.TOP)
        empty_bottom = _empty_signal(DivergenceDirection.BOTTOM)
        return DivergenceScan(
            top=empty_top,
            bottom=empty_bottom,
            primary=None,
            golden_segments=(),
            death_segments=(),
            latest_cross="数据不足",
            latest_cross_date=None,
        )

    events = _cross_events(difs, deas)
    golden_starts = [index for kind, index in events if kind == "golden"]
    death_starts = [index for kind, index in events if kind == "death"]
    golden_segments = _build_segments(
        golden_starts,
        DivergenceDirection.TOP,
        closes,
        difs,
        dates,
    )
    death_segments = _build_segments(
        death_starts,
        DivergenceDirection.BOTTOM,
        closes,
        difs,
        dates,
    )
    top = _top_signal(closes, difs, hists, dates, golden_segments)
    bottom = _bottom_signal(closes, difs, hists, dates, death_segments)

    primary: DivergenceSignal | None = None
    for signal in (top, bottom):
        if signal.status == DivergenceStatus.ACTIVE:
            primary = signal
            break
    if primary is None:
        for signal in (top, bottom):
            if signal.status == DivergenceStatus.PENDING:
                primary = signal
                break

    latest_cross = "无"
    latest_cross_date: DateLike | None = None
    if events:
        kind, index = events[-1]
        latest_cross = "金叉" if kind == "golden" else "死叉"
        latest_cross_date = _safe_date(dates, index)

    return DivergenceScan(
        top=top,
        bottom=bottom,
        primary=primary,
        golden_segments=golden_segments,
        death_segments=death_segments,
        latest_cross=latest_cross,
        latest_cross_date=latest_cross_date,
    )


def _empty_signal(
    direction: DivergenceDirection = DivergenceDirection.TOP,
) -> DivergenceSignal:
    return DivergenceSignal(
        direction=direction,
        status=DivergenceStatus.NONE,
        label="数据不足",
        current=None,
        previous=None,
        previous2=None,
        price_new_extreme=False,
        dif_diverged=False,
        alternate_peak=False,
        bars_continuous=False,
        dif_still_trending=False,
        structure_formed=False,
        structure_invalidated=False,
        lock_degree=None,
        lock_state="不可计算",
        reason="数据不足，不能判断钝化",
        current_dif=0.0,
        current_price_anchor=None,
        previous_price_anchor=None,
        prior_peak_dif=None,
        prior_peak_normalized=None,
        current_peak_normalized=None,
        conditions=(False, False, False, False),
    )


def scan_indicator_rows(rows: Sequence[object]) -> DivergenceScan:
    """Convenience adapter for ``IndicatorRow``-like objects."""

    closes = [float(getattr(row, "close")) for row in rows]
    difs = [float(getattr(row, "dif")) for row in rows]
    deas = [float(getattr(row, "dea")) for row in rows]
    hists = [float(getattr(row, "macd_hist")) for row in rows]
    dates = [getattr(row, "date") for row in rows]
    return analyze_divergence(closes, difs, deas, hists, dates)
