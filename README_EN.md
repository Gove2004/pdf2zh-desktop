# pdf2zh Desktop (Windows)

A portable local app that translates PDF papers into Chinese (or other languages). It bundles an embedded Python 3.12 runtime with a locally modified copy of the [PDFMathTranslate](https://github.com/Byaidu/PDFMathTranslate) library (`core/site-packages/pdf2zh`); the UI is a local HTTP server plus a browser page (Python stdlib `http.server`, no PyQt or other GUI framework).

Version: **2.3.45** (single source of truth: `ui/version.py`).

## Interface

Launching opens a local page in the default browser (bound to `127.0.0.1` only, port starting at 8765). There is a single **Translate** page: parameter panel on the left (light / night toggle and Exit at the bottom), PDF preview on the right.

- Files: pick files / pick a folder / clear, or drop PDFs onto the page; files are uploaded to `pdf2zh_files/uploads/` and removed by Clear.
- Services: only `Bing`, `Google` and `AI`. `AI` is an OpenAI-compatible endpoint: enter API base URL, key and model right below the selector (no pop-up dialogs, no presets) and they are saved automatically.
- Languages, page range (all / first page / first 5 pages / custom), output format (translated only / alternating bilingual / side-by-side / all).
- Advanced (collapsed by default): open when done, thread count, skip font subsetting, ignore cache, chunked translation, scanned PDF mode, OCR, translate tables, translate figure captions, formula font regex, custom prompt, glossary (editable inline, import/export).
- Preview: pages rendered on the server with PyMuPDF and lazy-loaded in the browser; paging, zoom, fit width, thumbnails and full screen.

No keyboard shortcuts, no AI Q&A page and no settings page.

## Output

Written to `pdf2zh_files/` next to the executable:

- `name-mono.pdf` – translated only
- `name-dual.pdf` – alternating bilingual
- `name-side_by_side.pdf` – side by side

Translation cache lives in `cache/`, so an interrupted job resumes without paying for the same pages twice.

## Translation services

| Service | Key required | Notes |
| --- | --- | --- |
| Bing | No | Free web translation, reachable from mainland China |
| Google | No | Free web translation, needs network access to Google |
| AI | Yes | OpenAI-compatible endpoint: Base URL + API key + model name |

User settings live in `%USERPROFILE%\pdf2zh_gui_config.json` (API keys are stored base64-encoded, which avoids plain text on screen but is not encryption).

## Layout

```
pdf2zh-desktop/
├─ pdf2zh.vbs / pdf2zh.bat                Windows launch scripts (no console window; run _launcher.py via core\runtime\pythonw.exe)
├─ pdf2zh.command                         macOS launch script (first run creates ~/.pdf2zh-desktop-venv and installs deps)
├─ _launcher.py                           sets DLL search paths, imports ui.app
├─ ui/
│  ├─ app.py                              entry: start local server, open browser, single-instance forward
│  ├─ server.py                           HTTP server + API (config, upload, rendering, jobs, download/open)
│  ├─ web/                                index.html + style.css + app.js (light / night theme)
│  ├─ config.py                           user config I/O
│  ├─ version.py                          version single source
│  └─ translate_worker.py                 the one translation pipeline
├─ core/runtime/                          embedded Python 3.12 (x64)
├─ core/site-packages/                    pinned dependencies + locally modified pdf2zh
├─ assets/                                icons, layout model doclayout_yolo.onnx, font
├─ config/app.json                        generated at build time
├─ scripts/                               build_env.ps1, gen_app_json.py
├─ requirements.in / requirements.txt     top-level deps / pinned lock (macOS uses requirements-macos.txt)
├─ diagnostic.bat                         generates a system diagnostic report
├─ install.bat / uninstall.bat            install (VC++ runtime + shortcut) / uninstall
└─ pdf2zh_files/ logs/ cache/             created at runtime: output & uploaded files, startup logs, translation cache
```

## Building from source

- Runtime: `core/runtime/python.exe` (embedded 3.12, no pip). Its `python312._pth` only lists the runtime and `../site-packages`; `_launcher.py` inserts the app directory into `sys.path` so `import ui` works.
- Bump version: edit `ui/version.py` only, then run `core\runtime\python.exe scripts\gen_app_json.py` to regenerate `config/app.json`.
- Rebuild dependencies (Windows): adjust `requirements.in`, refresh `requirements.txt`, then run with a host 64-bit Python 3.12 that has pip:

```powershell
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
```

It installs the pinned requirements into `core\site-packages` and regenerates `config/app.json`. Pass `-RuntimeZip <python-3.12.x-embed-amd64.zip>` if `core\runtime` is missing.
- Launch (no exe / dmg installers; everything starts from scripts):
  - Windows: double-click `pdf2zh.vbs` (no console window) or `pdf2zh.bat`, which run `_launcher.py` via `core\runtime\pythonw.exe`.
  - macOS: copy the project folder to the Mac and double-click `pdf2zh.command`. On first run (needs Python 3.10+ and network) it creates `~/.pdf2zh-desktop-venv` and runs `pip install -r requirements-macos.txt`; later runs start immediately and open the browser on port 8765+.
- Size note: the UI itself is under 1 MB (`ui/`). The bulk is translation-engine dependencies (~450 MB: `cv2` 108 MB, `pymupdf` 47 MB, `onnxruntime` 34 MB, `numpy` 38 MB, layout model `doclayout_yolo.onnx` 72 MB, CJK font 13 MB, ...). The former ~300 MB macOS DMG was PyInstaller bundling those dependencies; script launch installs them into a venv on first run instead of distributing a large archive.

## Troubleshooting

- Nothing happens on launch / crash: read the newest `logs/startup_*.log`, or run `diagnostic.bat`.
- Browser did not open: visit `http://127.0.0.1:8765/` manually (the port increments up to 8794 if busy; see the startup log).
- macOS `pdf2zh.command` does nothing: run `chmod +x pdf2zh.command` in Terminal and retry; install Python 3 if missing.
- Quit the app: click Exit at the bottom of the left panel; closing the browser tab leaves the local server running.
- Layout model failed to load: install `VC_redist.x64.exe` (or run `install.bat`), restart, and make sure `assets/doclayout_yolo.onnx` exists.
- Interrupted translation: just start it again; finished pages come from `cache/`.