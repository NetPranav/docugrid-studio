from __future__ import annotations

import base64
import io
import multiprocessing
import os
import socket
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

# Ensure `backend/` is on sys.path both in source and frozen builds
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.paths import IS_FROZEN, RUNTIME_DIR


def _setup_frozen_stdio() -> None:
    """Prevent uvicorn/stdlib crash when frozen with console=False (stdout/stderr are None)."""
    log_path = RUNTIME_DIR / "docugrid.log"
    if sys.stdout is None or sys.stderr is None:
        log_file = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


_setup_frozen_stdio()

from PIL import Image, ImageDraw
import uvicorn

from app.export_excel import generate_excel_bytes
from app.export_word import generate_word_bytes
from app.main import _extract_from_bytes, app
from app.ocr_bridge import get_active_ocr_engine


def _find_free_port(preferred: int = 8000) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_server(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


class _ServerController:
    def __init__(self, port: int) -> None:
        self.port = port
        self.config = uvicorn.Config(
            app=app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            log_config=None,
        )
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> None:
        self.thread.start()
        if not _wait_for_server(self.port):
            raise RuntimeError(f"DocuGrid Studio server failed to start on port {self.port}")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=3.0)


class DesktopBridge:
    """Exposed to frontend JS as window.pywebview.api for native Save As dialogs."""

    def __init__(self) -> None:
        self._window = None

    def attach_window(self, window) -> None:
        self._window = window

    def save_file_base64(self, filename: str, b64_data: str) -> str | None:
        if self._window is None:
            return None
        import webview

        ext = Path(filename).suffix.lower()
        if ext == ".xlsx":
            file_types = ("Excel Workbook (*.xlsx)",)
        elif ext == ".docx":
            file_types = ("Word Document (*.docx)",)
        elif ext == ".csv":
            file_types = ("CSV File (*.csv)",)
        else:
            file_types = ("All files (*.*)",)

        result = self._window.create_file_dialog(
            webview.SAVE_DIALOG,
            save_filename=filename,
            file_types=file_types,
        )
        if not result:
            return None
        target = result[0] if isinstance(result, (list, tuple)) else str(result)
        raw = base64.b64decode(b64_data)
        Path(target).write_bytes(raw)
        return str(target)


def _run_self_test(port: int) -> int:
    """Verify embedded FastAPI, RapidOCR, table extraction, and Excel/Word export offline."""
    # Force RapidOCR during self-test unless caller explicitly overrode it
    if "DOCUGRID_OCR_ENGINE" not in os.environ:
        os.environ["DOCUGRID_OCR_ENGINE"] = "rapidocr"

    # Build synthetic bordered 3x3 table image
    img = Image.new("RGB", (680, 260), "white")
    draw = ImageDraw.Draw(img)
    xs = [30, 170, 390, 640]
    ys = [40, 100, 160, 220]
    for x in xs:
        draw.line([(x, ys[0]), (x, ys[-1])], fill="black", width=3)
    for y in ys:
        draw.line([(xs[0], y), (xs[-1], y)], fill="black", width=3)

    rows_txt = [
        ["Day", "Time", "Subject"],
        ["Day 1", "0900hr-1100hr", "Drones Intro"],
        ["Day 2", "1100hr-1230hr", "Simulator Prac"],
    ]
    for r_idx, row in enumerate(rows_txt):
        for c_idx, txt in enumerate(row):
            draw.text((xs[c_idx] + 18, ys[r_idx] + 22), txt, fill="black")

    buf = io.BytesIO()
    img.save(buf, format="PNG")

    page = _extract_from_bytes(buf.getvalue(), "selftest.png")
    assert len(page.tables) == 1, f"Self-test expected 1 table, got {len(page.tables)}"
    tbl = page.tables[0]
    assert tbl.num_rows == 3 and tbl.num_cols == 3, f"Self-test unexpected grid: {tbl.num_rows}x{tbl.num_cols}"

    xlsx = generate_excel_bytes([page], sheet_mode="separate")
    docx = generate_word_bytes([page])
    assert xlsx[:2] == b"PK" and len(xlsx) > 3000, "Self-test Excel invalid"
    assert docx[:2] == b"PK" and len(docx) > 5000, "Self-test Word invalid"

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5.0) as resp:
        html = resp.read().decode("utf-8", errors="ignore")
        assert resp.status == 200 and "DocuGrid Studio" in html, "Self-test frontend HTML missing"

    print(f"SELF-TEST PASSED (engine={get_active_ocr_engine()}, frozen={IS_FROZEN}, port={port})")
    return 0


def _launch_browser_controller(url: str, server_ctrl: _ServerController) -> None:
    """Open system browser and show a small tkinter status window to keep server alive."""
    webbrowser.open(url)
    try:
        import tkinter as tk

        root = tk.Tk()
        root.title("DocuGrid Studio")
        root.geometry("400x165")
        root.resizable(False, False)

        lbl = tk.Label(
            root,
            text=f"DocuGrid Studio is running offline at:\n{url}",
            font=("Segoe UI", 10),
            pady=18,
        )
        lbl.pack()

        btn_frame = tk.Frame(root)
        btn_frame.pack(pady=6)

        tk.Button(
            btn_frame,
            text="Open in Browser",
            width=16,
            command=lambda: webbrowser.open(url),
        ).pack(side=tk.LEFT, padx=8)

        def on_quit() -> None:
            server_ctrl.stop()
            root.destroy()

        tk.Button(btn_frame, text="Quit", width=12, command=on_quit).pack(side=tk.LEFT, padx=8)
        root.protocol("WM_DELETE_WINDOW", on_quit)
        root.mainloop()
    except Exception:
        try:
            while server_ctrl.thread.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            server_ctrl.stop()


def main() -> int:
    multiprocessing.freeze_support()
    _setup_frozen_stdio()

    args = set(sys.argv[1:])
    port = _find_free_port(8000)
    server_ctrl = _ServerController(port)
    server_ctrl.start()
    url = f"http://127.0.0.1:{port}"

    if "--self-test" in args:
        try:
            return _run_self_test(port)
        finally:
            server_ctrl.stop()

    if "--browser" in args:
        _launch_browser_controller(url, server_ctrl)
        return 0

    try:
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True
        bridge = DesktopBridge()
        win = webview.create_window(
            title="DocuGrid Studio — Photo to Excel & Word",
            url=url,
            js_api=bridge,
            width=1380,
            height=880,
            min_size=(960, 640),
        )
        bridge.attach_window(win)
        webview.start()
        server_ctrl.stop()
        return 0
    except Exception as exc:
        print(f"pywebview unavailable ({exc}); falling back to browser mode.", file=sys.stderr)
        _launch_browser_controller(url, server_ctrl)
        return 0


if __name__ == "__main__":
    try:
        code = main()
        if sys.stdout:
            sys.stdout.flush()
        if sys.stderr:
            sys.stderr.flush()
        raise SystemExit(code)
    except SystemExit:
        raise
    except Exception:
        log_path = RUNTIME_DIR / "docugrid.log"
        err_txt = traceback.format_exc()
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(err_txt + "\n")
        except Exception:
            pass
        print(err_txt, file=sys.stderr, flush=True)
        raise SystemExit(1)
