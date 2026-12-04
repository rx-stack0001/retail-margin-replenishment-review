"""Dependency-free SVG charts for the static report.

Every chart is plain SVG plus a small shared script (in the page template) for tooltips, so the
report works offline, loads fast and needs no third-party JavaScript. Conventions:

- colours come from CSS custom properties, so light and dark themes swap in one place;
- marks are thin (2px lines, bars 16-24px thick with 4px rounded data ends);
- every chart has a hover/focus layer and a table view (rendered by the page template);
- all text from the data is escaped here, and tooltips are filled with ``textContent``.
"""

from __future__ import annotations

import html
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

Formatter = Callable[[float], str]

FULL_WIDTH = 960  # viewBox width of a chart that spans the page (about 1:1 on desktop)
HALF_WIDTH = 460  # viewBox width of a chart in a two-column row
CHAR_WIDTH = 7.0  # average width of a 12px label character, for layout estimates


@dataclass(frozen=True)
class LineSeries:
    name: str
    values: Sequence[float | None]
    color: str  # a CSS colour expression such as "var(--series-1)"
    dashed: bool = False
    band: tuple[Sequence[float | None], Sequence[float | None]] | None = None
    end_label: bool = True


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def nice_ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    """Round, evenly spaced ticks that cover [lo, hi]."""
    if not math.isfinite(lo) or not math.isfinite(hi):
        raise ValueError("Tick bounds must be finite")
    if hi <= lo:
        hi = lo + (abs(lo) or 1.0)
    raw = (hi - lo) / max(count - 1, 1)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    start = math.floor(lo / step) * step
    intervals = max(1, math.ceil((hi - start) / step - 1e-9))  # last tick reaches hi
    return [round(start + i * step, 10) for i in range(intervals + 1)]


# ----------------------------------------------------------------------------- SVG pieces
def _svg_open(width: int, height: int, label: str) -> str:
    return (
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{esc(label)}" preserveAspectRatio="xMidYMid meet">'
    )


def _line(cls: str, x1: float, y1: float, x2: float, y2: float) -> str:
    return f'<line class="{cls}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}"/>'


def _text(cls: str, x: float, y: float, text: str, anchor: str | None = None) -> str:
    align = f' text-anchor="{anchor}"' if anchor else ""
    return f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}"{align}>{esc(text)}</text>'


def _y_grid(
    ticks: Sequence[float], left: float, right: float, y: Callable[[float], float], fmt: Formatter
) -> list[str]:
    return [
        _line("grid", left, y(t), right, y(t)) + _text("tick", left - 8, y(t) + 4, fmt(t), "end")
        for t in ticks
    ]


def _hover_layer(
    label: str, payload: dict[str, Any], left: float, top: float, width: float, height: float
) -> str:
    """Crosshair plus an invisible, focusable zone; the page script reads ``data-series``."""
    payload = {**payload, "top": top}  # lets keyboard focus place the tooltip
    return (
        f'<line class="crosshair" x1="0" x2="0" y1="{top}" y2="{top + height}" '
        'visibility="hidden"/>'
        f'<rect class="hover-zone" x="{left}" y="{top}" width="{width}" height="{height}" '
        f'tabindex="0" aria-label="{esc(label)}: use the arrow keys to read values" '
        f"data-series='{esc(json.dumps(payload))}'/>"
    )


def _path(points: Sequence[tuple[float, float] | None]) -> str:
    parts, pen_down = [], False
    for point in points:
        if point is None:
            pen_down = False
            continue
        x, y = point
        parts.append(f"{'L' if pen_down else 'M'}{x:.1f} {y:.1f}")
        pen_down = True
    return " ".join(parts)


def _spread_labels(
    labels: Sequence[tuple[float, float, str]], gap: float = 15.0
) -> list[tuple[float, float, str]]:
    """Drop labels that repeat a neighbour's text and push the rest apart vertically."""
    placed: list[tuple[float, float, str]] = []
    for x, y, text in sorted(labels, key=lambda item: item[1]):
        if placed and abs(placed[-1][1] - y) < gap:
            if placed[-1][2] == text:
                continue  # two series end on the same value: one label is enough
            y = placed[-1][1] + gap
        placed.append((x, y, text))
    return placed


def _bar_path(x0: float, x1: float, y: float, thickness: float, radius: float = 4.0) -> str:
    """A horizontal bar: square at the baseline (x0), rounded at the data end (x1)."""
    r = min(radius, abs(x1 - x0) / 2, thickness / 2)
    top, bottom = y - thickness / 2, y + thickness / 2
    tip = x1 - r if x1 >= x0 else x1 + r
    return (
        f"M{x0:.1f} {top:.1f}H{tip:.1f}Q{x1:.1f} {top:.1f} {x1:.1f} {top + r:.1f}"
        f"V{bottom - r:.1f}Q{x1:.1f} {bottom:.1f} {tip:.1f} {bottom:.1f}H{x0:.1f}Z"
    )


def _column_path(x: float, width: float, y_from: float, y_to: float, round_top: bool) -> str:
    """A vertical bar between two levels with the data end rounded (top or bottom)."""
    top, bottom = min(y_from, y_to), max(y_from, y_to)
    r = min(4.0, width / 2, (bottom - top) / 2)
    left, right = x - width / 2, x + width / 2
    if round_top:
        return (
            f"M{left:.1f} {bottom:.1f}V{top + r:.1f}"
            f"Q{left:.1f} {top:.1f} {left + r:.1f} {top:.1f}H{right - r:.1f}"
            f"Q{right:.1f} {top:.1f} {right:.1f} {top + r:.1f}V{bottom:.1f}Z"
        )
    return (
        f"M{left:.1f} {top:.1f}V{bottom - r:.1f}"
        f"Q{left:.1f} {bottom:.1f} {left + r:.1f} {bottom:.1f}H{right - r:.1f}"
        f"Q{right:.1f} {bottom:.1f} {right:.1f} {bottom - r:.1f}V{top:.1f}Z"
    )


# ----------------------------------------------------------------------------- charts
def line_chart(
    label: str,
    x_labels: Sequence[str],
    series: Sequence[LineSeries],
    *,
    value_format: Formatter,
    tick_format: Formatter,
    tick_every: int = 3,
    height: int = 300,
    width: int = FULL_WIDTH,
    zero_based: bool = False,
) -> str:
    """Multi-series line chart with optional bands, end labels and a crosshair hover layer."""
    left, right, top, bottom = 64, 80, 14, 34
    plot_w, plot_h = width - left - right, height - top - bottom
    values = [v for s in series for v in s.values if v is not None]
    for s in series:
        if s.band:
            values += [v for v in (*s.band[0], *s.band[1]) if v is not None]
    lo, hi = (0.0 if zero_based else min(values)), max(values)
    pad = (hi - lo) * 0.04
    ticks = nice_ticks(lo if zero_based else lo - pad, hi + pad)
    if zero_based:
        ticks = [t for t in ticks if t >= 0]
    y0, y1 = ticks[0], ticks[-1]
    n = len(x_labels)
    xs = [left + (i * plot_w / (n - 1) if n > 1 else plot_w / 2) for i in range(n)]

    def y(v: float) -> float:
        return top + plot_h - (v - y0) / (y1 - y0) * plot_h

    out = [_svg_open(width, height, label)]
    out += _y_grid(ticks, left, left + plot_w, y, tick_format)
    out.append(_line("axis", left, top + plot_h, left + plot_w, top + plot_h))
    out += [
        _text("tick", xs[i], top + plot_h + 20, x_labels[i], "middle")
        for i in range(0, n, max(tick_every, 1))
    ]
    for s in series:
        if not s.band:
            continue
        upper = [(xs[i], y(v)) for i, v in enumerate(s.band[1]) if v is not None]
        lower = [(xs[i], y(v)) for i, v in enumerate(s.band[0]) if v is not None]
        if upper and lower:
            polygon = " ".join(f"{px:.1f},{py:.1f}" for px, py in upper + lower[::-1])
            out.append(f'<polygon class="band" points="{polygon}" style="fill:{s.color}"/>')
    labels: list[tuple[float, float, str]] = []  # (x, y, text) of end labels
    for s in series:
        points = [None if v is None else (xs[i], y(v)) for i, v in enumerate(s.values)]
        dash = ' stroke-dasharray="5 4"' if s.dashed else ""
        out.append(f'<path class="line" d="{_path(points)}" style="stroke:{s.color}"{dash}/>')
        last = max((i for i, v in enumerate(s.values) if v is not None), default=None)
        end = s.values[last] if last is not None else None
        if last is None or end is None or not s.end_label:
            continue
        out.append(
            f'<circle class="dot" cx="{xs[last]:.1f}" cy="{y(end):.1f}" r="4" '
            f'style="fill:{s.color}"/>'
        )
        labels.append((xs[last] + 9, y(end) + 4, value_format(end)))
    out += [_text("end-label", x, ly, text) for x, ly, text in _spread_labels(labels)]
    payload = {
        "labels": list(x_labels),
        "xs": [round(x, 1) for x in xs],
        "series": [
            {
                "name": s.name,
                "color": s.color,
                "values": [None if v is None else value_format(v) for v in s.values],
            }
            for s in series
        ],
    }
    out.append(_hover_layer(label, payload, left, top, plot_w, plot_h))
    out.append("</svg>")
    return "".join(out)


def curve_chart(
    label: str,
    xs: Sequence[float],
    ys: Sequence[float],
    *,
    marker: tuple[float, float, str] | None = None,
    width: int = HALF_WIDTH,
    height: int = 320,
    x_title: str = "",
    y_title: str = "",
) -> str:
    """Cumulative-share curve on a 0-100% square, with the equal-share diagonal for reference."""
    left, right, top, bottom = 62, 16, 14, 48
    plot_w, plot_h = width - left - right, height - top - bottom

    def px(v: float) -> float:
        return left + v * plot_w

    def py(v: float) -> float:
        return top + plot_h - v * plot_h

    out = [_svg_open(width, height, label)]
    for t in (0, 0.2, 0.4, 0.6, 0.8, 1.0):
        out.append(_line("grid", left, py(t), left + plot_w, py(t)))
        out.append(_text("tick", left - 8, py(t) + 4, f"{t:.0%}", "end"))
        out.append(_text("tick", px(t), top + plot_h + 18, f"{t:.0%}", "middle"))
    out.append(_line("reference", px(0), py(0), px(1), py(1)))
    out.append(_text("note", px(0.6), py(0.5), "Equal share"))
    curve = [(px(x), py(v)) for x, v in zip(xs, ys, strict=True)]
    out.append(f'<path class="line" d="{_path(curve)}" style="stroke:var(--series-1)"/>')
    if marker:
        mx, my, text = marker
        out.append(_line("guide", px(mx), py(0), px(mx), py(my)))
        out.append(_line("guide", px(0), py(my), px(mx), py(my)))
        out.append(
            f'<circle class="dot" cx="{px(mx):.1f}" cy="{py(my):.1f}" r="5" '
            'style="fill:var(--series-1)"/>'
        )
        out.append(_text("end-label", px(mx) + 10, py(my) + 18, text))
    middle = top + plot_h / 2
    out.append(_text("axis-title", left + plot_w / 2, height - 6, x_title, "middle"))
    out.append(
        f'<text class="axis-title" x="12" y="{middle:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 12 {middle:.1f})">{esc(y_title)}</text>'
    )
    share = {"name": "Share of margin", "color": "var(--series-1)"}
    payload = {
        "labels": [f"Top {x:.0%} of SKUs" for x in xs],
        "xs": [round(px(x), 1) for x in xs],
        "series": [{**share, "values": [f"{v:.1%}" for v in ys]}],
    }
    out.append(_hover_layer(label, payload, left, top, plot_w, plot_h))
    out.append("</svg>")
    return "".join(out)


def hbar_chart(
    label: str,
    labels: Sequence[str],
    values: Sequence[float],
    *,
    value_format: Formatter,
    notes: Sequence[str] | None = None,
    highlight: int | None = None,
    width: int = FULL_WIDTH,
    label_width: int | None = None,
) -> str:
    """Ranked horizontal bars in one hue; optionally one bar emphasised, the rest muted."""
    row, thickness, top = 28, 16, 8
    height = top + row * len(labels) + 8
    if label_width is None:
        label_width = int(max(len(str(name)) for name in labels) * CHAR_WIDTH) + 16
    texts = [value_format(v) + (f" · {notes[i]}" if notes else "") for i, v in enumerate(values)]
    value_space = int(max(len(t) for t in texts) * CHAR_WIDTH) + 16
    plot_w = max(width - label_width - value_space, 40)
    hi = max(max(values), 0.0) or 1.0

    def x(v: float) -> float:
        return label_width + max(v, 0.0) / hi * plot_w

    out = [
        _svg_open(width, height, label),
        _line("axis", label_width, top, label_width, height - 8),
    ]
    for i, (name, v) in enumerate(zip(labels, values, strict=True)):
        cy = top + row * i + row / 2
        color = "var(--muted)" if highlight is not None and i != highlight else "var(--series-1)"
        out.append(_text("cat", label_width - 10, cy + 4, name, "end"))
        out.append(
            f'<path class="mark bar" d="{_bar_path(label_width, x(v), cy, thickness)}" '
            f'style="fill:{color}" tabindex="0" data-tip-label="{esc(name)}" '
            f'data-tip-value="{esc(texts[i])}"/>'
        )
        out.append(_text("value", x(v) + 8, cy + 4, texts[i]))
    out.append("</svg>")
    return "".join(out)


def waterfall_chart(
    label: str,
    steps: Sequence[tuple[str, float, str]],
    *,
    value_format: Formatter,
    tick_format: Formatter,
    width: int = FULL_WIDTH,
    height: int = 340,
) -> str:
    """Bridge chart. ``steps`` are (label, amount, kind) with kind in total | change.

    Totals are drawn from the bottom of a truncated axis (marked with a break glyph) so the
    changes stay readable; exact values are in the labels, tooltips and table view.
    """
    left, right, top, bottom = 64, 16, 20, 52
    plot_w, plot_h = width - left - right, height - top - bottom
    running, spans = 0.0, []
    for _name, amount, kind in steps:
        start = 0.0 if kind == "total" else running
        running = amount if kind == "total" else running + amount
        spans.append((start, running))
    levels = [v for span in spans for v in span if v != 0.0]
    lo, hi = min(levels), max(levels)
    pad = (hi - lo) * 0.25 or abs(hi) * 0.05
    ticks = nice_ticks(lo - pad, hi + pad * 0.4)
    y0, y1 = ticks[0], ticks[-1]

    def y(v: float) -> float:
        clamped = min(max(v, y0), y1)
        return top + plot_h - (clamped - y0) / (y1 - y0) * plot_h

    band = plot_w / len(steps)
    bar_w = min(24.0, band * 0.5)
    base = float(top + plot_h)
    out = [_svg_open(width, height, label)]
    out += _y_grid(ticks, left, left + plot_w, y, tick_format)
    out.append(_line("axis", left, base, left + plot_w, base))
    previous_end: tuple[float, float] | None = None
    for i, ((name, amount, kind), (start, end)) in enumerate(zip(steps, spans, strict=True)):
        cx = left + band * (i + 0.5)
        if kind == "total":
            color, y_from, y_to, round_top = "var(--total)", base, y(end), True
            text = value_format(amount)
        else:
            color = "var(--pos)" if amount >= 0 else "var(--neg)"
            y_from, y_to, round_top = y(start), y(end), amount >= 0
            text = ("+" if amount >= 0 else "") + value_format(amount)
        if abs(y_to - y_from) < 1.5:  # keep tiny changes visible
            y_to = y_from - 1.5 if round_top else y_from + 1.5
        if previous_end is not None:
            px, py = previous_end
            out.append(_line("connector", px, py, cx - bar_w / 2, py))
        out.append(
            f'<path class="mark bar" d="{_column_path(cx, bar_w, y_from, y_to, round_top)}" '
            f'style="fill:{color}" tabindex="0" data-tip-label="{esc(name)}" '
            f'data-tip-value="{esc(text)}"/>'
        )
        out.append(_text("value", cx, min(y_from, y_to) - 6, text, "middle"))
        words = name.split(" ")
        half = (len(words) + 1) // 2
        out.append(
            f'<text class="tick" x="{cx:.1f}" y="{base + 18}" text-anchor="middle">'
            f'<tspan x="{cx:.1f}">{esc(" ".join(words[:half]))}</tspan>'
            f'<tspan x="{cx:.1f}" dy="14">{esc(" ".join(words[half:]))}</tspan></text>'
        )
        if kind == "total":  # the axis does not start at zero: mark the cut on the bar
            step, gy = bar_w / 3 + 1, base - 10
            out.append(
                f'<path class="break" d="M{cx - bar_w / 2 - 3:.1f} {gy + 3:.1f}'
                f'l{step:.1f} -6l{step:.1f} 6l{step:.1f} -6"/>'
            )
        previous_end = (cx + bar_w / 2, y(end))
    out.append("</svg>")
    return "".join(out)


def status_strip(
    label: str,
    months: Sequence[str],
    statuses: Sequence[str],
    *,
    width: int = FULL_WIDTH,
) -> str:
    """One cell per month, coloured by the state of the price fields that month."""
    left, top, cell_h, gap = 8, 8, 26, 2
    n = len(months)
    cell_w = (width - left * 2 - gap * (n - 1)) / n
    height = top + cell_h + 30
    names = {"healthy": "Healthy", "rounded": "Rounded to whole dollars", "missing": "Missing"}
    out = [_svg_open(width, height, label)]
    for i, (month, status) in enumerate(zip(months, statuses, strict=True)):
        x = left + i * (cell_w + gap)
        out.append(
            f'<rect class="mark cell status-{esc(status)}" x="{x:.1f}" y="{top}" '
            f'width="{cell_w:.1f}" height="{cell_h}" rx="2" tabindex="0" '
            f'data-tip-label="{esc(month)}" data-tip-value="{esc(names.get(status, status))}"/>'
        )
        if month.startswith("Jan") or i == 0:
            out.append(_text("tick", x, top + cell_h + 18, month.split(" ")[-1]))
    out.append("</svg>")
    return "".join(out)
