"""Small hand-written SVG charts for the README (no plotting dependency)."""
from __future__ import annotations

import html

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
GRID = "#e4e3df"
BLUE = "#2a78d6"
BLUE_LIGHT = "#86b6ef"
GRAY = "#b9b8b2"
FONT = "font-family='-apple-system, Segoe UI, Helvetica, Arial, sans-serif'"


def _svg(w: int, h: int, body: str, title: str) -> str:
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='{w}' height='{h}' viewBox='0 0 {w} {h}' "
            f"role='img' aria-label='{html.escape(title)}' {FONT}>"
            f"<rect width='{w}' height='{h}' fill='{SURFACE}'/>{body}</svg>")


def hbars(rows: list[tuple[str, int, str]], title: str, subtitle: str = "", width: int = 760) -> str:
    """Horizontal bars: (label, value, note). Bars ordered as given; one hue, highlighted first."""
    label_w, right = 230, 120
    bar_h, gap, top = 22, 10, 64 if subtitle else 44
    h = top + len(rows) * (bar_h + gap) + 16
    vmax = max(v for _, v, _ in rows) or 1
    scale = (width - label_w - right) / vmax
    out = [f"<text x='16' y='26' font-size='16' font-weight='600' fill='{INK}'>{html.escape(title)}</text>"]
    if subtitle:
        out.append(f"<text x='16' y='46' font-size='12.5' fill='{INK2}'>{html.escape(subtitle)}</text>")
    for i, (label, v, note) in enumerate(rows):
        y = top + i * (bar_h + gap)
        w = max(2, v * scale)
        color = BLUE if i == 0 else BLUE_LIGHT
        out.append(f"<text x='{label_w - 10}' y='{y + 15.5}' font-size='13' text-anchor='end' fill='{INK}'>"
                   f"{html.escape(label)}</text>")
        out.append(f"<path d='M{label_w},{y} h{w - 4} a4,4 0 0 1 4,4 v{bar_h - 8} a4,4 0 0 1 -4,4 "
                   f"h-{w - 4} z' fill='{color}'><title>{html.escape(label)}: {v}</title></path>")
        out.append(f"<text x='{label_w + w + 8}' y='{y + 15.5}' font-size='13' fill='{INK2}'>"
                   f"{v}{(' · ' + html.escape(note)) if note else ''}</text>")
    return _svg(width, h, "".join(out), title)


def histogram(values: list[float], bins: list[float], title: str, subtitle: str, xlabel: str,
              width: int = 760, height: int = 300) -> str:
    """Counts per bin [bins[i], bins[i+1]); labels under each bar."""
    counts = [0] * (len(bins) - 1)
    for v in values:
        for i in range(len(bins) - 1):
            last = i == len(bins) - 2
            if bins[i] <= v < bins[i + 1] or (last and v == bins[i + 1]):
                counts[i] += 1
                break
    left, right, top, bottom = 50, 20, 64, 56
    pw, ph = width - left - right, height - top - bottom
    cmax = max(counts) or 1
    bw = pw / len(counts)
    out = [f"<text x='16' y='26' font-size='16' font-weight='600' fill='{INK}'>{html.escape(title)}</text>",
           f"<text x='16' y='46' font-size='12.5' fill='{INK2}'>{html.escape(subtitle)}</text>"]
    step = next(x for x in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000) if x * 4 >= cmax)
    cmax = step * 4
    for t in range(0, 5):
        val = cmax * t / 4
        y = top + ph - ph * t / 4
        out.append(f"<line x1='{left}' x2='{width - right}' y1='{y:.1f}' y2='{y:.1f}' stroke='{GRID}'/>")
        out.append(f"<text x='{left - 6}' y='{y + 4:.1f}' font-size='11' text-anchor='end' fill='{INK2}'>"
                   f"{val:.0f}</text>")
    for i, c in enumerate(counts):
        x = left + i * bw + 1
        hgt = ph * c / cmax
        y = top + ph - hgt
        if c:
            out.append(f"<path d='M{x:.1f},{top + ph} v-{max(0, hgt - 4):.1f} a4,4 0 0 1 4,-4 "
                       f"h{bw - 10:.1f} a4,4 0 0 1 4,4 v{max(0, hgt - 4):.1f} z' fill='{BLUE}'>"
                       f"<title>{bins[i]:g}-{bins[i + 1]:g}: {c}</title></path>")
            out.append(f"<text x='{x + bw / 2 - 1:.1f}' y='{y - 5:.1f}' font-size='11' text-anchor='middle' "
                       f"fill='{INK2}'>{c}</text>")
        out.append(f"<text x='{x + bw / 2 - 1:.1f}' y='{top + ph + 16}' font-size='10.5' text-anchor='middle' "
                   f"fill='{INK2}'>{_rng(bins[i], bins[i + 1])}</text>")
    out.append(f"<text x='{left + pw / 2}' y='{height - 12}' font-size='12' text-anchor='middle' "
               f"fill='{INK2}'>{html.escape(xlabel)}</text>")
    return _svg(width, height, "".join(out), title)


def _rng(lo: float, hi: float) -> str:
    return f"≥{_pct(lo)}" if hi > 1 else f"{_pct(lo)}–{_pct(hi)}"


def _pct(x: float) -> str:
    return f"{100 * x:g}%"
