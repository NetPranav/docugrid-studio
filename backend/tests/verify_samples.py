from __future__ import annotations

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from docx import Document
from openpyxl import load_workbook

from app.export_excel import generate_excel_bytes
from app.export_word import generate_word_bytes
from app.main import _scan_workspace_samples, load_samples
from app.models import LoadSamplesRequest

RUNTIME_DIR = Path(__file__).resolve().parent.parent / ".runtime"
RUNTIME_DIR.mkdir(parents=True, exist_ok=True)


def main() -> None:
    samples = _scan_workspace_samples()
    unique = [s for s in samples if not s.is_duplicate]
    dups = [s for s in samples if s.is_duplicate]
    assert len(samples) == 8, f"Expected 8 workspace JPEGs, found {len(samples)}"
    assert len(unique) == 4, f"Expected 4 unique JPEGs, found {len(unique)}"
    assert len(dups) == 4, f"Expected 4 duplicate JPEGs, found {len(dups)}"
    print(f"[OK] Sample scan: {len(unique)} unique, {len(dups)} duplicates")

    res = load_samples(LoadSamplesRequest(skip_duplicates=True))
    assert res.skipped_duplicates == 4, f"Expected 4 skipped duplicates, got {res.skipped_duplicates}"
    pages = res.pages
    assert len(pages) == 4, f"Expected 4 extracted pages, got {len(pages)}"

    expected_specs = [
        ("1st WEEK", "(1st WEEK)", 34, [6, 5, 5, 5, 5, 5, 2]),
        ("2nd WEEK", "(2nd WEEK)", 33, [5, 5, 5, 5, 5, 5, 2]),
        ("3rd WEEK", "(3rd WEEK)", 33, [5, 5, 5, 5, 5, 5, 2]),
        ("4th WEEK", "(4th WEEK)", 28, [5, 5, 5, 5, 5, 2]),
    ]

    for idx, (exp_title, exp_hdr_sub, exp_rows, exp_spans) in enumerate(expected_specs):
        p = pages[idx]
        assert p.sheet_title == exp_title, f"Page {idx} sheet_title={p.sheet_title!r}, expected {exp_title!r}"
        assert any(exp_hdr_sub in h for h in p.headers), f"Missing {exp_hdr_sub!r} in headers={p.headers}"
        assert len(p.tables) == 1, f"Page {exp_title} expected 1 table, got {len(p.tables)}"

        t = p.tables[0]
        assert t.num_cols == 6, f"Page {exp_title} cols={t.num_cols}, expected 6"
        assert t.num_rows == exp_rows, f"Page {exp_title} rows={t.num_rows}, expected {exp_rows}"

        hdr_cells = [c.text for c in sorted((c for c in t.cells if c.row == 0), key=lambda c: c.col)]
        assert hdr_cells == ["Day", "Pd", "Subject", "Type", "Loc", "Resp"], (
            f"Page {exp_title} header row mismatch: {hdr_cells}"
        )

        col0_cells = sorted((c for c in t.cells if c.col == 0 and c.row > 0), key=lambda c: c.row)
        got_spans = [c.rowspan for c in col0_cells]
        assert got_spans == exp_spans, f"Page {exp_title} col0 spans={got_spans}, expected {exp_spans}"

        # Check no "Smi" OCR artifacts remain
        smi_hits = [c.text for c in t.cells if "Smi" in c.text]
        assert not smi_hits, f"Page {exp_title} contains 'Smi' OCR errors: {smi_hits}"

        # Check Lunch dash cells and blank Resp cells
        lunch_rows = [c.row for c in t.cells if c.text == "Lunch"]
        assert len(lunch_rows) >= 5, f"Page {exp_title} expected >=5 Lunch rows, got {len(lunch_rows)}"
        for lr in lunch_rows:
            row_map = {c.col: c.text for c in t.cells if c.row == lr}
            assert row_map.get(3) == "-", f"Page {exp_title} row {lr} col 3 (Type)={row_map.get(3)!r}, expected '-'"
            assert row_map.get(4) == "-", f"Page {exp_title} row {lr} col 4 (Loc)={row_map.get(4)!r}, expected '-'"
            assert row_map.get(5) == "", f"Page {exp_title} row {lr} col 5 (Resp)={row_map.get(5)!r}, expected ''"

        print(f"[OK] {exp_title}: {t.num_rows}x{t.num_cols}, spans={got_spans}, lunch_rows={len(lunch_rows)}")

    # Test Excel separate mode
    xlsx_bytes = generate_excel_bytes(pages, sheet_mode="separate")
    xlsx_path = RUNTIME_DIR / "test_output.xlsx"
    xlsx_path.write_bytes(xlsx_bytes)
    wb = load_workbook(xlsx_path)
    assert wb.sheetnames == ["1st WEEK", "2nd WEEK", "3rd WEEK", "4th WEEK"], f"Unexpected sheetnames: {wb.sheetnames}"
    for name in wb.sheetnames:
        ws = wb[name]
        assert len(ws.merged_cells.ranges) >= 8, f"Sheet {name} has too few merges: {len(ws.merged_cells.ranges)}"
    print(f"[OK] Excel separate export verified: {xlsx_path} ({len(xlsx_bytes)} bytes, sheets={wb.sheetnames})")

    # Test Excel combined mode
    xlsx_comb = generate_excel_bytes(pages, sheet_mode="combined")
    xlsx_comb_path = RUNTIME_DIR / "test_output_combined.xlsx"
    xlsx_comb_path.write_bytes(xlsx_comb)
    wb_comb = load_workbook(xlsx_comb_path)
    assert wb_comb.sheetnames == ["All Pages"], f"Unexpected combined sheetnames: {wb_comb.sheetnames}"
    print(f"[OK] Excel combined export verified: {xlsx_comb_path} ({len(xlsx_comb)} bytes)")

    # Test Word export
    docx_bytes = generate_word_bytes(pages)
    docx_path = RUNTIME_DIR / "test_output.docx"
    docx_path.write_bytes(docx_bytes)
    doc = Document(docx_path)
    assert len(doc.tables) == 4, f"Expected 4 tables in .docx, got {len(doc.tables)}"
    for idx, (_, _, exp_rows, _) in enumerate(expected_specs):
        tbl = doc.tables[idx]
        assert len(tbl.rows) == exp_rows, f"Word table {idx} rows={len(tbl.rows)}, expected {exp_rows}"
        assert len(tbl.columns) == 6, f"Word table {idx} cols={len(tbl.columns)}, expected 6"
        hdr = [tbl.cell(0, c).text for c in range(6)]
        assert hdr == ["Day", "Pd", "Subject", "Type", "Loc", "Resp"], f"Word table {idx} hdr={hdr}"
    print(f"[OK] Word export verified: {docx_path} ({len(docx_bytes)} bytes, 4 tables)")
    print("ALL SAMPLE & EXPORT ASSERTIONS PASSED!")


if __name__ == "__main__":
    main()
