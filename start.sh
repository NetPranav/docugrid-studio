#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ ! -x "$ROOT_DIR/backend/bin/vision_ocr" ]]; then
  echo "Compiling native Swift Vision OCR helper..."
  mkdir -p "$ROOT_DIR/backend/bin"
  swiftc -O "$ROOT_DIR/backend/swift/vision_ocr.swift" -o "$ROOT_DIR/backend/bin/vision_ocr"
fi

if [[ ! -d "$ROOT_DIR/frontend/dist" ]]; then
  echo "Building frontend production bundle..."
  (cd "$ROOT_DIR/frontend" && npm install && npm run build)
fi

echo "Starting DocuGrid Studio at http://127.0.0.1:8000 ..."
cd "$ROOT_DIR/backend"
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
