"""PDF/Excel export helpers for task performance reports."""
from __future__ import annotations

import base64
import io
import os

from .metrics import format_money, format_number, format_pct


def image_to_jpeg_bytes(path, max_dim=1400, quality=86):
    from PIL import Image, ImageOps

    if not path or not os.path.exists(path):
        return None
    try:
        with Image.open(path) as source:
            source.load()
            image = ImageOps.exif_transpose(source)
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                background = Image.new("RGB", image.size, (255, 255, 255))
                rgba = image.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            image.thumbnail((max_dim, max_dim))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=quality, optimize=True)
            return buffer.getvalue()
    except Exception:
        return None


def image_data_uri(path, max_dim=1400):
    data = image_to_jpeg_bytes(path, max_dim=max_dim)
    if not data:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def build_report_workbook(context):
    """Build an .xlsx workbook for a task report and return a BytesIO stream."""
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="162033")
    header_font = Font(bold=True, color="FFFFFF", size=10)
    title_font = Font(bold=True, size=16, color="162033")
    section_font = Font(bold=True, size=11, color="162033")
    muted_font = Font(size=9, color="64748B")
    thin = Side(style="thin", color="D8DFEA")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    def style_header(ws, row, columns):
        for col in range(1, columns + 1):
            cell = ws.cell(row=row, column=col)
            cell.fill = header_fill
            cell.font = header_font
            cell.border = border
            cell.alignment = Alignment(vertical="center")

    org = context.get("org") or {}
    brand = context.get("brand") or {}
    task = context.get("task") or {}
    boost = context.get("boost") or {}
    metrics = (context.get("snapshot") or {}).get("metrics") or {}
    currency = context.get("currency") or ""

    # Summary
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"{brand.get('company_name') or org.get('name') or 'Organization'} — Content Performance Report"
    ws["A1"].font = title_font
    ws.merge_cells("A1:F1")
    ws["A2"] = f"Generated {context.get('generated_at') or ''}"
    ws["A2"].font = muted_font
    ws.merge_cells("A2:F2")

    meta_rows = [
        ("Organization", brand.get("company_name") or org.get("name") or ""),
        ("Content title", task.get("title") or "Untitled content"),
        ("Platform", f"{task.get('platform_name') or ''}{(' · ' + task.get('platform_format')) if task.get('platform_format') else ''}"),
        ("Publish date", task.get("task_date") or "—"),
        ("Boost window", context.get("window_label") or "—"),
        ("Objective", boost.get("objective") or "—"),
        ("Data source", context.get("source_label") or "—"),
        ("Boost status", (context.get("status") or {}).get("label") or "—"),
        ("Last synced", boost.get("last_synced_at") or "—"),
    ]
    row = 4
    for label, value in meta_rows:
        ws.cell(row=row, column=1, value=label).font = Font(bold=True, size=10, color="334155")
        cell = ws.cell(row=row, column=2, value=value)
        cell.alignment = wrap
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
        row += 1

    row += 1
    ws.cell(row=row, column=1, value="Performance summary").font = section_font
    row += 1
    ws.cell(row=row, column=1, value="Metric")
    ws.cell(row=row, column=2, value="Value")
    style_header(ws, row, 2)
    row += 1
    for card in context.get("kpi_cards") or []:
        ws.cell(row=row, column=1, value=card.get("label"))
        ws.cell(row=row, column=2, value=card.get("display"))
        row += 1
    if context.get("summary_text"):
        row += 1
        ws.cell(row=row, column=1, value="Executive summary").font = section_font
        row += 1
        cell = ws.cell(row=row, column=1, value=context.get("summary_text"))
        cell.alignment = wrap
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        ws.row_dimensions[row].height = 48
        row += 1

    targets = context.get("targets") or []
    if targets:
        row += 1
        ws.cell(row=row, column=1, value="Targets and delivery").font = section_font
        row += 1
        for header, col in (("Target", 1), ("Progress", 2), ("Percent", 3)):
            ws.cell(row=row, column=col, value=header)
        style_header(ws, row, 3)
        row += 1
        for item in targets:
            ws.cell(row=row, column=1, value=item.get("label"))
            ws.cell(row=row, column=2, value=item.get("display"))
            pct_cell = ws.cell(row=row, column=3, value=(item.get("pct") or 0) / 100)
            pct_cell.number_format = "0.0%"
            row += 1

    observations = context.get("observations") or []
    if observations:
        row += 1
        ws.cell(row=row, column=1, value="Key observations").font = section_font
        row += 1
        for observation in observations:
            cell = ws.cell(row=row, column=1, value=f"• {observation}")
            cell.alignment = wrap
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
            row += 1

    row += 1
    note = (
        "Data source note: API-synced figures come from Meta Ads insights; manual entries are "
        "self-reported and never summed with API data. Message and WhatsApp figures are "
        "conversation starts, not inbox contents."
    )
    cell = ws.cell(row=row, column=1, value=note)
    cell.font = muted_font
    cell.alignment = wrap
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    ws.row_dimensions[row].height = 32

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 30
    for col in ("C", "D", "E", "F"):
        ws.column_dimensions[col].width = 18

    # Performance history
    ws_perf = wb.create_sheet("Performance")
    perf_headers = [
        ("Date", "date"), ("Source", "source"), ("Spend", "spend"),
        ("Impressions", "impressions"), ("Reach", "reach"), ("Clicks", "clicks"),
        ("Link clicks", "link_clicks"), ("Likes", "reactions"), ("Comments", "comments"),
        ("Shares", "shares"), ("Saves", "saves"), ("Video views", "video_views"),
        ("Messages", "messages_started"), ("WhatsApp", "whatsapp_conversations"),
        ("Leads", "leads"), ("Conversions", "conversions"), ("Revenue", "revenue"),
        ("Engagements", "engagements"), ("Notes", "notes"),
    ]
    for index, (label, _key) in enumerate(perf_headers, start=1):
        ws_perf.cell(row=1, column=index, value=label)
    style_header(ws_perf, 1, len(perf_headers))
    history = context.get("history") or []
    for row_index, item in enumerate(history, start=2):
        for col_index, (_label, key) in enumerate(perf_headers, start=1):
            value = item.get(key)
            if key == "source":
                value = "API" if value == "api" else "Manual"
            cell = ws_perf.cell(row=row_index, column=col_index, value=value)
            if key in ("spend", "revenue"):
                cell.number_format = "#,##0.00"
            elif key not in ("date", "source", "notes") and isinstance(value, (int, float)):
                cell.number_format = "#,##0"
    if not history:
        ws_perf.cell(row=2, column=1, value="No performance records yet.")
    ws_perf.freeze_panes = "A2"
    widths = [12, 10, 11, 12, 10, 9, 10, 9, 10, 9, 9, 10, 10, 10, 8, 11, 11, 11, 34]
    for index, width in enumerate(widths, start=1):
        ws_perf.column_dimensions[get_column_letter(index)].width = width

    # Breakdowns
    ws_break = wb.create_sheet("Breakdowns")
    ws_break["A1"] = "Engagement and messaging actions"
    ws_break["A1"].font = section_font
    ws_break["A2"] = "Action"
    ws_break["B2"] = "Count"
    style_header(ws_break, 2, 2)
    row = 3
    actions = [item for item in (context.get("actions") or []) if item.get("value")]
    for item in actions:
        ws_break.cell(row=row, column=1, value=item.get("label"))
        ws_break.cell(row=row, column=2, value=item.get("value")).number_format = "#,##0"
        row += 1
    if not actions:
        ws_break.cell(row=row, column=1, value="No engagement breakdown recorded.")
        row += 1

    row += 1
    ws_break.cell(row=row, column=1, value="Placement breakdown").font = section_font
    row += 1
    for header, col in (("Placement", 1), ("Impressions", 2), ("Reach", 3), ("Spend", 4), ("Clicks", 5), ("Engagements", 6)):
        ws_break.cell(row=row, column=col, value=header)
    style_header(ws_break, row, 6)
    row += 1
    placements = context.get("placements") or []
    for item in placements:
        ws_break.cell(row=row, column=1, value=item.get("name"))
        ws_break.cell(row=row, column=2, value=item.get("impressions") or 0).number_format = "#,##0"
        ws_break.cell(row=row, column=3, value=item.get("reach") or 0).number_format = "#,##0"
        ws_break.cell(row=row, column=4, value=item.get("spend") or 0).number_format = "#,##0.00"
        ws_break.cell(row=row, column=5, value=item.get("clicks") or 0).number_format = "#,##0"
        ws_break.cell(row=row, column=6, value=item.get("engagements") or 0).number_format = "#,##0"
        row += 1
    if not placements:
        ws_break.cell(row=row, column=1, value="No placement breakdown available.")
    ws_break.column_dimensions["A"].width = 32
    for col in ("B", "C", "D", "E", "F"):
        ws_break.column_dimensions[col].width = 14

    # Timeline + native charts
    ws_time = wb.create_sheet("Timeline")
    time_headers = [
        "Date", "Cumulative reach", "Cumulative impressions", "Cumulative clicks",
        "Cumulative engagements", "Cumulative spend", "Daily spend", "Daily impressions",
        "Daily clicks", "Daily engagements",
    ]
    for index, label in enumerate(time_headers, start=1):
        ws_time.cell(row=1, column=index, value=label)
    style_header(ws_time, 1, len(time_headers))
    timeline = context.get("timeline") or []
    increments = context.get("increments") or []
    for index in range(max(len(timeline), len(increments))):
        row_index = index + 2
        cum = timeline[index] if index < len(timeline) else {}
        inc = increments[index] if index < len(increments) else {}
        ws_time.cell(row=row_index, column=1, value=cum.get("date") or inc.get("date") or "")
        for col_index, key in enumerate(
            ("reach", "impressions", "clicks", "engagements", "spend"), start=2
        ):
            value = cum.get(key) or 0
            cell = ws_time.cell(row=row_index, column=col_index, value=value)
            cell.number_format = "#,##0.00" if key == "spend" else "#,##0"
        for col_index, key in enumerate(
            ("spend", "impressions", "clicks", "engagements"), start=7
        ):
            value = inc.get(key) or 0
            cell = ws_time.cell(row=row_index, column=col_index, value=value)
            cell.number_format = "#,##0.00" if key == "spend" else "#,##0"
    if len(timeline) > 0:
        last_row = len(timeline) + 1
        line = LineChart()
        line.title = "Cumulative reach and impressions"
        line.height = 7.5
        line.width = 15
        data = Reference(ws_time, min_col=2, max_col=3, min_row=1, max_row=last_row)
        categories = Reference(ws_time, min_col=1, min_row=2, max_row=last_row)
        line.add_data(data, titles_from_data=True)
        line.set_categories(categories)
        ws_time.add_chart(line, "L2")
    if len(increments) > 0:
        last_row = len(increments) + 1
        bars = BarChart()
        bars.title = "Daily impressions and clicks"
        bars.height = 7.5
        bars.width = 15
        data = Reference(ws_time, min_col=8, max_col=9, min_row=1, max_row=last_row)
        categories = Reference(ws_time, min_col=1, min_row=2, max_row=last_row)
        bars.add_data(data, titles_from_data=True)
        bars.set_categories(categories)
        ws_time.add_chart(bars, "L18")
    ws_time.column_dimensions["A"].width = 13
    for col in range(2, 11):
        ws_time.column_dimensions[get_column_letter(col)].width = 15

    # Media sheet
    ws_media = wb.create_sheet("Media")
    ws_media["A1"] = "Attached images / creative"
    ws_media["A1"].font = section_font
    images = context.get("images") or []
    row = 3
    embedded = 0
    for image in images:
        path = image.get("file_path")
        caption = image.get("caption") or image.get("original_filename") or f"Image {image.get('id')}"
        ws_media.cell(row=row, column=1, value=caption).font = Font(bold=True, size=10)
        data = image_to_jpeg_bytes(path, max_dim=1200, quality=82)
        if data:
            try:
                picture = XLImage(io.BytesIO(data))
                max_w, max_h = 520, 360
                w, h = picture.width, picture.height
                scale = min(max_w / w if w else 1, max_h / h if h else 1, 1)
                picture.width = int(w * scale)
                picture.height = int(h * scale)
                ws_media.add_image(picture, f"A{row + 1}")
                embedded += 1
            except Exception:
                ws_media.cell(row=row + 1, column=1, value="Image could not be embedded.")
        else:
            ws_media.cell(row=row + 1, column=1, value="Image file is unavailable.")
        row += 24
    if not images:
        ws_media.cell(row=row, column=1, value="No report images attached.")
    ws_media.column_dimensions["A"].width = 40

    wb.properties.title = f"Content Performance Report - {task.get('title') or task.get('id') or ''}"
    wb.properties.creator = brand.get("company_name") or org.get("name") or "Content Calendar"

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream


def build_metrics_workbook(context):  # pragma: no cover - convenience alias
    return build_report_workbook(context)
