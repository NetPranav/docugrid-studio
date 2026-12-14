from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


class Point2D(BaseModel):
    x: float
    y: float


class BBox(BaseModel):
    x: float
    y: float
    w: float
    h: float


class OCRLine(BaseModel):
    text: str
    confidence: float = 1.0
    bbox: BBox
    topLeft: Optional[Point2D] = None
    topRight: Optional[Point2D] = None
    bottomRight: Optional[Point2D] = None
    bottomLeft: Optional[Point2D] = None


class TableCell(BaseModel):
    row: int
    col: int
    rowspan: int = 1
    colspan: int = 1
    text: str = ""
    is_header: bool = False
    bbox: Optional[BBox] = None


class TableData(BaseModel):
    num_rows: int
    num_cols: int
    has_header: bool = True
    col_widths_ratio: list[float] = Field(default_factory=list)
    cells: list[TableCell] = Field(default_factory=list)


class ExtractedPage(BaseModel):
    id: str
    filename: str
    file_hash: str
    image_url: str
    width: int
    height: int
    page_order_hint: int = 9999
    sheet_title: str = "Sheet"
    headers: list[str] = Field(default_factory=list)
    tables: list[TableData] = Field(default_factory=list)
    footers: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    extraction_mode: str = "ruled_grid"


class ExtractResponse(BaseModel):
    pages: list[ExtractedPage]
    skipped_duplicates: int = 0


class SampleInfo(BaseModel):
    filename: str
    file_hash: str
    size_bytes: int
    is_duplicate: bool
    duplicate_of: Optional[str] = None


class SamplesListResponse(BaseModel):
    samples: list[SampleInfo]
    unique_count: int
    total_count: int


class LoadSamplesRequest(BaseModel):
    filenames: Optional[list[str]] = None
    skip_duplicates: bool = True


class ExportExcelRequest(BaseModel):
    pages: list[ExtractedPage]
    sheet_mode: Literal["separate", "combined", "both"] = "separate"
    filename: str = "converted_tables.xlsx"


class ExportWordRequest(BaseModel):
    pages: list[ExtractedPage]
    filename: str = "converted_document.docx"


def normalize_grid(table: TableData) -> TableData:
    """Guarantee every (r, c) in num_rows x num_cols is covered exactly once by root cells."""
    num_rows = max(1, table.num_rows)
    num_cols = max(1, table.num_cols)

    cell_map: dict[tuple[int, int], TableCell] = {}
    for cell in sorted(table.cells, key=lambda c: (c.row, c.col)):
        if 0 <= cell.row < num_rows and 0 <= cell.col < num_cols:
            cell_map[(cell.row, cell.col)] = cell

    covered: list[list[bool]] = [[False] * num_cols for _ in range(num_rows)]
    normalized_cells: list[TableCell] = []

    for r in range(num_rows):
        for c in range(num_cols):
            if covered[r][c]:
                continue
            cell = cell_map.get((r, c))
            if cell is None:
                rs = 1
                cs = 1
                text = ""
                is_header = table.has_header and r == 0
                bbox = None
            else:
                rs = max(1, min(cell.rowspan, num_rows - r))
                cs = max(1, min(cell.colspan, num_cols - c))
                # Shrink span if it collides with already-covered cells
                valid_cs = 1
                for dc in range(1, cs):
                    if covered[r][c + dc]:
                        break
                    valid_cs += 1
                cs = valid_cs
                valid_rs = 1
                for dr in range(1, rs):
                    if any(covered[r + dr][c + dc] for dc in range(cs)):
                        break
                    valid_rs += 1
                rs = valid_rs
                text = cell.text
                is_header = cell.is_header or (table.has_header and r == 0)
                bbox = cell.bbox

            for dr in range(rs):
                for dc in range(cs):
                    covered[r + dr][c + dc] = True

            normalized_cells.append(
                TableCell(
                    row=r,
                    col=c,
                    rowspan=rs,
                    colspan=cs,
                    text=text,
                    is_header=is_header,
                    bbox=bbox,
                )
            )

    widths = list(table.col_widths_ratio)
    if len(widths) != num_cols or sum(widths) <= 0:
        widths = [1.0 / num_cols] * num_cols
    else:
        total_w = sum(widths)
        widths = [w / total_w for w in widths]

    return TableData(
        num_rows=num_rows,
        num_cols=num_cols,
        has_header=table.has_header,
        col_widths_ratio=widths,
        cells=normalized_cells,
    )
