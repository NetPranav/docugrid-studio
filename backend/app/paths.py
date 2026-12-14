from __future__ import annotations

import os
import sys
from pathlib import Path

IS_FROZEN = getattr(sys, "frozen", False)
IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

# Directory containing bundled resources (_MEIPASS when frozen, repo root in dev)
if IS_FROZEN and hasattr(sys, "_MEIPASS"):
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS")).resolve()
else:
    BUNDLE_DIR = Path(__file__).resolve().parent.parent.parent

# Directory where the executable or repo root lives (for sample scanning)
if IS_FROZEN:
    APP_HOME_DIR = Path(sys.executable).resolve().parent
else:
    APP_HOME_DIR = BUNDLE_DIR

BACKEND_DIR = Path(__file__).resolve().parent.parent
VISION_BIN = (
    BUNDLE_DIR / "bin" / "vision_ocr"
    if IS_FROZEN and (BUNDLE_DIR / "bin" / "vision_ocr").exists()
    else BACKEND_DIR / "bin" / "vision_ocr"
)


def _resolve_frontend_dist() -> Path:
    candidates = [
        BUNDLE_DIR / "frontend_dist",
        APP_HOME_DIR / "frontend" / "dist",
        BUNDLE_DIR / "frontend" / "dist",
    ]
    for cand in candidates:
        if cand.is_dir() and (cand / "index.html").is_file():
            return cand
    return candidates[0]


FRONTEND_DIST = _resolve_frontend_dist()


def _resolve_runtime_dir() -> Path:
    if IS_FROZEN:
        if IS_WINDOWS:
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
            return base / "DocuGridStudio" / "runtime"
        return Path.home() / ".cache" / "DocuGridStudio" / "runtime"
    return BACKEND_DIR / ".runtime"


RUNTIME_DIR = _resolve_runtime_dir()
RUNTIME_IMAGES_DIR = RUNTIME_DIR / "images"
RUNTIME_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
