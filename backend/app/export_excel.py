from __future__ import annotations

import io
import math
import re
from typing import Literal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .models import ExtractedPage, TableData, normalize_grid

THIN_SIDE = Side(border_style="thin", color="FF1E293B")
CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
HEADER_FILL = PatternFill(fill_type="solid", start_color="FFDCE6F1", end_color="FFDCE6F1")

FONT_TITLE_MAIN = Font(name="Calibri", size=12, bold=True, color="FF0F172A")
FONT_TITLE_SUB = Font(name="Calibri", size=11, bold=True, color="FF1E293B")
FONT_TBL_HEADER = Font(name="Calibri", size=11, bold=True, color="FF0F172A")
FONT_TBL_GROUP = Font(name="Calibri", size=10.5, bold=True, color="FF0F172A")
FONT_TBL_DATA = Font(name="Calibri", size=10.5, bold=False, color="FF0F172A")
FONT_FOOTER = Font(name="Calibri", size=9.5, italic=True, color="FF475569")


def _sanitize_sheet_name(name: str, existing: set[str]) -> str:
    cleaned = re.sub(r"[\\/*?:\[\]]", " ", name).strip() or "Sheet"
    cleaned = re.sub(r"\s+", " ", cleaned)
    base = cleaned[:31]
    candidate = base
    idx = 2
    while candidate in existing:
        suffix = f" ({idx})"
        candidate = base[: 31 - len(suffix)] + suffix
        idx += 1
    existing.add(candidate)
    return candidate


def _col_is_compact(table: TableData, col_idx: int) -> bool:
    texts = [
        c.text.strip()
        for c in table.cells
        if c.col == col_idx and not c.is_header and c.text.strip()
    ]
    if not texts:
        return True
    lengths = sorted(len(t) for t in texts)
    median_len = lengths[len(lengths) // 2]
    return median_len <= 14


def _render_page_block(
    ws: Worksheet,
    page: ExtractedPage,
    start_row: int,
    col_width_tracker: dict[int, float],
) -> int:
    """Render one ExtractedPage onto ws starting at start_row. Returns next free row."""
    cur_row = start_row
    max_cols = max((t.num_cols for t in page.tables), default=1)
    max_cols = max(1, max_cols)

    # 1. Document headers above table
    for idx, hdr_line in enumerate(page.headers):
        cell = ws.cell(row=cur_row, column=1, value=hdr_line)
        cell.font = FONT_TITLE_MAIN if idx == 0 else FONT_TITLE_SUB
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        if max_cols > 1:
            ws.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=max_cols)
        ws.row_dimensions[cur_row].height = 22 if idx == 0 else 20
        cur_row += 1

    if page.headers:
        cur_row += 1  # Small visual gap before table

    # 2. Tables
    for table_raw in page.tables:
        table = normalize_grid(table_raw)
        tbl_top_row = cur_row

        compact_cols = {c: _col_is_compact(table, c) for c in range(table.num_cols)}

        # Compute column widths for this table
        total_table_chars = 88.0
        col_max_chars: list[int] = [6] * table.num_cols
        for cell in table.cells:
            if cell.colspan == 1:
                for line in cell.text.splitlines() or [""]:
                    col_max_chars[cell.col] = max(col_max_chars[cell.col], len(line))

        computed_widths: list[float] = []
        for c in range(table.num_cols):
            ratio_w = table.col_widths_ratio[c] * total_table_chars if c < len(table.col_widths_ratio) else 14.0
            char_w = float(col_max_chars[c]) + 3.5
            blended = max(10.0, min(48.0, max(ratio_w, min(char_w, 42.0))))
            computed_widths.append(blended)
            col_width_tracker[c + 1] = max(col_width_tracker.get(c + 1, 10.0), blended)

        # Track estimated height per row
        row_heights: dict[int, float] = {r: 20.0 for r in range(table.num_rows)}

        # Write root cell values and styles
        for cell in table.cells:
            excel_r = tbl_top_row + cell.row
            excel_c = 1 + cell.col
            ws_cell = ws.cell(row=excel_r, column=excel_c, value=cell.text)

            is_hdr = cell.is_header or (table.has_header and cell.row == 0)
            is_group_col = (cell.col == 0 and cell.rowspan > 1)

            if is_hdr:
                ws_cell.font = FONT_TBL_HEADER
                ws_cell.fill = HEADER_FILL
                ws_cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            elif is_group_col:
                ws_cell.font = FONT_TBL_GROUP
                ws_cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
            else:
                ws_cell.font = FONT_TBL_DATA
                horiz = "center" if (cell.text.strip() == "-" or compact_cols.get(cell.col, False)) else "left"
                ws_cell.alignment = Alignment(horizontal=horiz, vertical="center", wrap_text=True)

            if cell.rowspan > 1 or cell.colspan > 1:
                ws.merge_cells(
                    start_row=excel_r,
                    start_column=excel_c,
                    end_row=excel_r + cell.rowspan - 1,
                    end_column=excel_c + cell.colspan - 1,
                )

            # Estimate wrapped lines for row height
            avail_chars = sum(computed_widths[cell.col : cell.col + cell.colspan]) - 2.0
            avail_chars = max(8.0, avail_chars)
            txt_lines = cell.text.splitlines() or [""]
            wrapped_lines = sum(max(1, math.ceil(len(line) / avail_chars)) for line in txt_lines)
            needed_h = max(20.0, wrapped_lines * 15.0 + 6.0)
            if cell.rowspan == 1:
                row_heights[cell.row] = max(row_heights[cell.row], needed_h)
            else:
                per_sub = needed_h / float(cell.rowspan)
                for dr in range(cell.rowspan):
                    row_heights[cell.row + dr] = max(row_heights[cell.row + dr], per_sub)

        # CRITICAL: Apply borders to EVERY (r, c) inside the table rectangle (including merged non-root cells)
        for r in range(table.num_rows):
            excel_r = tbl_top_row + r
            ws.row_dimensions[excel_r].height = round(row_heights[r], 1)
            for c in range(table.num_cols):
                excel_c = 1 + c
                c_obj = ws.cell(row=excel_r, column=excel_c)
                c_obj.border = CELL_BORDER
                if table.has_header and r == 0:
                    c_obj.fill = HEADER_FILL

        cur_row = tbl_top_row + table.num_rows + 1

    # 3. Footers below table
    for ftr_line in page.footers:
        cell = ws.cell(row=cur_row, column=1, value=ftr_line)
        cell.font = FONT_FOOTER
        cell.alignment = Alignment(horizontal="left", vertical="center")
        cur_row += 1

    return cur_row


def _apply_column_widths(ws: Worksheet, col_width_tracker: dict[int, float]) -> None:
    for col_idx, width in col_width_tracker.items():
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = round(width, 2)


def generate_excel_bytes(
    pages: list[ExtractedPage],
    sheet_mode: Literal["separate", "combined", "both"] = "separate",
) -> bytes:
    """Build formatted .xlsx workbook bytes from extracted pages."""
    wb = Workbook()
    # Remove default blank sheet once we add real ones
    default_ws = wb.active
    used_names: set[str] = set()

    if not pages:
        default_ws.title = "Empty"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    if sheet_mode in ("combined", "both"):
        ws_comb = wb.create_sheet(title=_sanitize_sheet_name("All Pages" if sheet_mode == "combined" else "Combined", used_names))
        ws_comb.views.sheetView[0].showGridLines = True
        col_tracker: dict[int, float] = {}
        cur_row = 1
        for idx, page in enumerate(pages):
            if idx > 0:
                cur_row += 2
            cur_row = _render_page_block(ws_comb, page, cur_row, col_tracker)
        _apply_column_widths(ws_comb, col_tracker)

    if sheet_mode in ("separate", "both"):
        for page in pages:
            title = _sanitize_sheet_name(page.sheet_title or page.filename, used_names)
            ws = wb.create_sheet(title=title)
            ws.views.sheetView[0].showGridLines = True
            col_tracker = {}
            _render_page_block(ws, page, 1, col_tracker)
            _apply_column_widths(ws, col_tracker)

    wb.remove(default_ws)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
