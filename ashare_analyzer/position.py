"""Separate market, trend, structure and stock position constraints."""

from __future__ import annotations

from dataclasses import dataclass, field


MARKET_ZONES = {
    "above_all": 80,
    "long_up_short_down": 60,
    "short_up_long_down": 40,
    "short_down_long_up": 20,
    "below_all": 0,
    "mixed": 20,
    "insufficient_data": 0,
}


@dataclass(frozen=True)
class PositionInputs:
    market_zone: str
    market_cap_pct: int
    trend_base_pct: int
    structure_cap_pct: int
    fundamental_adjustment_pct: int
    single_stock_cap_pct: int = 30


@dataclass(frozen=True)
class PositionResult:
    execution_pct: int
    binding_constraint: str
    components: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketCapResult:
    zone: str
    cap_pct: int
    basis: str


def _validate_pct(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} 必须是整数百分比。")
    if value < 0 or value > 100:
        raise ValueError(f"{name} 必须在 0 到 100 之间。")


def calculate_position(inputs: PositionInputs) -> PositionResult:
    if inputs.market_zone not in MARKET_ZONES:
        raise ValueError(f"未知大盘区域：{inputs.market_zone}")
    values = {
        "market": inputs.market_cap_pct,
        "trend": inputs.trend_base_pct,
        "structure": inputs.structure_cap_pct,
        "fundamental": inputs.fundamental_adjustment_pct,
        "single_stock": inputs.single_stock_cap_pct,
    }
    for name, value in values.items():
        _validate_pct(name, value)

    execution = min(values.values())
    binding = next(name for name, value in values.items() if value == execution)
    return PositionResult(
        execution_pct=execution,
        binding_constraint=binding,
        components=values,
    )


def market_cap_from_channel(
    close: float,
    short_high: float,
    short_low: float,
    long_high: float,
    long_low: float,
) -> MarketCapResult:
    """Translate index position relative to four channel lines into a cap."""

    values = (close, short_high, short_low, long_high, long_low)
    if any(value <= 0 for value in values):
        raise ValueError("指数与通道价格必须为正数。")
    if close > short_high and close > long_high:
        return MarketCapResult("above_all", 80, "指数高于短线多与长线多")
    if close < short_low and close < long_low:
        return MarketCapResult("below_all", 0, "指数低于短线空与长线空")
    if close > short_high and close < long_high:
        return MarketCapResult(
            "short_up_long_down", 40, "指数在短线多上方、长线多下方"
        )
    if close > long_high and close < short_high:
        return MarketCapResult(
            "long_up_short_down", 60, "指数在长线多上方、短线多下方"
        )
    if close < short_low and close > long_low:
        return MarketCapResult(
            "short_down_long_up", 20, "指数在长线空上方、短线空下方"
        )
    return MarketCapResult("mixed", 20, "指数位于四线交错区")
