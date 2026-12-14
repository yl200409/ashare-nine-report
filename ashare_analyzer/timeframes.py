"""Aggregate bars across timeframes without look-ahead."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, time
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


SESSION_30M_TIMES: tuple[time, ...] = (
    time(10, 0),
    time(10, 30),
    time(11, 0),
    time(11, 30),
    time(13, 30),
    time(14, 0),
    time(14, 30),
    time(15, 0),
)


def _as_datetime(bar: Bar, label: str) -> datetime:
    if not isinstance(bar.date, datetime):
        raise ValueError(f"{label} 需要带时间的 30 分钟 K 线。")
    return bar.date


def _intraday_map(
    bars: Sequence[Bar], label: str
) -> OrderedDict[date, dict[time, Bar]]:
    result: OrderedDict[date, dict[time, Bar]] = OrderedDict()
    for bar in bars:
        moment = _as_datetime(bar, label)
        day = moment.date()
        clock = moment.time().replace(second=0, microsecond=0)
        day_map = result.setdefault(day, {})
        if clock in day_map:
            raise ValueError(f"{label} 在 {day} {clock} 存在重复 K 线。")
        day_map[clock] = bar
    return result


def validate_30m_session(bars: Sequence[Bar]) -> list[str]:
    """Return disclosure strings for incomplete or unexpected 30m sessions."""

    warnings: list[str] = []
    grouped = _intraday_map(bars, "30 分钟")
    expected = set(SESSION_30M_TIMES)
    for day, day_map in grouped.items():
        missing = sorted(expected - set(day_map))
        extra = sorted(set(day_map) - expected)
        if missing:
            warnings.append(
                f"{day.isoformat()} 缺少 30 分钟 K 线："
                + "、".join(value.strftime("%H:%M") for value in missing)
            )
        if extra:
            warnings.append(
                f"{day.isoformat()} 存在非标准 30 分钟时间戳："
                + "、".join(value.strftime("%H:%M") for value in extra)
            )
    return warnings


def _merge_group(group: Sequence[Bar], label: str) -> Bar:
    if not group:
        raise ValueError(f"{label} 聚合组为空。")
    amount = (
        sum(float(item.amount) for item in group)
        if all(item.amount is not None for item in group)
        else None
    )
    return Bar(
        date=group[-1].date,
        open=group[0].open,
        high=max(item.high for item in group),
        low=min(item.low for item in group),
        close=group[-1].close,
        volume=sum(item.volume for item in group),
        amount=amount,
    )


def _aggregate_30m_groups(
    bars: Sequence[Bar],
    groups: Sequence[Sequence[time]],
    label: str,
) -> list[Bar]:
    """Aggregate fixed intraday groups, dropping incomplete final groups."""

    grouped = _intraday_map(bars, "30 分钟")
    result: list[Bar] = []
    for day, day_map in grouped.items():
        for clocks in groups:
            if not all(clock in day_map for clock in clocks):
                continue
            result.append(_merge_group([day_map[clock] for clock in clocks], label))
    return result


def aggregate_30m_to_60m(bars: Sequence[Bar]) -> list[Bar]:
    """60m ends at 10:30 / 11:30 / 14:00 / 15:00."""

    return _aggregate_30m_groups(
        bars,
        (
            (time(10, 0), time(10, 30)),
            (time(11, 0), time(11, 30)),
            (time(13, 30), time(14, 0)),
            (time(14, 30), time(15, 0)),
        ),
        "60 分钟",
    )


def aggregate_30m_to_90m(bars: Sequence[Bar]) -> list[Bar]:
    """90m uses the fixed 11:00 / 14:00 / 15:00 cut points.

    The third bar intentionally contains only 14:30 and 15:00.  This is the
    session-aware convention required by the rule set; do not replace it with
    a naive every-three-30m-bars grouping.
    """

    return _aggregate_30m_groups(
        bars,
        (
            (time(10, 0), time(10, 30), time(11, 0)),
            (time(11, 30), time(13, 30), time(14, 0)),
            (time(14, 30), time(15, 0)),
        ),
        "90 分钟",
    )


def aggregate_30m_to_120m(bars: Sequence[Bar]) -> list[Bar]:
    """Fallback 120m aggregation from 4×30m bars, one group per half-day."""

    return _aggregate_30m_groups(
        bars,
        (
            (time(10, 0), time(10, 30), time(11, 0), time(11, 30)),
            (time(13, 30), time(14, 0), time(14, 30), time(15, 0)),
        ),
        "120 分钟",
    )
