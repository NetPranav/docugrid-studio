export interface BBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface TableCell {
  row: number;
  col: number;
  rowspan: number;
  colspan: number;
  text: string;
  is_header: boolean;
  bbox?: BBox | null;
}

export interface TableData {
  num_rows: number;
  num_cols: number;
  has_header: boolean;
  col_widths_ratio: number[];
  cells: TableCell[];
}

export interface ExtractedPage {
  id: string;
  filename: string;
  file_hash: string;
  image_url: string;
  width: number;
  height: number;
  page_order_hint: number;
  sheet_title: string;
  headers: string[];
  tables: TableData[];
  footers: string[];
  confidence: number;
  extraction_mode: string;
}

export interface ExtractResponse {
  pages: ExtractedPage[];
  skipped_duplicates: number;
}

export interface SampleInfo {
  filename: string;
  file_hash: string;
  size_bytes: number;
  is_duplicate: boolean;
  duplicate_of?: string | null;
}

export interface SamplesListResponse {
  samples: SampleInfo[];
  unique_count: number;
  total_count: number;
}

export type SheetMode = 'separate' | 'combined' | 'both';
export type ViewMode = 'split' | 'table' | 'photo';

declare global {
  interface Window {
    pywebview?: {
      api?: {
        save_file_base64?: (filename: string, b64Data: string) => Promise<string | null>;
      };
    };
  }
}
