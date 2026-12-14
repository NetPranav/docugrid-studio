import type {
  ExtractedPage,
  ExtractResponse,
  SamplesListResponse,
  SheetMode,
} from './types';

async function handleJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed with ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function fetchSamples(): Promise<SamplesListResponse> {
  const res = await fetch('/api/samples');
  return handleJson<SamplesListResponse>(res);
}

export async function loadFolderSamples(skipDuplicates = true): Promise<ExtractResponse> {
  const res = await fetch('/api/samples/load', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ skip_duplicates: skipDuplicates }),
  });
  return handleJson<ExtractResponse>(res);
}

export async function extractUploadedFiles(
  files: File[],
  skipDuplicates = true
): Promise<ExtractResponse> {
  const form = new FormData();
  for (const f of files) {
    form.append('files', f, f.name);
  }
  const res = await fetch(`/api/extract?skip_duplicates=${skipDuplicates}`, {
    method: 'POST',
    body: form,
  });
  return handleJson<ExtractResponse>(res);
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const dataUrl = String(reader.result || '');
      const comma = dataUrl.indexOf(',');
      resolve(comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl);
    };
    reader.onerror = () => reject(reader.error || new Error('Failed to read export blob'));
    reader.readAsDataURL(blob);
  });
}

export async function saveBlobCrossPlatform(
  blob: Blob,
  filename: string
): Promise<string | null> {
  const saveApi = window.pywebview?.api?.save_file_base64;
  if (typeof saveApi === 'function') {
    const b64 = await blobToBase64(blob);
    return saveApi(filename, b64);
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return null;
}

export async function downloadExcel(
  pages: ExtractedPage[],
  sheetMode: SheetMode,
  filename = 'converted_tables.xlsx'
): Promise<string | null> {
  const res = await fetch('/api/export/xlsx', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pages, sheet_mode: sheetMode, filename }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  return saveBlobCrossPlatform(blob, filename);
}

export async function downloadWord(
  pages: ExtractedPage[],
  filename = 'converted_document.docx'
): Promise<string | null> {
  const res = await fetch('/api/export/docx', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pages, filename }),
  });
  if (!res.ok) {
    throw new Error(await res.text());
  }
  const blob = await res.blob();
  return saveBlobCrossPlatform(blob, filename);
}
