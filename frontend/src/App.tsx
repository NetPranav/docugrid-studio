import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  ArrowUpDown,
  Columns2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Image as ImageIcon,
  ImagePlus,
  Loader2,
  Table2,
  X,
} from 'lucide-react';
import {
  downloadExcel,
  downloadWord,
  extractUploadedFiles,
  fetchSamples,
  loadFolderSamples,
} from './api';
import { EditableSheetPane } from './components/EditableSheetPane';
import { ImageOverlayPane } from './components/ImageOverlayPane';
import { UploadDropzone } from './components/UploadDropzone';
import type { ExtractedPage, SheetMode, TableCell, ViewMode } from './types';

export default function App() {
  const [pages, setPages] = useState<ExtractedPage[]>([]);
  const [originalPages, setOriginalPages] = useState<Record<string, ExtractedPage>>({});
  const [activeIdx, setActiveIdx] = useState(0);
  const [activeCell, setActiveCell] = useState<{
    tableIdx: number;
    row: number;
    col: number;
  } | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>('split');
  const [sheetMode, setSheetMode] = useState<SheetMode>('separate');
  const [skipDuplicates, setSkipDuplicates] = useState(true);
  const [isLoading, setIsLoading] = useState(false);
  const [isExporting, setIsExporting] = useState<'xlsx' | 'docx' | null>(null);
  const [banner, setBanner] = useState<{ type: 'info' | 'error'; text: string } | null>(null);
  const [sampleCounts, setSampleCounts] = useState({ unique: 0, total: 0 });
  const uploadInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetchSamples()
      .then((res) => setSampleCounts({ unique: res.unique_count, total: res.total_count }))
      .catch(() => {});
  }, []);

  const mergeNewPages = useCallback(
    (incoming: ExtractedPage[], skippedFromBatch: number) => {
      setPages((prev) => {
        const existingHashes = new Set(prev.map((p) => p.file_hash));
        const filtered: ExtractedPage[] = [];
        let skippedExisting = 0;

        for (const p of incoming) {
          if (skipDuplicates && existingHashes.has(p.file_hash)) {
            skippedExisting += 1;
            continue;
          }
          existingHashes.add(p.file_hash);
          filtered.push(p);
        }

        const next = [...prev, ...filtered];
        const totalSkipped = skippedFromBatch + skippedExisting;
        if (totalSkipped > 0) {
          setBanner({
            type: 'info',
            text: `Loaded ${filtered.length} unique page(s) and skipped ${totalSkipped} exact duplicate photo(s).`,
          });
        } else if (filtered.length > 0) {
          setBanner({
            type: 'info',
            text: `Converted ${filtered.length} photo(s) into structured table(s). Ready to export.`,
          });
        }
        return next;
      });

      setOriginalPages((prev) => {
        const copy = { ...prev };
        for (const p of incoming) {
          copy[p.id] = JSON.parse(JSON.stringify(p)) as ExtractedPage;
        }
        return copy;
      });
    },
    [skipDuplicates]
  );

  const handleUploadFiles = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return;
      setIsLoading(true);
      setBanner(null);
      try {
        const res = await extractUploadedFiles(files, skipDuplicates);
        mergeNewPages(res.pages, res.skipped_duplicates);
        setActiveCell(null);
      } catch (err) {
        setBanner({
          type: 'error',
          text: err instanceof Error ? err.message : 'Failed to extract uploaded photos.',
        });
      } finally {
        setIsLoading(false);
      }
    },
    [mergeNewPages, skipDuplicates]
  );

  const handleLoadSamples = useCallback(async () => {
    setIsLoading(true);
    setBanner(null);
    try {
      const res = await loadFolderSamples(skipDuplicates);
      setPages(res.pages);
      const origMap: Record<string, ExtractedPage> = {};
      for (const p of res.pages) {
        origMap[p.id] = JSON.parse(JSON.stringify(p)) as ExtractedPage;
      }
      setOriginalPages(origMap);
      setActiveIdx(0);
      setActiveCell(null);
      setBanner({
        type: 'info',
        text:
          res.skipped_duplicates > 0
            ? `Loaded ${res.pages.length} unique folder photos (skipped ${res.skipped_duplicates} exact duplicates).`
            : `Loaded ${res.pages.length} folder photos.`,
      });
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to load workspace folder photos.',
      });
    } finally {
      setIsLoading(false);
    }
  }, [skipDuplicates]);

  // Global Cmd+V image paste support
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const files: File[] = [];
      for (const item of Array.from(items)) {
        if (item.type.startsWith('image/')) {
          const f = item.getAsFile();
          if (f) files.push(f);
        }
      }
      if (files.length > 0) {
        void handleUploadFiles(files);
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [handleUploadFiles]);

  const currentPage = pages[activeIdx] ?? null;

  const updateCurrentPage = (updated: ExtractedPage) => {
    setPages((prev) => prev.map((p, i) => (i === activeIdx ? updated : p)));
  };

  const resetCurrentPage = () => {
    if (!currentPage) return;
    const orig = originalPages[currentPage.id];
    if (!orig) return;
    updateCurrentPage(JSON.parse(JSON.stringify(orig)) as ExtractedPage);
  };

  const autoSortPages = () => {
    setPages((prev) =>
      [...prev].sort((a, b) => a.page_order_hint - b.page_order_hint)
    );
    setActiveIdx(0);
  };

  const movePage = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= pages.length) return;
    setPages((prev) => {
      const copy = [...prev];
      const [item] = copy.splice(idx, 1);
      copy.splice(target, 0, item);
      return copy;
    });
    setActiveIdx(target);
  };

  const removePage = (idx: number) => {
    setPages((prev) => prev.filter((_, i) => i !== idx));
    setActiveIdx((prevIdx) => Math.max(0, Math.min(prevIdx, pages.length - 2)));
    setActiveCell(null);
  };

  const handleDownloadAllExcel = async () => {
    if (pages.length === 0) return;
    setIsExporting('xlsx');
    try {
      const savedPath = await downloadExcel(pages, sheetMode, 'converted_tables.xlsx');
      if (savedPath) {
        setBanner({ type: 'info', text: `Saved Excel workbook to ${savedPath}` });
      }
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Excel export failed.',
      });
    } finally {
      setIsExporting(null);
    }
  };

  const handleDownloadAllWord = async () => {
    if (pages.length === 0) return;
    setIsExporting('docx');
    try {
      const savedPath = await downloadWord(pages, 'converted_document.docx');
      if (savedPath) {
        setBanner({ type: 'info', text: `Saved Word document to ${savedPath}` });
      }
    } catch (err) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Word export failed.',
      });
    } finally {
      setIsExporting(null);
    }
  };

  return (
    <div
      className="flex h-screen flex-col bg-slate-100 text-slate-900"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        if (pages.length === 0) return;
        e.preventDefault();
        const files = Array.from(e.dataTransfer.files).filter((f) =>
          f.type.startsWith('image/') || /\.(jpe?g|png|webp|heic|heif|bmp|tiff?)$/i.test(f.name)
        );
        if (files.length > 0) void handleUploadFiles(files);
      }}
    >
      {/* Top Navbar */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5 shadow-xs">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-600 to-blue-600 text-white shadow-xs">
            <FileSpreadsheet className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-bold leading-tight text-slate-900">
              DocuGrid Studio
            </h1>
            <p className="text-xs text-slate-500">
              Photo to Excel (.xlsx) &amp; Word (.docx) Converter
            </p>
          </div>
        </div>

        <input
          ref={uploadInputRef}
          type="file"
          multiple
          accept="image/*,.heic,.heif"
          className="hidden"
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            if (files.length > 0) void handleUploadFiles(files);
            e.target.value = '';
          }}
        />

        <div className="flex flex-wrap items-center gap-2">
          <label className="mr-1 inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-slate-600">
            <input
              type="checkbox"
              checked={skipDuplicates}
              onChange={(e) => setSkipDuplicates(e.target.checked)}
              className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
            />
            Skip duplicates
          </label>

          {sampleCounts.total > 0 && (
            <button
              type="button"
              disabled={isLoading}
              onClick={handleLoadSamples}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-100 disabled:opacity-50"
            >
              <FolderOpen className="h-3.5 w-3.5 text-blue-600" />
              Folder Photos ({sampleCounts.unique})
            </button>
          )}

          <button
            type="button"
            disabled={isLoading}
            onClick={() => uploadInputRef.current?.click()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50"
          >
            {isLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ImagePlus className="h-3.5 w-3.5" />
            )}
            Upload Photos
          </button>

          {pages.length > 0 && (
            <>
              <div className="mx-1 h-5 w-px bg-slate-200" />

              <select
                value={sheetMode}
                onChange={(e) => setSheetMode(e.target.value as SheetMode)}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-blue-500 focus:outline-none"
                title="Excel worksheet layout"
              >
                <option value="separate">Excel: Separate Sheets</option>
                <option value="combined">Excel: Combined Sheet</option>
                <option value="both">Excel: Combined + Separate</option>
              </select>

              <button
                type="button"
                disabled={isExporting !== null}
                onClick={handleDownloadAllExcel}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-50"
              >
                {isExporting === 'xlsx' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileSpreadsheet className="h-3.5 w-3.5" />
                )}
                Download Excel (.xlsx)
              </button>

              <button
                type="button"
                disabled={isExporting !== null}
                onClick={handleDownloadAllWord}
                className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
              >
                {isExporting === 'docx' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileText className="h-3.5 w-3.5" />
                )}
                Download Word (.docx)
              </button>
            </>
          )}
        </div>
      </header>

      {/* Banner */}
      {banner && (
        <div
          className={`flex items-center justify-between px-4 py-2 text-xs font-medium ${
            banner.type === 'error'
              ? 'bg-rose-50 text-rose-800 border-b border-rose-200'
              : 'bg-blue-50 text-blue-800 border-b border-blue-200'
          }`}
        >
          <span>{banner.text}</span>
          <button type="button" onClick={() => setBanner(null)} className="p-0.5 hover:opacity-70">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Loading overlay */}
      {isLoading && (
        <div className="flex items-center justify-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs font-semibold text-amber-800">
          <Loader2 className="h-4 w-4 animate-spin" />
          Running Vision OCR &amp; 2D table grid reconstruction...
        </div>
      )}

      {/* Main workspace */}
      {pages.length === 0 ? (
        <UploadDropzone
          onFilesSelected={(f) => void handleUploadFiles(f)}
          onLoadSamples={() => void handleLoadSamples()}
          sampleUniqueCount={sampleCounts.unique}
          sampleTotalCount={sampleCounts.total}
          isLoading={isLoading}
        />
      ) : (
        <div className="flex flex-1 flex-col overflow-hidden">
          {/* Page Tabs Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {pages.map((p, idx) => {
                const tbl = p.tables[0];
                const dims = tbl ? `${tbl.num_rows}×${tbl.num_cols}` : 'doc';
                const active = idx === activeIdx;
                return (
                  <div
                    key={p.id + idx}
                    className={`group flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition ${
                      active
                        ? 'border-blue-500 bg-white font-semibold text-blue-700 shadow-xs'
                        : 'border-slate-200 bg-slate-100/70 text-slate-600 hover:bg-white'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setActiveIdx(idx);
                        setActiveCell(null);
                      }}
                      className="flex items-center gap-1.5"
                    >
                      <span>{p.sheet_title || p.filename}</span>
                      <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                        {dims}
                      </span>
                    </button>
                    {active && pages.length > 1 && (
                      <span className="ml-1 flex items-center gap-0.5">
                        <button
                          type="button"
                          onClick={() => movePage(idx, -1)}
                          disabled={idx === 0}
                          className="rounded p-0.5 hover:bg-slate-100 disabled:opacity-30"
                          title="Move left"
                        >
                          <ArrowLeft className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => movePage(idx, 1)}
                          disabled={idx === pages.length - 1}
                          className="rounded p-0.5 hover:bg-slate-100 disabled:opacity-30"
                          title="Move right"
                        >
                          <ArrowRight className="h-3 w-3" />
                        </button>
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => removePage(idx)}
                      className="rounded p-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      title="Remove page"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                );
              })}

              {pages.length > 1 && (
                <button
                  type="button"
                  onClick={autoSortPages}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100"
                  title="Sort pages by detected week/page number"
                >
                  <ArrowUpDown className="h-3 w-3" />
                  Auto-Sort
                </button>
              )}
            </div>

            <div className="flex items-center gap-2">
              {currentPage && (
                <div className="flex items-center gap-1.5">
                  <span className="text-[11px] font-medium text-slate-500">Sheet Name:</span>
                  <input
                    type="text"
                    value={currentPage.sheet_title}
                    onChange={(e) =>
                      updateCurrentPage({ ...currentPage, sheet_title: e.target.value })
                    }
                    className="w-32 rounded border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-800 focus:border-blue-500 focus:outline-none"
                  />
                </div>
              )}

              <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
                <button
                  type="button"
                  onClick={() => setViewMode('split')}
                  className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium ${
                    viewMode === 'split'
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <Columns2 className="h-3 w-3" /> Split
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode('table')}
                  className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium ${
                    viewMode === 'table'
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <Table2 className="h-3 w-3" /> Table
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode('photo')}
                  className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium ${
                    viewMode === 'photo'
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <ImageIcon className="h-3 w-3" /> Photo
                </button>
              </div>
            </div>
          </div>

          {/* Split Inspector */}
          {currentPage && (
            <div className="flex-1 overflow-hidden p-3">
              <div
                className={`grid h-full gap-3 ${
                  viewMode === 'split'
                    ? 'grid-cols-1 lg:grid-cols-12'
                    : 'grid-cols-1'
                }`}
              >
                {viewMode !== 'table' && (
                  <div className={viewMode === 'split' ? 'lg:col-span-5 h-full overflow-hidden' : 'h-full overflow-hidden'}>
                    <ImageOverlayPane
                      page={currentPage}
                      activeCell={activeCell}
                      onSelectCell={(tIdx: number, cell: TableCell) =>
                        setActiveCell({ tableIdx: tIdx, row: cell.row, col: cell.col })
                      }
                    />
                  </div>
                )}
                {viewMode !== 'photo' && (
                  <div className={viewMode === 'split' ? 'lg:col-span-7 h-full overflow-hidden' : 'h-full overflow-hidden'}>
                    <EditableSheetPane
                      page={currentPage}
                      activeCell={activeCell}
                      onFocusCell={(tIdx, row, col) =>
                        setActiveCell({ tableIdx: tIdx, row, col })
                      }
                      onUpdatePage={updateCurrentPage}
                      onResetPage={resetCurrentPage}
                      onExportCurrentExcel={async () => {
                        try {
                          const savedPath = await downloadExcel(
                            [currentPage],
                            'separate',
                            `${currentPage.sheet_title || 'page'}.xlsx`
                          );
                          if (savedPath) {
                            setBanner({ type: 'info', text: `Saved Excel workbook to ${savedPath}` });
                          }
                        } catch (err) {
                          setBanner({
                            type: 'error',
                            text: err instanceof Error ? err.message : 'Excel export failed.',
                          });
                        }
                      }}
                      onExportCurrentWord={async () => {
                        try {
                          const savedPath = await downloadWord(
                            [currentPage],
                            `${currentPage.sheet_title || 'page'}.docx`
                          );
                          if (savedPath) {
                            setBanner({ type: 'info', text: `Saved Word document to ${savedPath}` });
                          }
                        } catch (err) {
                          setBanner({
                            type: 'error',
                            text: err instanceof Error ? err.message : 'Word export failed.',
                          });
                        }
                      }}
                    />
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
