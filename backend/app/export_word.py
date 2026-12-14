from __future__ import annotations

import io
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

from .models import ExtractedPage, normalize_grid


def _set_cell_shading(cell, hex_color: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_row_repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    tblHeader = OxmlElement("w:tblHeader")
    trPr.append(tblHeader)


def _set_row_cant_split(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    cantSplit = OxmlElement("w:cantSplit")
    trPr.append(cantSplit)


def _set_cell_margins(cell, top: int = 50, bottom: int = 50, left: int = 90, right: int = 90) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def generate_word_bytes(pages: list[ExtractedPage]) -> bytes:
    """Build formatted .docx document bytes from extracted pages."""
    doc = Document()

    # Configure A4 page with clean 0.55 inch margins
    for section in doc.sections:
        section.page_width = Inches(8.27)
        section.page_height = Inches(11.69)
        section.top_margin = Inches(0.55)
        section.bottom_margin = Inches(0.55)
        section.left_margin = Inches(0.55)
        section.right_margin = Inches(0.55)

    usable_width_in = 8.27 - 1.10  # ~7.17 in

    for page_idx, page in enumerate(pages):
        if page_idx > 0:
            doc.add_page_break()

        # Page header lines
        for h_idx, hdr_line in enumerate(page.headers):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2 if h_idx < len(page.headers) - 1 else 6)
            run = p.add_run(hdr_line)
            run.bold = True
            run.font.name = "Calibri"
            run.font.size = Pt(12.5 if h_idx == 0 else 11)
            run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

        for t_idx, raw_table in enumerate(page.tables):
            if t_idx > 0:
                spacer = doc.add_paragraph()
                spacer.paragraph_format.space_before = Pt(4)
                spacer.paragraph_format.space_after = Pt(4)

            table_data = normalize_grid(raw_table)
            doc_tbl = doc.add_table(rows=table_data.num_rows, cols=table_data.num_cols)
            doc_tbl.style = "Table Grid"
            doc_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            doc_tbl.autofit = False

            col_widths_in = [
                max(0.45, usable_width_in * ratio)
                for ratio in table_data.col_widths_ratio
            ]
            # Normalize to fit usable_width_in exactly
            w_sum = sum(col_widths_in)
            col_widths_in = [w * (usable_width_in / w_sum) for w in col_widths_in]

            for r_idx, row in enumerate(doc_tbl.rows):
                _set_row_cant_split(row)
                if table_data.has_header and r_idx == 0:
                    _set_row_repeat_header(row)
                for c_idx, cell in enumerate(row.cells):
                    cell.width = Inches(col_widths_in[c_idx])

            # Compute compact column heuristic
            compact_cols = set()
            for c_idx in range(table_data.num_cols):
                lens = sorted(
                    len(c.text.strip())
                    for c in table_data.cells
                    if c.col == c_idx and not c.is_header and c.text.strip()
                )
                if not lens or lens[len(lens) // 2] <= 14:
                    compact_cols.add(c_idx)

            # Merge spans first, then populate text & formatting
            for cell_data in table_data.cells:
                r = cell_data.row
                c = cell_data.col
                target = doc_tbl.cell(r, c)
                if cell_data.rowspan > 1 or cell_data.colspan > 1:
                    end_cell = doc_tbl.cell(r + cell_data.rowspan - 1, c + cell_data.colspan - 1)
                    target = target.merge(end_cell)

                is_hdr = cell_data.is_header or (table_data.has_header and r == 0)
                is_group = (c == 0 and cell_data.rowspan > 1)

                target.vertical_alignment = WD_ALIGN_VERTICAL.TOP if is_group else WD_ALIGN_VERTICAL.CENTER
                _set_cell_margins(target, top=40, bottom=40, left=75, right=75)
                if is_hdr:
                    _set_cell_shading(target, "DCE6F1")

                p = target.paragraphs[0]
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                if is_hdr or is_group or cell_data.text.strip() == "-" or c in compact_cols:
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                else:
                    p.alignment = WD_ALIGN_PARAGRAPH.LEFT

                run = p.add_run(cell_data.text)
                run.font.name = "Calibri"
                run.font.size = Pt(10 if is_hdr else 9.5)
                run.bold = is_hdr or is_group
                run.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

        for ftr_line in page.footers:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(ftr_line)
            run.italic = True
            run.font.name = "Calibri"
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
