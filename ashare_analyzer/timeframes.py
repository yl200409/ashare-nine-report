"""Aggregate bars across timeframes without look-ahead."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime
from typing import Sequence

from .models import Bar


def aggregate_weekly(bars: Sequence[Bar]) -> list[Bar]:
    """Aggregate by ISO week using only observed trading days.

    The final week may be incomplete.  Callers that need confirmed weekly
    signals should use complete_weeks().
    """

    groups: OrderedDict[tuple[int, int], list[Bar]] = OrderedDict()
    for bar in bars:
        iso = bar.date.isocalendar()
        groups.setdefault((iso.year, iso.week), []).append(bar)

    result: list[Bar] = []
    for group in groups.values():
        group.sort(key=lambda item: item.date)
        amount = None
        if all(item.amount is not None for item in group):
            amount = sum(float(item.amount) for item in group)
        result.append(
            Bar(
                date=group[-1].date,
                open=group[0].open,
                high=max(item.high for item in group),
                low=min(item.low for item in group),
                close=group[-1].close,
                volume=sum(item.volume for item in group),
                amount=amount,
            )
        )
    return result


def complete_weeks(weekly: Sequence[Bar], daily_last: date) -> list[Bar]:
    """Drop the current ISO week when daily data has not reached Friday."""

    if not weekly:
        return []
    last = weekly[-1]
    last_iso = last.date.isocalendar()
    daily_iso = daily_last.isocalendar()
    if (last_iso.year, last_iso.week) == (daily_iso.year, daily_iso.week):
        return list(weekly[:-1])
    return list(weekly)


def aggregate_bars(
    bars: Sequence[Bar],
    group_size: int,
    label: str,
) -> list[Bar]:
    """Aggregate ordered intraday bars, dropping an incomplete final group."""

    if group_size <= 0:
        raise ValueError("group_size 必须为正整数。")
    if not bars:
        return []
    ordered = sorted(bars, key=lambda item: item.date)
    if any(isinstance(item.date, datetime) for item in ordered):
        if not all(isinstance(item.date, datetime) for item in ordered):
            raise ValueError("日内聚合不能混用日期和日期时间。")
        current_date = ordered[0].date.date()
        morning = [
            item for item in ordered
            if item.date.date() == current_date and item.date.hour < 12
        ]
        afternoon = [
            item for item in ordered
            if item.date.date() == current_date and item.date.hour >= 12
        ]
        if group_size in {3, 4} and morning and afternoon:
            raise ValueError(
                f"{label} 聚合不能跨越午间休市；请按上午/下午分组后分别聚合。"
            )
    result: list[Bar] = []
    complete_count = len(ordered) // group_size
    for group_index in range(complete_count):
        group = ordered[group_index * group_size : (group_index + 1) * group_size]
        amount = (
            sum(float(item.amount) for item in group)
            if all(item.amount is not None for item in group)
            else None
        )
        result.append(
            Bar(
                date=group[-1].date,
                open=group[0].open,
                high=max(item.high for item in group),
                low=min(item.low for item in group),
                close=group[-1].close,
                volume=sum(item.volume for item in group),
                amount=amount,
            )
        )
    if not result:
        raise ValueError(f"{label} 没有完整聚合组。")
    return result
