import React, { useMemo, useState } from 'react';
import {
  Check,
  ClipboardCopy,
  FileSpreadsheet,
  FileText,
  Plus,
  RotateCcw,
  Trash2,
} from 'lucide-react';
import { saveBlobCrossPlatform } from '../api';
import type { ExtractedPage, TableCell, TableData } from '../types';

interface EditableSheetPaneProps {
  page: ExtractedPage;
  activeCell: { tableIdx: number; row: number; col: number } | null;
  onFocusCell: (tableIdx: number, row: number, col: number) => void;
  onUpdatePage: (updated: ExtractedPage) => void;
  onResetPage: () => void;
  onExportCurrentExcel: () => void;
  onExportCurrentWord: () => void;
}

function buildRenderGrid(table: TableData) {
  const rows: TableCell[][] = Array.from({ length: table.num_rows }, () => []);
  for (const cell of table.cells) {
    if (cell.row >= 0 && cell.row < table.num_rows) {
      rows[cell.row].push(cell);
    }
  }
  for (const r of rows) {
    r.sort((a, b) => a.col - b.col);
  }
  return rows;
}

function tableToTSV(page: ExtractedPage): string {
  const lines: string[] = [];
  for (const h of page.headers) {
    lines.push(h);
  }
  for (const table of page.tables) {
    const grid: string[][] = Array.from({ length: table.num_rows }, () =>
      Array(table.num_cols).fill('')
    );
    for (const c of table.cells) {
      if (c.row < table.num_rows && c.col < table.num_cols) {
        grid[c.row][c.col] = c.text.replace(/\s+/g, ' ').trim();
      }
    }
    for (const row of grid) {
      lines.push(row.join('\t'));
    }
  }
  return lines.join('\n');
}

function tableToCSV(page: ExtractedPage): string {
  const escape = (val: string) => {
    const s = val.replace(/\r?\n/g, ' ');
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines: string[] = [];
  for (const h of page.headers) {
    lines.push(escape(h));
  }
  for (const table of page.tables) {
    const grid: string[][] = Array.from({ length: table.num_rows }, () =>
      Array(table.num_cols).fill('')
    );
    for (const c of table.cells) {
      if (c.row < table.num_rows && c.col < table.num_cols) {
        grid[c.row][c.col] = c.text;
      }
    }
    for (const row of grid) {
      lines.push(row.map(escape).join(','));
    }
  }
  return lines.join('\n');
}

export const EditableSheetPane: React.FC<EditableSheetPaneProps> = ({
  page,
  activeCell,
  onFocusCell,
  onUpdatePage,
  onResetPage,
  onExportCurrentExcel,
  onExportCurrentWord,
}) => {
  const [copied, setCopied] = useState(false);

  const renderedTables = useMemo(
    () => page.tables.map((t) => buildRenderGrid(t)),
    [page.tables]
  );

  const updateCellText = (tableIdx: number, row: number, col: number, text: string) => {
    const nextTables = page.tables.map((tbl, idx) => {
      if (idx !== tableIdx) return tbl;
      return {
        ...tbl,
        cells: tbl.cells.map((c) =>
          c.row === row && c.col === col ? { ...c, text } : c
        ),
      };
    });
    onUpdatePage({ ...page, tables: nextTables });
  };

  const addRow = (tableIdx: number) => {
    const nextTables = page.tables.map((tbl, idx) => {
      if (idx !== tableIdx) return tbl;
      const r = tbl.num_rows;
      const extra: TableCell[] = Array.from({ length: tbl.num_cols }, (_, c) => ({
        row: r,
        col: c,
        rowspan: 1,
        colspan: 1,
        text: '',
        is_header: false,
      }));
      return { ...tbl, num_rows: r + 1, cells: [...tbl.cells, ...extra] };
    });
    onUpdatePage({ ...page, tables: nextTables });
  };

  const removeLastRow = (tableIdx: number) => {
    const nextTables = page.tables.map((tbl, idx) => {
      if (idx !== tableIdx || tbl.num_rows <= 1) return tbl;
      const targetLast = tbl.num_rows - 1;
      const nextCells = tbl.cells
        .filter((c) => c.row < targetLast)
        .map((c) =>
          c.row + c.rowspan > targetLast
            ? { ...c, rowspan: Math.max(1, targetLast - c.row) }
            : c
        );
      return { ...tbl, num_rows: targetLast, cells: nextCells };
    });
    onUpdatePage({ ...page, tables: nextTables });
  };

  const addColumn = (tableIdx: number) => {
    const nextTables = page.tables.map((tbl, idx) => {
      if (idx !== tableIdx) return tbl;
      const c = tbl.num_cols;
      const extra: TableCell[] = Array.from({ length: tbl.num_rows }, (_, r) => ({
        row: r,
        col: c,
        rowspan: 1,
        colspan: 1,
        text: r === 0 ? `Col ${c + 1}` : '',
        is_header: tbl.has_header && r === 0,
      }));
      const newRatios = [...tbl.col_widths_ratio, 0.12];
      const sum = newRatios.reduce((a, b) => a + b, 0);
      return {
        ...tbl,
        num_cols: c + 1,
        col_widths_ratio: newRatios.map((x) => x / sum),
        cells: [...tbl.cells, ...extra],
      };
    });
    onUpdatePage({ ...page, tables: nextTables });
  };

  const handleCopyTSV = async () => {
    await navigator.clipboard.writeText(tableToTSV(page));
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handleDownloadCSV = async () => {
    const csv = tableToCSV(page);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    await saveBlobCrossPlatform(blob, `${page.sheet_title || 'table'}.csv`);
  };

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/80 px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">
            Editable Sheet Preview
          </span>
          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
            {page.extraction_mode === 'ruled_grid' ? 'Ruled Grid' : page.extraction_mode} •{' '}
            {Math.round(page.confidence * 100)}% OCR
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={handleCopyTSV}
            className="inline-flex items-center gap-1 rounded-lg bg-white px-2.5 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 transition hover:bg-slate-100"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-600" />
                Copied!
              </>
            ) : (
              <>
                <ClipboardCopy className="h-3.5 w-3.5" />
                Copy Table
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleDownloadCSV}
            className="rounded-lg bg-white px-2.5 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 transition hover:bg-slate-100"
          >
            .CSV
          </button>

          <button
            type="button"
            onClick={onExportCurrentExcel}
            className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200 transition hover:bg-emerald-100"
          >
            <FileSpreadsheet className="h-3.5 w-3.5" />
            This Page .XLSX
          </button>

          <button
            type="button"
            onClick={onExportCurrentWord}
            className="inline-flex items-center gap-1 rounded-lg bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 ring-1 ring-blue-200 transition hover:bg-blue-100"
          >
            <FileText className="h-3.5 w-3.5" />
            This Page .DOCX
          </button>

          <button
            type="button"
            onClick={onResetPage}
            className="inline-flex items-center gap-1 rounded-lg bg-white px-2 py-1 text-xs font-medium text-slate-600 ring-1 ring-slate-200 transition hover:bg-slate-100"
            title="Revert edits on this page"
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto p-4">
        {/* Editable Headers */}
        <div className="mb-4 space-y-1.5 rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Document Header Lines
            </span>
            <button
              type="button"
              onClick={() =>
                onUpdatePage({ ...page, headers: [...page.headers, 'New Header'] })
              }
              className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 hover:text-blue-700"
            >
              <Plus className="h-3 w-3" /> Add Header
            </button>
          </div>
          {page.headers.map((hdr, idx) => (
            <div key={idx} className="flex items-center gap-2">
              <input
                type="text"
                value={hdr}
                onChange={(e) => {
                  const next = [...page.headers];
                  next[idx] = e.target.value;
                  onUpdatePage({ ...page, headers: next });
                }}
                className="w-full rounded border border-transparent bg-white px-2.5 py-1 text-center text-sm font-bold text-slate-900 ring-1 ring-slate-200 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
              />
              <button
                type="button"
                onClick={() =>
                  onUpdatePage({
                    ...page,
                    headers: page.headers.filter((_, i) => i !== idx),
                  })
                }
                className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                title="Remove header line"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>

        {/* Tables */}
        {page.tables.map((table, tIdx) => {
          const rows = renderedTables[tIdx] || [];
          return (
            <div key={tIdx} className="mb-6">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">
                  Table {tIdx + 1}: {table.num_rows} rows × {table.num_cols} columns (click any cell to edit)
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => addRow(tIdx)}
                    className="inline-flex items-center gap-1 rounded bg-white px-2 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-slate-100"
                  >
                    <Plus className="h-3 w-3" /> Row
                  </button>
                  <button
                    type="button"
                    onClick={() => addColumn(tIdx)}
                    className="inline-flex items-center gap-1 rounded bg-white px-2 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-slate-100"
                  >
                    <Plus className="h-3 w-3" /> Col
                  </button>
                  <button
                    type="button"
                    onClick={() => removeLastRow(tIdx)}
                    className="inline-flex items-center gap-1 rounded bg-white px-2 py-1 text-xs font-medium text-rose-600 ring-1 ring-slate-200 hover:bg-rose-50"
                  >
                    <Trash2 className="h-3 w-3" /> Last Row
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto rounded-lg border border-slate-300">
                <table className="w-full border-collapse text-xs">
                  <tbody>
                    {rows.map((rowCells, rIdx) => (
                      <tr key={rIdx}>
                        {rowCells.map((cell) => {
                          const isActive =
                            activeCell?.tableIdx === tIdx &&
                            activeCell.row === cell.row &&
                            activeCell.col === cell.col;
                          const isHdr = cell.is_header || (table.has_header && cell.row === 0);
                          const isGroup = cell.col === 0 && cell.rowspan > 1;

                          return (
                            <td
                              key={`${cell.row}-${cell.col}`}
                              rowSpan={cell.rowspan}
                              colSpan={cell.colspan}
                              onClick={() => onFocusCell(tIdx, cell.row, cell.col)}
                              className={`border border-slate-300 p-0 align-middle transition-colors ${
                                isHdr
                                  ? 'bg-[#DCE6F1] font-bold text-slate-900'
                                  : isGroup
                                    ? 'bg-slate-50/70 font-semibold text-slate-900 align-top'
                                    : 'bg-white text-slate-800'
                              } ${isActive ? 'ring-2 ring-inset ring-blue-600' : ''}`}
                            >
                              <textarea
                                value={cell.text}
                                rows={Math.max(1, Math.min(4, Math.ceil((cell.text.length || 1) / 26)))}
                                onFocus={() => onFocusCell(tIdx, cell.row, cell.col)}
                                onChange={(e) =>
                                  updateCellText(tIdx, cell.row, cell.col, e.target.value)
                                }
                                className={`w-full min-w-[54px] resize-none bg-transparent px-2 py-1.5 text-xs leading-snug focus:outline-none ${
                                  isHdr || isGroup || cell.text.trim() === '-'
                                    ? 'text-center'
                                    : 'text-left'
                                } ${isHdr || isGroup ? 'font-semibold' : 'font-normal'}`}
                              />
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
