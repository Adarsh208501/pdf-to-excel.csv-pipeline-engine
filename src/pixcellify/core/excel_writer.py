# ──────────────────────────────────────────────────────────────
#  Pixcellify — Excel Writer (template-aware router)
# ──────────────────────────────────────────────────────────────
"""
Generates the final formatted ``.xlsx`` workbook from extracted
data rows, applying structural & conditional colours, bold, and
column widths.

Two templates are supported:

* ``"sales_report"`` — the original SALES writer. **Output is
  byte-identical to the previous implementation** when called
  with the legacy signature.
* ``"production_report"`` — the new Power-BI Production-Report
  writer (12 cols, light-blue title, peach L Mnth, yellow MTD/D,
  free-text Remarks, fraction-style SSD).

Public entry-point :func:`generate_excel` dispatches on
``cfg.template_id``.
"""

from __future__ import annotations

import os
import re
from typing import Any, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from pixcellify.config import (
    COL_WIDTHS, EXCEL_COLORS, HEADERS, PipelineConfig,
    get_template, sanitize_sheet_name,
)
from pixcellify.core.color_engine import get_structural_color, parse_pct_value


# ── Public router ───────────────────────────────────────────

def generate_excel(
    output_path: str,
    title: str,
    sheet_name: str,
    data_rows: List[List[Any]],
    detected_colors: List[List[str]],
    cfg: PipelineConfig = PipelineConfig(),
    col_h_colors: List[str] | None = None,
    col_k_colors: List[str] | None = None,
    *,
    col_specials: dict | None = None,
    runtime_colors: dict[str, str] | None = None,
) -> None:
    """Write a fully-formatted Excel workbook to *output_path*.

    Dispatches to the template-specific writer based on
    ``cfg.template_id``. Defaults to the SALES writer to preserve
    the original behaviour for any legacy caller.

    Parameters
    ----------
    col_specials : dict, optional
        PROD only — image-detected colour overrides per column
        (yellow MTD/D, peach L Mnth).
    runtime_colors : dict[str, str], optional
        PROD only — exact ARGB hex codes (``"00RRGGBB"``) sampled
        from the source image at run time. Override the writer's
        local ``fill_map`` for the matching keys (``"yellow_gold"``,
        ``"peach"``, ``"light_blue"``, ``"blue_header"``). The
        global :data:`EXCEL_COLORS` table is **never** mutated, so
        the SALES writer is unaffected.
    """
    template_id = getattr(cfg, "template_id", "sales_report")
    if template_id == "crm_plan_vs_actual":
        return _generate_excel_crm(
            output_path, title, sheet_name, data_rows,
            detected_colors, cfg, col_specials or {},
        )
    if template_id in ("production_report", "production_linewise_report"):
        return _generate_excel_production(
            output_path, title, sheet_name, data_rows,
            detected_colors, cfg, col_specials or {},
            runtime_colors or {},
        )
    return _generate_excel_sales(
        output_path, title, sheet_name, data_rows,
        detected_colors, cfg, col_h_colors, col_k_colors,
    )


# ── SALES writer (original implementation, untouched) ──────

def _generate_excel_sales(
    output_path: str,
    title: str,
    sheet_name: str,
    data_rows: List[List[Any]],
    detected_colors: List[List[str]],
    cfg: PipelineConfig = PipelineConfig(),
    col_h_colors: List[str] | None = None,
    col_k_colors: List[str] | None = None,
) -> None:
    """Original SALES writer — DO NOT modify (locked at 100 %)."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name[:31]

    # ── Styles ───────────────────────────────────────────────
    title_font  = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    data_font   = Font(name="Calibri", size=11, bold=False)
    bold_font   = Font(name="Calibri", size=11, bold=True)

    fill_map = {
        name: PatternFill(start_color=code, end_color=code, fill_type="solid")
        for name, code in EXCEL_COLORS.items()
    }
    blue_fill = fill_map["blue_header"]

    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left   = Alignment(horizontal="left",   vertical="center", wrap_text=True)

    # ── Column widths ────────────────────────────────────────
    for col_letter, width in COL_WIDTHS.items():
        ws.column_dimensions[col_letter].width = width

    # ── Row 1: Title ─────────────────────────────────────────
    ws.merge_cells("A1:K1")
    cell = ws.cell(row=1, column=1, value=title)
    cell.font, cell.fill, cell.alignment = title_font, blue_fill, center

    # ── Row 2: Headers ───────────────────────────────────────
    for c, hdr in enumerate(HEADERS):
        cell = ws.cell(row=2, column=c + 1, value=hdr)
        cell.font, cell.fill, cell.alignment = header_font, blue_fill, center

    # ── Data rows ────────────────────────────────────────────
    for r_idx, (row_data, row_colors) in enumerate(zip(data_rows, detected_colors)):
        excel_row = r_idx + 3
        zone = str(row_data[0]) if row_data else ""
        is_bold = zone.startswith("G. Total") or zone == "Grand Total"

        # Get row color from image detection (all cells in row have same color)
        detected_row_color = row_colors[0] if row_colors else "none"

        # Use detected color; fall back to structural for specific zones
        if detected_row_color != "none":
            row_color = detected_row_color
        else:
            row_color = get_structural_color(zone)

        for c_idx in range(min(len(row_data), 11)):
            value = row_data[c_idx]
            cell = ws.cell(row=excel_row, column=c_idx + 1, value=value)
            cell.alignment = left if c_idx == 0 else center
            cell.font = bold_font if is_bold else data_font

            # Column H: use IMAGE-DETECTED color (red/orange from source)
            if c_idx == 7:
                # Get image-detected Column H color for this row
                col_h_color = "none"
                if col_h_colors and r_idx < len(col_h_colors):
                    col_h_color = col_h_colors[r_idx]

                # Apply color: red/orange override, else row color, else column gray
                if col_h_color == "red":
                    cell.fill = fill_map["red"]
                elif col_h_color == "orange":
                    cell.fill = fill_map["orange"]
                elif row_color != "none" and row_color in fill_map:
                    cell.fill = fill_map[row_color]
                else:
                    cell.fill = fill_map["light_gray2"]  # Column G,H default

            # Column K: use IMAGE-DETECTED color individually
            elif c_idx == 10:
                col_k_color = "none"
                if col_k_colors and r_idx < len(col_k_colors):
                    col_k_color = col_k_colors[r_idx]

                # Apply color: red/orange override, else individual, else column gray
                if col_k_color == "red":
                    cell.fill = fill_map["red"]
                elif col_k_color == "orange":
                    cell.fill = fill_map["orange"]
                elif col_k_color != "none" and col_k_color in fill_map:
                    cell.fill = fill_map[col_k_color]
                else:
                    cell.fill = fill_map["gray"]  # Column K default

            # Columns F, I, J: light gray when no row color
            elif c_idx in (5, 8, 9):
                if row_color != "none" and row_color in fill_map:
                    cell.fill = fill_map[row_color]
                else:
                    cell.fill = fill_map["light_gray"]  # Columns F,I,J default

            # Column G: lighter gray when no row color
            elif c_idx == 6:
                if row_color != "none" and row_color in fill_map:
                    cell.fill = fill_map[row_color]
                else:
                    cell.fill = fill_map["light_gray2"]  # Column G default

            # Columns A-E: row color only (white = no fill)
            else:
                if row_color != "none" and row_color in fill_map:
                    cell.fill = fill_map[row_color]

    # ── Borders ───────────────────────────────────────────────
    _apply_borders(ws, len(data_rows) + 2, 11)

    # ── Save ─────────────────────────────────────────────────
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    wb.save(output_path)


# ── PRODUCTION writer (new) ────────────────────────────────

def _generate_excel_production(
    output_path: str,
    title: str,
    sheet_name: str,
    data_rows: List[List[Any]],
    detected_colors: List[List[str]],
    cfg: PipelineConfig,
    col_specials: dict,
    runtime_colors: dict[str, str] | None = None,
) -> None:
    """Write a Power-BI Production Report .xlsx.

    ``col_specials`` is a dict-of-lists keyed by 0-based column
    index. Each list has one entry per data row, holding the
    image-detected colour name (``"yellow_gold"``, ``"peach"``,
    ``"light_blue"``, ``"none"``). Data rows whose entry is
    ``"none"`` use the row's consensus colour (white for normal
    rows, light-blue for subtotal rows).

    ``runtime_colors`` is a dict of colour-name → 8-char ARGB hex
    (``"00RRGGBB"``) sampled from the source image. Any key it
    contains overrides the matching slot in the local fill_map,
    giving pixel-accurate match to the input PNG.
    """
    spec = get_template(cfg.template_id)
    headers = list(spec.headers)
    col_widths = dict(spec.col_widths)
    n_cols = spec.target_cols
    subtotal_zones = set(spec.subtotal_zones)

    # Dynamic column-4 header override (PROD only).
    # The CRM-style col_specials dict may carry a string key
    # "__dynamic_header_3__" mapping to a re-OCR'd date label like
    # "03 May".  Falls back silently to spec.headers[3] when absent.
    if col_specials:
        dyn3 = col_specials.get("__dynamic_header_3__")
        if isinstance(dyn3, str) and dyn3 and len(headers) > 3:
            headers[3] = dyn3
    # Left-align text columns only; numeric cols stay centred.
    # For PROD (12 cols): text_columns=(0,1,11) → left-align 0,11
    # For LINEWISE (10 cols): text_columns=(0,) → left-align 0 only
    left_align_cols = {0}
    if (n_cols - 1) in set(spec.text_columns):
        left_align_cols.add(n_cols - 1)

    wb = Workbook()
    ws = wb.active
    ws.title = sanitize_sheet_name(sheet_name or spec.sheet_name_template)

    # Build per-template fill map: start from EXCEL_COLORS defaults,
    # then override with any image-sampled runtime colours.
    effective_colors = dict(EXCEL_COLORS)
    if runtime_colors:
        for name, hex_code in runtime_colors.items():
            if hex_code:
                effective_colors[name] = hex_code

    fill_map = {
        name: PatternFill(start_color=code, end_color=code, fill_type="solid")
        for name, code in effective_colors.items()
    }
    title_fill = fill_map.get(spec.title_bg, fill_map["light_blue"])
    header_fill = fill_map["blue_header"]

    title_font = Font(
        name="Calibri", size=14, bold=True, color=spec.title_fg_hex
    )
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    data_font = Font(name="Calibri", size=11, bold=False)
    bold_font = Font(name="Calibri", size=11, bold=True)

    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)

    # ── Column widths (A..L) ────────────────────────────────
    for col_letter, width in col_widths.items():
        ws.column_dimensions[col_letter].width = width

    # ── Row 1: Title ────────────────────────────────────────
    last_col_letter = get_column_letter(n_cols)
    ws.merge_cells(f"A1:{last_col_letter}1")
    cell = ws.cell(row=1, column=1, value=title)
    cell.font = title_font
    cell.fill = title_fill
    cell.alignment = center
    ws.row_dimensions[1].height = 26

    # ── Row 2: Headers ──────────────────────────────────────
    for c, hdr in enumerate(headers):
        cell = ws.cell(row=2, column=c + 1, value=hdr)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
    ws.row_dimensions[2].height = 32

    # ── Data rows ───────────────────────────────────────────
    for r_idx, (row_data, row_colors) in enumerate(
        zip(data_rows, detected_colors)
    ):
        excel_row = r_idx + 3
        zone = str(row_data[0]) if row_data else ""
        is_subtotal = zone in subtotal_zones
        is_bold = is_subtotal

        detected_row_color = row_colors[0] if row_colors else "none"
        if is_subtotal and detected_row_color == "none":
            # Even if image detection failed (e.g. a subtotal whose
            # MTD/D cell wasn't sampled), force the canonical fill.
            detected_row_color = "light_blue"
        row_color = detected_row_color

        for c_idx in range(min(len(row_data), n_cols)):
            value = row_data[c_idx]
            cell = ws.cell(row=excel_row, column=c_idx + 1, value=value)

            # Alignment: only the wide text columns left-align.
            if c_idx in left_align_cols:
                cell.alignment = left
            else:
                cell.alignment = center

            cell.font = bold_font if is_bold else data_font

            # ── Colour resolution per cell ──────────────────
            override = "none"
            if col_specials:
                col_list = col_specials.get(c_idx)
                if col_list and r_idx < len(col_list):
                    override = col_list[r_idx] or "none"

            chosen_color: str | None = None
            if is_subtotal:
                # Subtotal: full row light-blue regardless of overrides.
                chosen_color = "light_blue"
            elif override != "none" and override in fill_map:
                chosen_color = override
            elif row_color != "none" and row_color in fill_map:
                chosen_color = row_color
            else:
                chosen_color = None  # leave white

            if chosen_color is not None:
                cell.fill = fill_map[chosen_color]

    # ── Borders ─────────────────────────────────────────────
    _apply_borders(ws, len(data_rows) + 2, n_cols)

    # ── Save ────────────────────────────────────────────────
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    wb.save(output_path)


# ── CRM Plan-vs-Actual writer (new) ────────────────────────

def _generate_excel_crm(
    output_path: str,
    title: str,
    sheet_name: str,
    data_rows: List[List[Any]],
    detected_colors: List[List[str]],
    cfg: PipelineConfig,
    col_specials: dict,
) -> None:
    """Write the CRM-6 Plan-vs-Actual .xlsx.

    Layout
    ------
    Row 1: Banner — title (A1:D1 merged, green) + date (E1, green).
    Row 2: Column headers (A2:E2, yellow, bold).
    Data : Day rows, MTD subtotal (light-blue, bold), merged-A:E
           Remark cell (wrap-text), more day rows, Average (bold).

    ``col_specials["__row_kinds__"]`` carries one tag per data row
    (``"data" | "subtotal" | "average" | "remark"``) so the writer
    can pick the right fill / merge / weight without re-inspecting
    pixels.
    """
    spec = get_template(cfg.template_id)
    headers = list(spec.headers)
    col_widths = dict(spec.col_widths)
    n_cols = spec.target_cols  # 5

    row_kinds: List[str] = list(col_specials.get("__row_kinds__", []))
    # Defensive: pad to data_rows length
    while len(row_kinds) < len(data_rows):
        row_kinds.append("data")

    wb = Workbook()
    ws = wb.active
    ws.title = sanitize_sheet_name(sheet_name or spec.sheet_name_template)

    fill_map = {
        name: PatternFill(start_color=code, end_color=code, fill_type="solid")
        for name, code in EXCEL_COLORS.items()
    }
    green_fill = fill_map["crm_green"]
    yellow_fill = fill_map["crm_yellow"]
    blue_fill = fill_map["crm_light_blue"]

    bold_black = Font(name="Calibri", size=11, bold=True, color="000000")
    data_font = Font(name="Calibri", size=11, bold=False, color="000000")

    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    top_left = Alignment(
        horizontal="left", vertical="top", wrap_text=True,
    )

    # ── Column widths ────────────────────────────────────────
    for col_letter, width in col_widths.items():
        ws.column_dimensions[col_letter].width = width

    # ── Row 1: Banner — title (A1:D1) + date (E1) ────────────
    # Split the combined "title  date" string back into its two parts.
    title_text = title or ""
    date_text = ""
    m = re.search(r"\s{2,}(\d{1,2}/\d{1,2}/\d{2,4})\s*$", title_text)
    if m:
        date_text = m.group(1)
        title_text = title_text[: m.start()].rstrip()

    ws.merge_cells(f"A1:D1")
    cell_title = ws.cell(row=1, column=1, value=title_text)
    cell_title.font = bold_black
    cell_title.fill = green_fill
    cell_title.alignment = center
    # Ensure all merged cells in A1:D1 get the green fill (openpyxl
    # only auto-fills the anchor; the merged ghosts need it too for
    # consistent borders/backgrounds).
    for c in range(2, 5):
        ghost = ws.cell(row=1, column=c, value=None)
        ghost.fill = green_fill
        ghost.alignment = center

    cell_date = ws.cell(row=1, column=5, value=date_text or None)
    cell_date.font = bold_black
    cell_date.fill = green_fill
    cell_date.alignment = center
    ws.row_dimensions[1].height = 22

    # ── Row 2: Column headers ────────────────────────────────
    for c, hdr in enumerate(headers):
        cell = ws.cell(row=2, column=c + 1, value=hdr)
        cell.font = bold_black
        cell.fill = yellow_fill
        cell.alignment = center
    ws.row_dimensions[2].height = 22

    # ── Data rows ────────────────────────────────────────────
    for r_idx, row_data in enumerate(data_rows):
        excel_row = r_idx + 3
        kind = row_kinds[r_idx] if r_idx < len(row_kinds) else "data"

        if kind == "remark":
            # Merge A:E and write the full multi-line text.
            ws.merge_cells(
                start_row=excel_row, start_column=1,
                end_row=excel_row, end_column=n_cols,
            )
            remark_text = str(row_data[0]) if row_data else ""
            cell = ws.cell(row=excel_row, column=1, value=remark_text)
            cell.font = data_font
            cell.alignment = top_left
            # Approximate row height from line count
            n_lines = max(1, len(remark_text.splitlines()))
            ws.row_dimensions[excel_row].height = max(180, n_lines * 18)
            continue

        is_subtotal = (kind == "subtotal")
        is_average = (kind == "average")
        font = bold_black if (is_subtotal or is_average) else data_font

        for c_idx in range(min(len(row_data), n_cols)):
            value = row_data[c_idx]
            # Treat empty string as truly empty (None) so Excel
            # leaves the cell blank rather than writing "".
            if value == "":
                value = None
            cell = ws.cell(row=excel_row, column=c_idx + 1, value=value)
            cell.font = font
            cell.alignment = left if c_idx == 0 else center

            if is_subtotal:
                cell.fill = blue_fill
            # average + data rows: white (no fill)

    # ── Borders ─────────────────────────────────────────────
    _apply_borders(ws, len(data_rows) + 2, n_cols)

    # ── Save ────────────────────────────────────────────────
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    wb.save(output_path)


# ── Border helper (shared by both writers) ─────────────────

def _apply_borders(ws, last_row: int, last_col: int) -> None:
    """Apply thin black borders to every cell in the data range."""
    thin_side = Side(style="thin", color="000000")
    cell_border = Border(
        left=thin_side, right=thin_side,
        top=thin_side, bottom=thin_side,
    )
    for row in range(1, last_row + 1):
        for col in range(1, last_col + 1):
            ws.cell(row=row, column=col).border = cell_border
