"""Server-rendered SVG charts used by reports (no JavaScript required)."""
from __future__ import annotations

import html


def _esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def _fmt_num(value):
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return "0"
    if abs(number - round(number)) < 1e-9:
        return f"{int(round(number)):,}"
    return f"{number:,.1f}"


def _nice_max(max_value):
    if max_value <= 4:
        return 4
    magnitude = 10 ** max(0, len(str(int(max_value))) - 1)
    for factor in (1, 2, 2.5, 5, 10):
        candidate = factor * magnitude
        if candidate >= max_value:
            return candidate
    return max_value


def _empty_svg(width, height, message="No data recorded yet"):
    return (
        f'<svg class="report-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{_esc(message)}">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="#f7f9fc"/>'
        f'<text x="{width / 2:.1f}" y="{height / 2:.1f}" text-anchor="middle" '
        f'font-family="Arial, sans-serif" font-size="13" fill="#7c8798">{_esc(message)}</text>'
        f'</svg>'
    )


def svg_line_chart(labels, series, width=860, height=260, title=""):
    labels = list(labels or [])
    series = [item for item in (series or []) if item.get("values")]
    if not labels or not series:
        return _empty_svg(width, height)
    length = max(len(labels), max(len(item.get("values") or []) for item in series))
    if length == 0:
        return _empty_svg(width, height)
    max_value = 0.0
    for item in series:
        for value in item.get("values") or []:
            try:
                max_value = max(max_value, float(value or 0))
            except (TypeError, ValueError):
                pass
    nice_max = _nice_max(max_value)
    pad = {"top": 34, "right": 18, "bottom": 34, "left": 52}
    plot_w = width - pad["left"] - pad["right"]
    plot_h = height - pad["top"] - pad["bottom"]
    step_x = plot_w / (length - 1) if length > 1 else plot_w

    def point_x(index):
        if length == 1:
            return pad["left"] + plot_w / 2
        return pad["left"] + index * step_x

    def point_y(value):
        try:
            value = float(value or 0)
        except (TypeError, ValueError):
            value = 0
        return pad["top"] + plot_h - (value / nice_max) * plot_h

    grid = []
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        y = pad["top"] + fraction * plot_h
        value = nice_max * (1 - fraction)
        grid.append(
            f'<line x1="{pad["left"]}" y1="{y:.1f}" x2="{width - pad["right"]}" y2="{y:.1f}" '
            f'stroke="#e3e8f0" stroke-width="1"/>'
            f'<text x="{pad["left"] - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="10" fill="#7c8798">{_esc(_fmt_num(value))}</text>'
        )

    label_every = max(1, (length + 7) // 8)
    x_labels = []
    for index, label in enumerate(labels):
        if index % label_every != 0 and index != length - 1:
            continue
        x = point_x(index)
        x_labels.append(
            f'<text x="{x:.1f}" y="{height - 10}" text-anchor="middle" '
            f'font-family="Arial, sans-serif" font-size="10" fill="#7c8798">{_esc(str(label)[5:] if len(str(label)) == 10 else label)}</text>'
        )

    paths = []
    legend = []
    legend_x = pad["left"]
    for item in series:
        color = item.get("color") or "#4f7cff"
        name = item.get("name") or "Series"
        values = list(item.get("values") or [])
        while len(values) < length:
            values.append(0)
        coords = [(point_x(index), point_y(values[index])) for index in range(length)]
        path = " ".join(
            ("M" if index == 0 else "L") + f"{x:.2f} {y:.2f}" for index, (x, y) in enumerate(coords)
        )
        paths.append(
            f'<path d="{path}" fill="none" stroke="{_esc(color)}" stroke-width="2.4" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )
        if length <= 40:
            for x, y in coords:
                paths.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.6" fill="{_esc(color)}"/>')
        legend.append(
            f'<rect x="{legend_x}" y="12" width="10" height="10" rx="2" fill="{_esc(color)}"/>'
            f'<text x="{legend_x + 15}" y="21" font-family="Arial, sans-serif" font-size="11" fill="#4b5563">{_esc(name)}</text>'
        )
        legend_x += 18 + len(str(name)) * 6.2

    title_text = ""
    if title:
        title_text = (
            f'<text x="{width - pad["right"]}" y="21" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="11" fill="#7c8798">{_esc(title)}</text>'
        )

    return (
        f'<svg class="report-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{_esc(title or "Performance line chart")}">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="#fbfcfe"/>'
        + "".join(grid)
        + "".join(x_labels)
        + "".join(paths)
        + "".join(legend)
        + title_text
        + "</svg>"
    )


def svg_bar_chart(labels, values, color="#4f7cff", width=860, height=240, title=""):
    labels = list(labels or [])
    values = list(values or [])
    length = min(len(labels), len(values)) if labels and values else 0
    if length == 0:
        return _empty_svg(width, height)
    labels = labels[:length]
    values = values[:length]
    numeric = []
    for value in values:
        try:
            numeric.append(max(0.0, float(value or 0)))
        except (TypeError, ValueError):
            numeric.append(0.0)
    nice_max = _nice_max(max(numeric) if numeric else 0)
    pad = {"top": 28, "right": 18, "bottom": 34, "left": 52}
    plot_w = width - pad["left"] - pad["right"]
    plot_h = height - pad["top"] - pad["bottom"]
    slot = plot_w / max(1, length)
    bar_w = max(4.0, min(54.0, slot * 0.62))

    grid = []
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        y = pad["top"] + fraction * plot_h
        value = nice_max * (1 - fraction)
        grid.append(
            f'<line x1="{pad["left"]}" y1="{y:.1f}" x2="{width - pad["right"]}" y2="{y:.1f}" '
            f'stroke="#e3e8f0" stroke-width="1"/>'
            f'<text x="{pad["left"] - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="10" fill="#7c8798">{_esc(_fmt_num(value))}</text>'
        )

    label_every = max(1, (length + 7) // 8)
    bars = []
    for index, (label, value) in enumerate(zip(labels, numeric)):
        x = pad["left"] + index * slot + (slot - bar_w) / 2
        bar_h = (value / nice_max) * plot_h if nice_max else 0
        y = pad["top"] + plot_h - bar_h
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(0.0, bar_h):.1f}" '
            f'rx="3" fill="{_esc(color)}"/>'
        )
        if value > 0 and length <= 16:
            bars.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{max(12.0, y - 4):.1f}" text-anchor="middle" '
                f'font-family="Arial, sans-serif" font-size="9" fill="#4b5563">{_esc(_fmt_num(value))}</text>'
            )
        if index % label_every == 0 or index == length - 1:
            bars.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{height - 10}" text-anchor="middle" '
                f'font-family="Arial, sans-serif" font-size="10" fill="#7c8798">'
                f'{_esc(str(label)[5:] if len(str(label)) == 10 else label)}</text>'
            )

    title_text = ""
    if title:
        title_text = (
            f'<text x="{width - pad["right"]}" y="18" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="11" fill="#7c8798">{_esc(title)}</text>'
        )
    return (
        f'<svg class="report-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="{_esc(title or "Performance bar chart")}">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="#fbfcfe"/>'
        + "".join(grid)
        + "".join(bars)
        + title_text
        + "</svg>"
    )


def svg_hbar_chart(items, width=860, row_height=30, color="#6c7cff"):
    items = [item for item in (items or []) if item]
    if not items:
        return _empty_svg(width, max(70, row_height + 30), "No breakdown data yet")
    max_value = max(float(item.get("value") or 0) for item in items) or 1.0
    height = len(items) * row_height + 18
    label_w = 190
    value_w = 92
    bar_x = label_w
    bar_w = width - label_w - value_w - 14
    rows = []
    for index, item in enumerate(items):
        y = 12 + index * row_height
        value = float(item.get("value") or 0)
        width_pct = max(0.0, min(1.0, value / max_value))
        bar_len = width_pct * bar_w
        display = item.get("display") or _fmt_num(value)
        rows.append(
            f'<text x="{label_w - 10}" y="{y + 15}" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="11" fill="#374151">{_esc(item.get("name") or "")}</text>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{bar_w}" height="14" rx="4" fill="#eef1f7"/>'
            f'<rect x="{bar_x}" y="{y + 3}" width="{max(0.0, bar_len):.1f}" height="14" rx="4" fill="{_esc(color)}"/>'
            f'<text x="{width - 10}" y="{y + 15}" text-anchor="end" '
            f'font-family="Arial, sans-serif" font-size="11" fill="#4b5563">{_esc(display)}</text>'
        )
    return (
        f'<svg class="report-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'role="img" aria-label="Breakdown chart">'
        f'<rect x="0" y="0" width="{width}" height="{height}" rx="8" fill="#fbfcfe"/>'
        + "".join(rows)
        + "</svg>"
    )
