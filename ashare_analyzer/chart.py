"""Small dependency-free SVG candlestick chart."""

from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path
from typing import Sequence

from .analysis import AnalysisResult


WIDTH = 1200
HEIGHT = 720
LEFT = 64
RIGHT = 24
TOP = 72
PRICE_BOTTOM = 500
VOLUME_TOP = 540
VOLUME_BOTTOM = 660


def _x(index: int, count: int) -> float:
    usable = WIDTH - LEFT - RIGHT
    if count <= 1:
        return LEFT + usable / 2
    return LEFT + index * usable / (count - 1)


def _y(price: float, low: float, high: float) -> float:
    span = high - low
    if span <= 0:
        return (TOP + PRICE_BOTTOM) / 2
    return PRICE_BOTTOM - (price - low) / span * (PRICE_BOTTOM - TOP)


def render_svg(result: AnalysisResult, max_bars: int = 180) -> str:
    bars = result.bars[-max_bars:]
    rows = result.rows[-max_bars:]
    if not bars:
        raise ValueError("没有可绘制的 K 线。")
    low = min(bar.low for bar in bars)
    high = max(bar.high for bar in bars)
    for row in rows:
        for value in (row.short_low, row.long_low):
            if value is not None:
                low = min(low, value)
        for value in (row.short_high, row.long_high):
            if value is not None:
                high = max(high, value)
    pad = (high - low) * 0.05 or 1.0
    low -= pad
    high += pad
    count = len(bars)
    slot = (WIDTH - LEFT - RIGHT) / max(count, 1)
    body_width = max(1.5, min(7.0, slot * 0.62))
    max_volume = max((bar.volume for bar in bars), default=0) or 1.0

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}">',
        "<style>"
        "text{font-family:'Microsoft YaHei','Noto Sans CJK SC',sans-serif;fill:#263238}"
        ".muted{fill:#667085}.up{fill:#d64b4b}.down{fill:#2f8f63}"
        ".grid{stroke:#e6e8eb;stroke-width:1}.axis{stroke:#9aa3ad;stroke-width:1}"
        "</style>",
        '<rect width="100%" height="100%" fill="#fbfaf7"/>',
        f'<text x="{LEFT}" y="30" font-size="20" font-weight="700">'
        f"{escape(result.code)} {escape(result.name)} · 日线多空通道</text>",
        f'<text x="{LEFT}" y="52" class="muted" font-size="12">'
        f"数据截止 {bars[-1].date.isoformat()} · 最近 {count} 根 · "
        f"复权 {escape(result.adjust)} · 红色短多/绿色短空/粉色长多/蓝色长空</text>",
    ]

    for step in range(5):
        price = low + (high - low) * step / 4
        y = _y(price, low, high)
        parts.append(
            f'<line class="grid" x1="{LEFT}" y1="{y:.2f}" x2="{WIDTH - RIGHT}" y2="{y:.2f}"/>'
        )
        parts.append(
            f'<text x="{LEFT - 8}" y="{y + 4:.2f}" text-anchor="end" '
            f'class="muted" font-size="11">{price:.2f}</text>'
        )

    # Candles.
    for index, (bar, row) in enumerate(zip(bars, rows)):
        x = _x(index, count)
        up = bar.close >= bar.open
        color = "#d64b4b" if up else "#2f8f63"
        y_high = _y(bar.high, low, high)
        y_low = _y(bar.low, low, high)
        y_open = _y(bar.open, low, high)
        y_close = _y(bar.close, low, high)
        body_top = min(y_open, y_close)
        body_height = max(1.0, abs(y_close - y_open))
        parts.append(
            f'<line x1="{x:.2f}" y1="{y_high:.2f}" x2="{x:.2f}" y2="{y_low:.2f}" '
            f'stroke="{color}" stroke-width="1"/>'
        )
        parts.append(
            f'<rect x="{x - body_width / 2:.2f}" y="{body_top:.2f}" '
            f'width="{body_width:.2f}" height="{body_height:.2f}" fill="{color}"/>'
        )
        volume_height = bar.volume / max_volume * (VOLUME_BOTTOM - VOLUME_TOP)
        parts.append(
            f'<rect x="{x - body_width / 2:.2f}" '
            f'y="{VOLUME_BOTTOM - volume_height:.2f}" width="{body_width:.2f}" '
            f'height="{volume_height:.2f}" fill="{color}" opacity="0.55"/>'
        )

    def line(points: list[tuple[float, float]], color: str, width: float = 1.6) -> None:
        valid = [(x, y) for x, y in points if y is not None]
        if len(valid) < 2:
            return
        path = " ".join(
            f"{'M' if index == 0 else 'L'}{x:.2f},{y:.2f}"
            for index, (x, y) in enumerate(valid)
        )
        parts.append(
            f'<path d="{path}" fill="none" stroke="{color}" '
            f'stroke-width="{width}" stroke-linejoin="round"/>'
        )

    for attr, color in (
        ("short_high", "#d64b4b"),
        ("short_low", "#2f8f63"),
        ("long_high", "#c77a9b"),
        ("long_low", "#3976b8"),
    ):
        points = [
            (x, _y(value, low, high))
            for index, row in enumerate(rows)
            if (value := getattr(row, attr)) is not None
            for x in [_x(index, count)]
        ]
        line(points, color, 1.5)

    parts.extend(
        [
            f'<line class="axis" x1="{LEFT}" y1="{PRICE_BOTTOM}" x2="{WIDTH - RIGHT}" y2="{PRICE_BOTTOM}"/>',
            f'<text x="{LEFT}" y="{VOLUME_TOP - 12}" class="muted" font-size="11">成交量</text>',
            f'<line class="axis" x1="{LEFT}" y1="{VOLUME_BOTTOM}" x2="{WIDTH - RIGHT}" y2="{VOLUME_BOTTOM}"/>',
        ]
    )
    label_indices = sorted({0, count // 3, count * 2 // 3, count - 1})
    for index in label_indices:
        parts.append(
            f'<text x="{_x(index, count):.2f}" y="{VOLUME_BOTTOM + 22}" '
            f'text-anchor="middle" class="muted" font-size="10">'
            f"{bars[index].date.isoformat()[5:]}</text>"
        )
    parts.append("</svg>")
    return "\n".join(parts)


def save_svg(result: AnalysisResult, path: str | Path, max_bars: int = 180) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_svg(result, max_bars), encoding="utf-8")
    return output
