import React, { useRef, useState } from 'react';
import { FolderOpen, ImagePlus, Sparkles, UploadCloud } from 'lucide-react';

interface UploadDropzoneProps {
  onFilesSelected: (files: File[]) => void;
  onLoadSamples: () => void;
  sampleUniqueCount: number;
  sampleTotalCount: number;
  isLoading: boolean;
}

export const UploadDropzone: React.FC<UploadDropzoneProps> = ({
  onFilesSelected,
  onLoadSamples,
  sampleUniqueCount,
  sampleTotalCount,
  isLoading,
}) => {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files).filter((f) =>
      f.type.startsWith('image/') || /\.(jpe?g|png|webp|heic|heif|bmp|tiff?)$/i.test(f.name)
    );
    if (files.length > 0) onFilesSelected(files);
  };

  return (
    <div className="flex flex-1 items-center justify-center p-6">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        className={`w-full max-w-2xl rounded-2xl border-2 border-dashed p-10 text-center transition-all ${
          dragging
            ? 'border-blue-500 bg-blue-50/70 shadow-lg'
            : 'border-slate-300 bg-white shadow-sm hover:border-slate-400'
        }`}
      >
        <div className="mx-auto mb-5 flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-emerald-500/15 to-blue-500/15 text-blue-600">
          <UploadCloud className="h-8 w-8" />
        </div>

        <h2 className="text-2xl font-bold tracking-tight text-slate-900">
          Upload Table or Document Photos
        </h2>
        <p className="mx-auto mt-2 max-w-lg text-sm leading-relaxed text-slate-600">
          Drop printed schedules, attendance sheets, timetables, or invoices here (JPG, PNG, WEBP, HEIC).
          DocuGrid reconstructs merged rows, headers, and columns for instant{' '}
          <span className="font-semibold text-emerald-700">Excel (.xlsx)</span> &amp;{' '}
          <span className="font-semibold text-blue-700">Word (.docx)</span> export.
        </p>

        <input
          ref={inputRef}
          type="file"
          multiple
          accept="image/*,.heic,.heif"
          className="hidden"
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            if (files.length > 0) onFilesSelected(files);
            e.target.value = '';
          }}
        />

        <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
          <button
            type="button"
            disabled={isLoading}
            onClick={() => inputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-50"
          >
            <ImagePlus className="h-4 w-4" />
            Choose Photos
          </button>

          {sampleTotalCount > 0 && (
            <button
              type="button"
              disabled={isLoading}
              onClick={onLoadSamples}
              className="inline-flex items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-5 py-3 text-sm font-semibold text-blue-700 transition hover:bg-blue-100 disabled:opacity-50"
            >
              <FolderOpen className="h-4 w-4" />
              Load Folder Images ({sampleUniqueCount} Unique
              {sampleTotalCount > sampleUniqueCount ? ` / ${sampleTotalCount} Total` : ''})
            </button>
          )}
        </div>

        <div className="mt-6 flex items-center justify-center gap-6 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-amber-500" />
            Auto-skips exact duplicates
          </span>
          <span>•</span>
          <span>Supports Cmd+V clipboard paste</span>
          <span>•</span>
          <span>Live inline editing before export</span>
        </div>
      </div>
    </div>
  );
};
