from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import uuid
from collections import Counter
from pathlib import Path
from typing import Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps

from .models import BBox, OCRLine, Point2D
from .paths import IS_MACOS, RUNTIME_IMAGES_DIR, VISION_BIN

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:
    pass

_RAPIDOCR_LOCK = threading.Lock()
_RAPIDOCR_INSTANCE = None


def compute_md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def get_active_ocr_engine() -> str:
    """Resolve which offline OCR engine will run ('vision' or 'rapidocr')."""
    pref = os.environ.get("DOCUGRID_OCR_ENGINE", "auto").strip().lower()
    if pref == "rapidocr":
        return "rapidocr"
    if pref == "vision":
        if not VISION_BIN.exists():
            raise FileNotFoundError(f"Vision OCR binary not found at {VISION_BIN}")
        return "vision"
    # Auto: prefer native Vision on macOS if compiled binary is present, otherwise RapidOCR
    if IS_MACOS and VISION_BIN.exists():
        return "vision"
    return "rapidocr"


def normalize_image_bytes(
    raw_bytes: bytes, original_filename: str, image_id: str | None = None
) -> Tuple[Path, int, int, str]:
    """Normalize EXIF orientation and save RGB JPEG to runtime image directory."""
    if image_id is None:
        image_id = uuid.uuid4().hex[:12]

    suffix = Path(original_filename).suffix.lower() or ".jpg"
    temp_in = RUNTIME_IMAGES_DIR / f"{image_id}_raw{suffix}"
    out_jpg = RUNTIME_IMAGES_DIR / f"{image_id}.jpg"
    temp_in.write_bytes(raw_bytes)

    try:
        try:
            with Image.open(temp_in) as img:
                transposed = ImageOps.exif_transpose(img)
                rgb = transposed.convert("RGB")
                rgb.save(out_jpg, format="JPEG", quality=95)
                w, h = rgb.size
        except Exception:
            # Fallback via macOS sips for exotic formats if running on macOS
            sips_path = Path("/usr/bin/sips")
            if not (IS_MACOS and sips_path.is_file()):
                raise
            temp_png = RUNTIME_IMAGES_DIR / f"{image_id}_sips.png"
            subprocess.run(
                [str(sips_path), "-s", "format", "png", str(temp_in), "--out", str(temp_png)],
                check=True,
                capture_output=True,
            )
            with Image.open(temp_png) as img:
                rgb = ImageOps.exif_transpose(img).convert("RGB")
                rgb.save(out_jpg, format="JPEG", quality=95)
                w, h = rgb.size
            temp_png.unlink(missing_ok=True)
    finally:
        temp_in.unlink(missing_ok=True)

    return out_jpg, w, h, image_id


def clean_ocr_text(text: str) -> str:
    """Fix common OCR quirks like ordinal superscripts, missing spaces, and I/l confusions."""
    s = re.sub(r"\s+", " ", text).strip()
    if not s:
        return ""

    # Ordinal superscripts before WEEK / DAY / PAGE / TERM / PHASE (with or without space)
    s = re.sub(r"\(\s*1\s*(?:st|[sS%\"'tT]{1,2})\s*(WEEK|DAY|PHASE|TERM|PART)\s*\)", r"(1st \1)", s, flags=re.IGNORECASE)
    s = re.sub(r"\(\s*2\s*(?:nd|[nNdD\"']{1,2})\s*(WEEK|DAY|PHASE|TERM|PART)\s*\)", r"(2nd \1)", s, flags=re.IGNORECASE)
    s = re.sub(r"\(\s*3\s*(?:rd|[rRdD\"']{1,2})\s*(WEEK|DAY|PHASE|TERM|PART)\s*\)", r"(3rd \1)", s, flags=re.IGNORECASE)
    s = re.sub(r"\(\s*([4-9]|\d{2})\s*(?:th|[tThH\"']{0,2})\s*(WEEK|DAY|PHASE|TERM|PART)\s*\)", r"(\1th \2)", s, flags=re.IGNORECASE)
    s = re.sub(r"\(\s*1\s*[S%]\s*WEEK\s*\)", "(1st WEEK)", s, flags=re.IGNORECASE)

    # Common spacing merges from PaddleOCR / RapidOCR
    s = re.sub(r"\bDay(\d+)\b", r"Day \1", s)
    s = re.sub(r"(\d{4}hr)\s*-\s*(\d{4}hr)", r"\1-\2", s)
    s = re.sub(r"\bOFDIV\b", "OF DIV", s)
    s = re.sub(r"\bTRGPGME\b", "TRG PGME", s)

    # Common sans-serif I/l confusions
    s = re.sub(r"\bSmi\b", "Sml", s)
    s = re.sub(r"\bAl\b(?=\s+(?:and|in|Application|Applications|for|Based|System|Systems)\b)", "AI", s)
    s = re.sub(r"\(\s*Al\b", "(AI", s)
    s = re.sub(r"\bAl\s+Application\b", "AI Application", s)
    return s


def _single_confusable_variant(a: str, b: str) -> bool:
    if a == b or len(a) != len(b) or len(a) < 3:
        return False
    confusable_sets = [{"l", "i", "I", "1"}, {"O", "0"}, {"m", "rn"}]
    diffs = [(ca, cb) for ca, cb in zip(a, b) if ca != cb]
    if len(diffs) != 1:
        return False
    ca, cb = diffs[0]
    return any(ca in s and cb in s for s in confusable_sets)


def apply_document_consistency(lines: list[OCRLine]) -> list[OCRLine]:
    """Intra-document bigram consistency pass to fix rare single-char I/l/1 OCR slips."""
    if not lines:
        return lines

    cleaned_texts = [clean_ocr_text(line.text) for line in lines]
    bigram_counts: Counter[tuple[str, str]] = Counter()
    for txt in cleaned_texts:
        tokens = txt.split()
        for i in range(len(tokens) - 1):
            bigram_counts[(tokens[i], tokens[i + 1])] += 1

    canonical_map: dict[tuple[str, str], str] = {}
    for (w1, w2), cnt in bigram_counts.items():
        if cnt <= 2:
            best_w1 = w1
            best_cnt = cnt
            for (cand1, cand2), cand_cnt in bigram_counts.items():
                if cand2 == w2 and cand_cnt >= 3 and cand_cnt > best_cnt and _single_confusable_variant(w1, cand1):
                    best_w1 = cand1
                    best_cnt = cand_cnt
            if best_w1 != w1:
                canonical_map[(w1, w2)] = best_w1

    updated: list[OCRLine] = []
    for line, txt in zip(lines, cleaned_texts):
        if canonical_map:
            tokens = txt.split()
            for i in range(len(tokens) - 1):
                rep = canonical_map.get((tokens[i], tokens[i + 1]))
                if rep:
                    tokens[i] = rep
            txt = " ".join(tokens)
        updated.append(line.model_copy(update={"text": txt}))

    return updated


def _get_rapidocr():
    global _RAPIDOCR_INSTANCE
    if _RAPIDOCR_INSTANCE is None:
        with _RAPIDOCR_LOCK:
            if _RAPIDOCR_INSTANCE is None:
                from rapidocr_onnxruntime import RapidOCR

                _RAPIDOCR_INSTANCE = RapidOCR(
                    max_side_len=4096,
                    det_limit_side_len=2048,
                    det_limit_type="max",
                    det_box_thresh=0.45,
                    det_unclip_ratio=1.5,
                )
    return _RAPIDOCR_INSTANCE


def run_rapidocr(image_path: Path) -> tuple[int, int, list[OCRLine]]:
    """Run offline cross-platform RapidOCR ONNX engine and return normalized OCR lines."""
    raw_bytes = image_path.read_bytes()
    img_bgr = cv2.imdecode(np.frombuffer(raw_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise ValueError(f"Could not decode image for OCR: {image_path}")

    orig_h, orig_w = img_bgr.shape[:2]
    if max(orig_w, orig_h) < 1800:
        proc_img = cv2.resize(img_bgr, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    else:
        proc_img = img_bgr
    proc_h, proc_w = proc_img.shape[:2]

    engine = _get_rapidocr()
    res, _ = engine(proc_img)

    raw_lines: list[OCRLine] = []
    for item in res or []:
        quad, text, score = item[0], str(item[1]), float(item[2])
        xs = [float(pt[0]) / float(proc_w) for pt in quad]
        ys = [float(pt[1]) / float(proc_h) for pt in quad]
        min_x = max(0.0, min(1.0, min(xs)))
        max_x = max(0.0, min(1.0, max(xs)))
        min_y = max(0.0, min(1.0, min(ys)))
        max_y = max(0.0, min(1.0, max(ys)))

        raw_lines.append(
            OCRLine(
                text=text,
                confidence=max(0.0, min(1.0, score)),
                bbox=BBox(
                    x=min_x,
                    y=min_y,
                    w=max(0.0, max_x - min_x),
                    h=max(0.0, max_y - min_y),
                ),
                topLeft=Point2D(x=xs[0], y=ys[0]),
                topRight=Point2D(x=xs[1], y=ys[1]),
                bottomRight=Point2D(x=xs[2], y=ys[2]),
                bottomLeft=Point2D(x=xs[3], y=ys[3]),
            )
        )

    return orig_w, orig_h, apply_document_consistency(raw_lines)


def run_vision_ocr(image_path: Path) -> tuple[int, int, list[OCRLine]]:
    """Run compiled Swift Vision OCR CLI and return (width, height, cleaned OCR lines)."""
    if not VISION_BIN.exists():
        raise FileNotFoundError(f"Vision OCR binary not found at {VISION_BIN}")

    proc = subprocess.run(
        [str(VISION_BIN), str(image_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    width = int(payload["width"])
    height = int(payload["height"])

    raw_lines: list[OCRLine] = []
    for item in payload.get("lines", []):
        bbox_d = item["bbox"]
        raw_lines.append(
            OCRLine(
                text=item["text"],
                confidence=float(item.get("confidence", 1.0)),
                bbox=BBox(**bbox_d),
                topLeft=Point2D(**item["topLeft"]) if item.get("topLeft") else None,
                topRight=Point2D(**item["topRight"]) if item.get("topRight") else None,
                bottomRight=Point2D(**item["bottomRight"]) if item.get("bottomRight") else None,
                bottomLeft=Point2D(**item["bottomLeft"]) if item.get("bottomLeft") else None,
            )
        )

    return width, height, apply_document_consistency(raw_lines)


def run_ocr(image_path: Path) -> tuple[int, int, list[OCRLine]]:
    """Run the selected offline OCR engine ('vision' on macOS or 'rapidocr' cross-platform)."""
    engine = get_active_ocr_engine()
    if engine == "vision":
        return run_vision_ocr(image_path)
    return run_rapidocr(image_path)
