from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .export_excel import generate_excel_bytes
from .export_word import generate_word_bytes
from .models import (
    ExportExcelRequest,
    ExportWordRequest,
    ExtractedPage,
    ExtractResponse,
    LoadSamplesRequest,
    SampleInfo,
    SamplesListResponse,
)
from .ocr_bridge import (
    compute_md5,
    get_active_ocr_engine,
    normalize_image_bytes,
    run_ocr,
)
from .paths import APP_HOME_DIR, FRONTEND_DIST, IS_FROZEN, RUNTIME_IMAGES_DIR
from .table_extractor import extract_page_from_image

WORKSPACE_ROOT = APP_HOME_DIR
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp", ".tiff"}

app = FastAPI(title="DocuGrid Studio API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory cache keyed by file MD5 hash
_PAGE_CACHE: dict[str, ExtractedPage] = {}


def _extract_from_bytes(raw_bytes: bytes, filename: str) -> ExtractedPage:
    file_hash = compute_md5(raw_bytes)
    cached = _PAGE_CACHE.get(file_hash)
    if cached is not None:
        return cached.model_copy(update={"filename": filename})

    page_id = file_hash[:12]
    jpg_path, _, _, page_id = normalize_image_bytes(raw_bytes, filename, image_id=page_id)
    _, _, ocr_lines = run_ocr(jpg_path)

    img_bgr = cv2.imdecode(np.frombuffer(jpg_path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise HTTPException(status_code=400, detail=f"Could not decode image: {filename}")

    page = extract_page_from_image(
        img_bgr=img_bgr,
        ocr_lines=ocr_lines,
        page_id=page_id,
        filename=filename,
        file_hash=file_hash,
        image_url=f"/api/images/{page_id}",
    )
    _PAGE_CACHE[file_hash] = page
    return page


def _smart_sort_pages(pages: list[ExtractedPage]) -> list[ExtractedPage]:
    if not pages:
        return pages
    if any(p.page_order_hint < 9999 for p in pages):
        return [
            p
            for _, p in sorted(
                enumerate(pages),
                key=lambda pair: (pair[1].page_order_hint, pair[0]),
            )
        ]
    return pages


def _sample_search_dir() -> Path:
    has_root_imgs = any(
        p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
        for p in APP_HOME_DIR.iterdir()
    )
    if has_root_imgs:
        return APP_HOME_DIR
    samples_sub = APP_HOME_DIR / "samples"
    if samples_sub.is_dir():
        return samples_sub
    return APP_HOME_DIR


def _scan_workspace_samples() -> list[SampleInfo]:
    seen_hashes: dict[str, str] = {}
    samples: list[SampleInfo] = []
    search_dir = _sample_search_dir()
    files = sorted(
        (p for p in search_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda p: p.name.lower(),
    )
    for fpath in files:
        try:
            raw = fpath.read_bytes()
        except OSError:
            continue
        h = compute_md5(raw)
        is_dup = h in seen_hashes
        dup_of = seen_hashes.get(h)
        if not is_dup:
            seen_hashes[h] = fpath.name
        samples.append(
            SampleInfo(
                filename=fpath.name,
                file_hash=h,
                size_bytes=len(raw),
                is_duplicate=is_dup,
                duplicate_of=dup_of,
            )
        )
    return samples


@app.get("/api/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "platform": sys.platform,
        "ocr_engine": get_active_ocr_engine(),
        "frozen": IS_FROZEN,
    }


@app.get("/api/samples", response_model=SamplesListResponse)
def list_samples() -> SamplesListResponse:
    samples = _scan_workspace_samples()
    unique_count = sum(1 for s in samples if not s.is_duplicate)
    return SamplesListResponse(
        samples=samples,
        unique_count=unique_count,
        total_count=len(samples),
    )


@app.post("/api/samples/load", response_model=ExtractResponse)
def load_samples(req: LoadSamplesRequest | None = None) -> ExtractResponse:
    req = req or LoadSamplesRequest()
    samples = _scan_workspace_samples()
    selected = (
        [s for s in samples if s.filename in set(req.filenames)]
        if req.filenames
        else samples
    )

    pages: list[ExtractedPage] = []
    seen_hashes: set[str] = set()
    skipped = 0

    for s in selected:
        if req.skip_duplicates and s.file_hash in seen_hashes:
            skipped += 1
            continue
        seen_hashes.add(s.file_hash)
        fpath = _sample_search_dir() / s.filename
        if fpath.is_file():
            pages.append(_extract_from_bytes(fpath.read_bytes(), s.filename))

    return ExtractResponse(pages=_smart_sort_pages(pages), skipped_duplicates=skipped)


@app.post("/api/extract", response_model=ExtractResponse)
async def extract_uploads(
    files: list[UploadFile] = File(...),
    skip_duplicates: bool = Query(default=True),
) -> ExtractResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No image files uploaded.")

    pages: list[ExtractedPage] = []
    seen_hashes: set[str] = set()
    skipped = 0

    for up in files:
        raw = await up.read()
        if not raw:
            continue
        h = compute_md5(raw)
        if skip_duplicates and h in seen_hashes:
            skipped += 1
            continue
        seen_hashes.add(h)
        pages.append(_extract_from_bytes(raw, up.filename or "upload.jpg"))

    return ExtractResponse(pages=_smart_sort_pages(pages), skipped_duplicates=skipped)


@app.get("/api/images/{image_id}")
def get_image(image_id: str) -> FileResponse:
    if not image_id.isalnum():
        raise HTTPException(status_code=400, detail="Invalid image ID")
    img_path = RUNTIME_IMAGES_DIR / f"{image_id}.jpg"
    if not img_path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(img_path, media_type="image/jpeg")


@app.post("/api/export/xlsx")
def export_xlsx(req: ExportExcelRequest) -> Response:
    data = generate_excel_bytes(req.pages, sheet_mode=req.sheet_mode)
    safe_name = (req.filename or "converted_tables.xlsx").replace('"', "")
    if not safe_name.lower().endswith(".xlsx"):
        safe_name += ".xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/export/docx")
def export_docx(req: ExportWordRequest) -> Response:
    data = generate_word_bytes(req.pages)
    safe_name = (req.filename or "converted_document.docx").replace('"', "")
    if not safe_name.lower().endswith(".docx"):
        safe_name += ".docx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.post("/api/convert/xlsx")
async def convert_direct_xlsx(
    files: list[UploadFile] = File(...),
    sheet_mode: str = Query(default="separate"),
    skip_duplicates: bool = Query(default=True),
) -> Response:
    res = await extract_uploads(files=files, skip_duplicates=skip_duplicates)
    mode = sheet_mode if sheet_mode in ("separate", "combined", "both") else "separate"
    data = generate_excel_bytes(res.pages, sheet_mode=mode)  # type: ignore[arg-type]
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="converted_tables.xlsx"'},
    )


@app.post("/api/convert/docx")
async def convert_direct_docx(
    files: list[UploadFile] = File(...),
    skip_duplicates: bool = Query(default=True),
) -> Response:
    res = await extract_uploads(files=files, skip_duplicates=skip_duplicates)
    data = generate_word_bytes(res.pages)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="converted_document.docx"'},
    )


if FRONTEND_DIST.is_dir():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
