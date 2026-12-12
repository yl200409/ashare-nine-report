"""Deterministic technical indicators with no look-ahead."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from statistics import pstdev
from typing import Iterable, Sequence

from .models import Bar


@dataclass(frozen=True)
class IndicatorRow:
    date: date
    close: float
    short_high: float | None
    short_low: float | None
    long_high: float | None
    long_low: float | None
    ema5: float | None
    ema10: float | None
    ema20: float | None
    ema60: float | None
    dif: float | None
    dea: float | None
    macd_hist: float | None
    volume_ma5: float | None
    volume_ma10: float | None
    volume_ratio: float | None
    volatility20: float | None
    atr14: float | None
    nine_up: int
    nine_down: int
    nine_up_active: bool
    nine_down_active: bool


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """Standard EMA seeded by the first value (common charting convention)."""

    if period <= 0:
        raise ValueError("period must be positive")
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    result: list[float | None] = [None] * len(values)
    current = float(values[0])
    result[0] = current
    for index in range(1, len(values)):
        current = alpha * float(values[index]) + (1.0 - alpha) * current
        result[index] = current
    return result


def sma(values: Sequence[float], period: int) -> list[float | None]:
    if period <= 0:
        raise ValueError("period must be positive")
    result: list[float | None] = [None] * len(values)
    running = 0.0
    for index, value in enumerate(values):
        running += value
        if index >= period:
            running -= values[index - period]
        if index >= period - 1:
            result[index] = running / period
    return result


def rolling_std(values: Sequence[float], period: int) -> list[float | None]:
    if period <= 1:
        raise ValueError("period must be greater than one")
    result: list[float | None] = [None] * len(values)
    for index in range(period - 1, len(values)):
        result[index] = pstdev(values[index - period + 1 : index + 1])
    return result


def true_range(current: Bar, previous: Bar | None) -> float:
    if previous is None:
        return current.high - current.low
    return max(
        current.high - current.low,
        abs(current.high - previous.close),
        abs(current.low - previous.close),
    )


def atr(bars: Sequence[Bar], period: int = 14) -> list[float | None]:
    """Wilder ATR, warmed up only after a complete period."""

    if period <= 0:
        raise ValueError("period must be positive")
    result: list[float | None] = [None] * len(bars)
    if not bars:
        return result
    ranges = [
        true_range(bar, bars[index - 1] if index else None)
        for index, bar in enumerate(bars)
    ]
    if len(ranges) < period:
        return result
    current = sum(ranges[:period]) / period
    result[period - 1] = current
    for index in range(period, len(ranges)):
        current = (current * (period - 1) + ranges[index]) / period
        result[index] = current
    return result


def nine_turn(closes: Sequence[float]) -> tuple[list[int], list[int]]:
    """Return (up_count, down_count) for the original four-bar comparison.

    Up count increments only when close > close[-4]; down count increments
    only when close < close[-4].  A failed comparison resets that side to 0.
    Counts beyond nine restart at one, so 9 is a completed sequence, not a
    permanent state.
    """

    up = [0] * len(closes)
    down = [0] * len(closes)
    for index in range(4, len(closes)):
        up_count = up[index - 1] + 1 if closes[index] > closes[index - 4] else 0
        down_count = down[index - 1] + 1 if closes[index] < closes[index - 4] else 0
        # A completed 9/9 is valid for one bar.  If the condition persists,
        # start a fresh sequence at 1 instead of erasing it to zero.
        up[index] = 1 if up_count > 9 else up_count
        down[index] = 1 if down_count > 9 else down_count
    return up, down


def _channel_state(close: float, short_high: float, short_low: float,
                   long_high: float, long_low: float) -> str:
    if close > short_high and close > long_high:
        return "above_both"
    if close < short_low and close < long_low:
        return "below_both"
    if close > long_high and close < short_high:
        return "long_up_short_down"
    if close > short_high and close < long_high:
        return "short_up_long_down"
    if close < short_low and close > long_low:
        return "short_down_long_up"
    return "crossed"


def channel_state(row: IndicatorRow) -> str:
    values = (
        row.short_high,
        row.short_low,
        row.long_high,
        row.long_low,
    )
    if any(value is None for value in values):
        return "insufficient_data"
    return _channel_state(
        row.close,
        float(row.short_high),
        float(row.short_low),
        float(row.long_high),
        float(row.long_low),
    )


def calculate_indicators(bars: Sequence[Bar]) -> list[IndicatorRow]:
    """Calculate all indicators using current/past rows only."""

    if not bars:
        return []
    closes = [bar.close for bar in bars]
    highs = [bar.high for bar in bars]
    lows = [bar.low for bar in bars]
    volumes = [bar.volume for bar in bars]

    short_high = ema(highs, 25)
    short_low = ema(lows, 25)
    long_high = ema(highs, 90)
    long_low = ema(lows, 90)
    ema5 = ema(closes, 5)
    ema10 = ema(closes, 10)
    ema20 = ema(closes, 20)
    ema60 = ema(closes, 60)
    dif_values = [
        (ema12_value - ema26_value)
        for ema12_value, ema26_value in zip(ema(closes, 12), ema(closes, 26))
    ]
    dea_values = ema(dif_values, 9)
    macd_hist = [
        2.0 * (dif_value - dea_value)
        for dif_value, dea_value in zip(dif_values, dea_values)
    ]
    volume_ma5 = sma(volumes, 5)
    volume_ma10 = sma(volumes, 10)
    volume_ratio = [
        None if ma5 is None or ma10 is None or ma10 == 0 else ma5 / ma10
        for ma5, ma10 in zip(volume_ma5, volume_ma10)
    ]
    returns = [0.0] * len(bars)
    for index in range(1, len(bars)):
        returns[index] = closes[index] / closes[index - 1] - 1.0
    volatility20 = rolling_std(returns, 20)
    atr14 = atr(bars, 14)
    nine_up, nine_down = nine_turn(closes)

    rows: list[IndicatorRow] = []
    for index, bar in enumerate(bars):
        rows.append(
            IndicatorRow(
                date=bar.date,
                close=bar.close,
                short_high=short_high[index],
                short_low=short_low[index],
                long_high=long_high[index],
                long_low=long_low[index],
                ema5=ema5[index],
                ema10=ema10[index],
                ema20=ema20[index],
                ema60=ema60[index],
                dif=dif_values[index],
                dea=dea_values[index],
                macd_hist=macd_hist[index],
                volume_ma5=volume_ma5[index],
                volume_ma10=volume_ma10[index],
                volume_ratio=volume_ratio[index],
                volatility20=volatility20[index],
                atr14=atr14[index],
                nine_up=nine_up[index],
                nine_down=nine_down[index],
                nine_up_active=nine_up[index] == 9,
                nine_down_active=nine_down[index] == 9,
            )
        )
    return rows


def slope_pct(values: Sequence[float | None], lookback: int = 5) -> float | None:
    """Percent slope from the value `lookback` bars ago to the latest value."""

    if len(values) <= lookback:
        return None
    current = values[-1]
    previous = values[-1 - lookback]
    if current is None or previous is None or previous == 0:
        return None
    return current / previous - 1.0


def percentile_rank(values: Sequence[float], value: float) -> float:
    if not values:
        raise ValueError("values cannot be empty")
    count = sum(1 for item in values if item <= value)
    return count / len(values)


def finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)
