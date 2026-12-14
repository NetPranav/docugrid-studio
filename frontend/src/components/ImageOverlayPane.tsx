import React, { useEffect, useRef, useState } from 'react';
import { Eye, EyeOff, ZoomIn, ZoomOut, Maximize2 } from 'lucide-react';
import type { ExtractedPage, TableCell } from '../types';

interface ImageOverlayPaneProps {
  page: ExtractedPage;
  activeCell: { tableIdx: number; row: number; col: number } | null;
  onSelectCell: (tableIdx: number, cell: TableCell) => void;
}

export const ImageOverlayPane: React.FC<ImageOverlayPaneProps> = ({
  page,
  activeCell,
  onSelectCell,
}) => {
  const [zoom, setZoom] = useState<'fit' | number>('fit');
  const [showOverlay, setShowOverlay] = useState(true);
  const activeRectRef = useRef<SVGRectElement | null>(null);

  useEffect(() => {
    if (activeRectRef.current) {
      activeRectRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
    }
  }, [activeCell]);

  const zoomPercent = zoom === 'fit' ? null : Math.round(zoom * 100);

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/80 px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">
            Source Photo
          </span>
          <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
            {page.width}×{page.height}
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setShowOverlay((v) => !v)}
            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-medium transition ${
              showOverlay
                ? 'bg-blue-100 text-blue-700'
                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
            }`}
            title="Toggle detected table cell boxes"
          >
            {showOverlay ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
            Grid Overlay
          </button>

          <div className="mx-1 h-4 w-px bg-slate-300" />

          <button
            type="button"
            onClick={() => setZoom('fit')}
            className={`rounded-lg px-2 py-1 text-xs font-medium transition ${
              zoom === 'fit'
                ? 'bg-slate-800 text-white'
                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100'
            }`}
          >
            <Maximize2 className="inline h-3 w-3 mr-1" />
            Fit
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.5, (z === 'fit' ? 1 : z) - 0.25))}
            className="rounded-lg bg-white p-1 text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"
            title="Zoom out"
          >
            <ZoomOut className="h-3.5 w-3.5" />
          </button>
          <span className="min-w-[40px] text-center text-xs font-medium text-slate-600">
            {zoomPercent ? `${zoomPercent}%` : 'Fit'}
          </span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(2.5, (z === 'fit' ? 1 : z) + 0.25))}
            className="rounded-lg bg-white p-1 text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"
            title="Zoom in"
          >
            <ZoomIn className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto bg-slate-100/80 p-3">
        <div
          className="relative mx-auto shadow-md"
          style={
            zoom === 'fit'
              ? { width: '100%', maxWidth: `${page.width}px` }
              : { width: `${Math.round(page.width * zoom)}px` }
          }
        >
          <img
            src={page.image_url}
            alt={page.filename}
            className="block w-full h-auto select-none rounded bg-white"
            draggable={false}
          />

          {showOverlay && (
            <svg
              viewBox="0 0 1 1"
              preserveAspectRatio="none"
              className="absolute inset-0 h-full w-full"
            >
              {page.tables.map((table, tIdx) =>
                table.cells.map((cell) => {
                  if (!cell.bbox) return null;
                  const isActive =
                    activeCell?.tableIdx === tIdx &&
                    activeCell.row === cell.row &&
                    activeCell.col === cell.col;

                  return (
                    <rect
                      key={`${tIdx}-${cell.row}-${cell.col}`}
                      ref={isActive ? activeRectRef : undefined}
                      x={cell.bbox.x}
                      y={cell.bbox.y}
                      width={cell.bbox.w}
                      height={cell.bbox.h}
                      onClick={() => onSelectCell(tIdx, cell)}
                      className="cursor-pointer transition-colors"
                      fill={
                        isActive
                          ? 'rgba(37, 99, 235, 0.24)'
                          : cell.is_header
                            ? 'rgba(16, 185, 129, 0.08)'
                            : 'rgba(59, 130, 246, 0.03)'
                      }
                      stroke={isActive ? '#2563eb' : 'rgba(14, 116, 144, 0.45)'}
                      strokeWidth={isActive ? 0.004 : 0.0014}
                    />
                  );
                })
              )}
            </svg>
          )}
        </div>
      </div>
    </div>
  );
};
