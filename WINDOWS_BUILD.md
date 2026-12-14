# Building & Running DocuGrid Studio Offline on Windows

**DocuGrid Studio** runs **100% offline on Windows 10 and Windows 11** using bundled ONNX OCR (`rapidocr-onnxruntime`), OpenCV 2D table reconstruction, `openpyxl`, `python-docx`, and a standalone native desktop window (`pywebview`).

No internet connection, API keys, or cloud services are required at runtime.

---

## Option 1: Build the Standalone `.exe` Directly on Windows

### Prerequisites on the Build PC
- **Windows 10 / 11 (64-bit)**
- **Python 3.10 – 3.13** (Python **3.12** recommended, with `pip` enabled)
- *(Optional)* **Node.js 18+** — only needed if you edit `frontend/src/*`. A pre-built `frontend/dist` bundle is already included!

### Build Steps
1. Copy or clone this entire project folder onto your Windows PC.
2. Double-click **`build_windows.bat`** (or run `build_windows.bat` in Command Prompt / PowerShell).
3. The script automatically:
   - Creates `backend\.venv-win` and installs `backend\requirements-windows.txt`
   - Bundles Python, RapidOCR ONNX models, OpenCV, Excel/Word writers, and `frontend\dist` via `windows\DocuGridStudio.spec`
   - Runs `dist\DocuGridStudio\DocuGridStudio.exe --self-test` to verify offline OCR + `.xlsx`/`.docx` export
   - Creates a portable zip at **`dist\DocuGridStudio-Windows-Offline.zip`**

### Distribute to Any Offline Windows PC
Copy either the entire **`dist\DocuGridStudio\`** folder or **`dist\DocuGridStudio-Windows-Offline.zip`** (unzip it on the target PC) and double-click **`DocuGridStudio.exe`**.

- Target Windows PCs do **not** need Python, Node.js, or internet access.
- If a very old Windows PC lacks Microsoft Edge WebView2, launch with:
  ```bat
  DocuGridStudio.exe --browser
  ```
  (The app also automatically falls back to browser mode if WebView2 cannot initialize.)

---

## Option 2: Run Directly from Source on Windows

Double-click **`run_windows.bat`** (or run `run_windows.bat --browser`). It sets up `backend\.venv-win` on first run and launches the offline desktop app immediately.

---

## Option 3: Automated Build via GitHub Actions

If you push this folder to GitHub, the included workflow [build-windows-exe.yml](.github/workflows/build-windows-exe.yml) builds and tests `DocuGridStudio-Windows-Offline.zip` automatically on `windows-latest`.
