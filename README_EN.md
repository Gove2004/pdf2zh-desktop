# pdf2zh Web Edition

A local tool that translates PDF papers into Chinese (or other languages). A local HTTP server listens on `127.0.0.1:11224` only, and the UI opens in your default browser. The translation core is a locally patched snapshot of [PDFMathTranslate](https://github.com/Byaidu/PDFMathTranslate) in `vendor/pdf2zh`. The PyQt desktop UI, launchers and exe / dmg packaging have been removed.

Version: **3.0** (single source of truth: `ui/version.py`).

## Run

Requires **Python 3.10+** (3.12 recommended; on Windows use the python.org installer and tick "Add python.exe to PATH").

- Windows: double-click `start.bat` (or run `.\start.bat` in a terminal).
- macOS / Linux: run `./start.sh` in a terminal.

The scripts run in the foreground. On first launch they:

1. create a `.venv` virtual environment in the project directory;
2. install dependencies with `requirements.txt` (`requirements-macos.txt` on macOS) and write the `.venv/.deps-ok` marker;
3. run `scripts/sync_vendor.py` to copy `vendor/pdf2zh` into the venv's site-packages;
4. start `python -m ui.app`, which listens on `http://127.0.0.1:11224/` and opens the default browser.

Later launches only re-sync `vendor/pdf2zh` and start the server. Press `Ctrl+C` or click "退出" at the bottom of the left panel to stop the server.

If you would rather not set it up manually, you can ask an Agent to install Python 3.10+ and run `start.bat` / `start.sh` in the project directory.

To force a clean reinstall, delete `.venv` and run the start script again. Manual steps are in `INSTALL.md`.

## Interface and product scope

The UI has one page: parameter panel on the left (with a light / night theme toggle at its bottom), PDF preview on the right.

- Files: drop a **single PDF** onto the preview pane (no file/folder buttons, no batch). Dropping another PDF replaces the current one. You cannot replace the file while a translation is running; cancel or wait first.
- Services: only `Bing`, `Google` and `AI`. `AI` is an OpenAI-compatible endpoint: fill base URL, API key and model right below the selector (inline, no pop-ups, no presets); values save automatically. "Test" translates `hello` once.
- Languages and page range (all / first page / first 5 pages / custom). Output is translated-only (monolingual). When done, click "打开译文" to open it with the default system app, "输出文件夹" to reveal the output folder, or use the download URL exposed by the server.
- Advanced (collapsed by default): open when done, thread count (1–16), skip font subsetting, ignore cache, clear cache, chunked translation, scanned PDF mode, OCR, translate tables, translate figure captions, formula font regex, custom prompt, glossary. Prompt and glossary only apply to `AI`; glossary accepts `source=target`, TSV/CSV import (UTF-8) and export. "预览首页" translates only page 1 without overwriting the saved page-range setting.
- Preview: source PDF only (visible pages rendered on demand, byte-budget LRU cache about 160 MB), paging, zoom, fit width, thumbnails and full screen.
- No keyboard shortcuts, no AI Q&A / settings / history / manual pages, no Zotero integration.

## Output and local data

Only one monolingual output is produced: `name-mono.pdf`. Output directory (`PDF2ZH_OUTPUT_DIR` overrides):

- Windows / Linux: `pdf2zh_files/` in the project directory when writable, otherwise `%LOCALAPPDATA%\pdf2zh\pdf2zh_files\` (Linux: `~/.local/share/pdf2zh/pdf2zh_files/`).
- macOS: `~/Library/Application Support/pdf2zh/pdf2zh_files/`.

| Data | Location | Notes |
| --- | --- | --- |
| Uploaded temporary PDF | `uploads/` under the output directory | Only the current single file is kept; replacing deletes the old one |
| Translation cache | `~/.cache/pdf2zh/cache.v1.db` | `PDF2ZH_CACHE_DIR` overrides; "清空缓存" in Advanced deletes and recreates it; empty translations are not cached |
| babeldoc font/assets cache | `~/.cache/babeldoc/` | Maintained by babeldoc |
| OCR models | `~/.pdf2zh_ocr_models/` | Downloaded on first OCR use, matching the selected source language |
| Layout detection model | bundled `assets/doclayout_yolo.onnx` | Works offline |
| Runtime log | `logs/app.log` in the project directory (falls back to writable data dir `logs/`) | Rotates at 2 MB × 3 |
| pdf2zh library config | `~/.config/PDFMathTranslate/config.json` (`PDF2ZH_CONFIG_DIR` overrides) | Non-secret options only; `API_KEY`/`TOKEN`/`SECRET`/`PASSWORD` are stripped or never written |

## Services and configuration security

| Service | Key required | Notes |
| --- | --- | --- |
| Bing | No | Free web translation; long text split into 900-character chunks; sid cached per translator instance |
| Google | No | Free web translation, needs access to Google; long text split into 4500-character chunks |
| AI | Yes | OpenAI-compatible endpoint: Base URL + API key + model name |

User settings live in `%USERPROFILE%\pdf2zh_gui_config.json` (`~/pdf2zh_gui_config.json` on macOS/Linux, `PDF2ZH_CONFIG_FILE` overrides):

- Writes are atomic (temp file + `fsync` + `os.replace`) with a `.bak` copy of the previous valid file; corrupt JSON is renamed to `*.broken.json` and recovery from `.bak` is attempted.
- On Windows, sensitive fields are encrypted with the current user's DPAPI (`dpapi:` prefix via `ctypes`/crypt32, no extra dependency) and the file ACL is restricted to the current user via `icacls` when possible.
- macOS/Linux have no DPAPI; sensitive fields fall back to reversible `b64:` encoding (not encryption).

## Layout

```
pdf2zh-desktop/
├─ start.bat / start.sh                   foreground launchers (create .venv, install deps, sync vendor, start server)
├─ app_paths.py                           resource / writable / output / log / config path resolution
├─ requirements.in                        top-level dependencies (unpinned, no PyQt)
├─ requirements.txt / requirements-macos.txt  pinned dependency lists
├─ ui/
│  ├─ app.py                              entry: logging, single instance, browser open, foreground serve
│  ├─ server.py                           local HTTP server (127.0.0.1:11224) and API
│  ├─ web/                                browser UI (index.html / style.css / app.js / favicon.png)
│  ├─ config.py                           user config I/O (atomic, DPAPI, backups)
│  ├─ services.py                         service definitions, language/page maps, connection test
│  ├─ glossary.py                         glossary parsing and import normalization
│  ├─ translate_worker.py                 the one translation pipeline (translate_one / friendly_error)
│  └─ version.py                          version and title
├─ vendor/pdf2zh/                         locally patched pdf2zh source snapshot (baseline 1.9.9)
├─ scripts/sync_vendor.py                 copies vendor/pdf2zh into the current Python env and smoke-imports it
├─ tests/                                 unittest suite (offline, no real translation requests)
├─ assets/                                layout model, font
├─ LICENSE / THIRD_PARTY_NOTICES.md       license and third-party notices
├─ CHANGELOG.md / README_EN.md / INSTALL.md
└─ .venv/                                 virtual environment created by the start scripts (gitignored)
```

## Development and tests

```powershell
# Windows
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

```sh
# macOS / Linux
.venv/bin/python -m unittest discover -s tests -v
```

- Edit the patched library under `vendor/pdf2zh`, then run `scripts/sync_vendor.py` with the venv Python (the start scripts also sync on every launch). See `vendor/README.md` for the change list and upgrade notes.
- Dependencies: edit `requirements.in`, regenerate the pinned files, delete `.venv` and rerun the start script.
- Bump the version only in `ui/version.py`.
- Earlier releases shipped a PyQt desktop UI and exe / dmg packaging; those build scripts, `.github` workflows, launchers and PyQt dependencies were removed in the 3.0 web refactor.

## Privacy and license

- No telemetry. Translation sends text fragments extracted from the PDF to the selected service: Bing / Google web translation, or the OpenAI-compatible endpoint configured under `AI`. Check the service's terms and data policy yourself.
- Cache, outputs, logs and settings stay on the local machine (paths above). There is no uninstaller; remove the project directory, `.venv` and the user data directories listed above.
- Released under AGPL-3.0; see `LICENSE` and `THIRD_PARTY_NOTICES.md`. Fulfil source and modification-disclosure obligations for `pdf2zh`, `babeldoc` and PyMuPDF (AGPL-3.0).

## Troubleshooting

- **Port 11224 already in use**: if the existing listener is another pdf2zh instance, the new launch forwards the PDF to it and opens a browser tab; otherwise stop the process using that port first.
- **Python not found**: install Python 3.10+ (3.12 recommended) and make sure `python` / `python3` is on PATH.
- **Slow first launch / dependency install fails**: the first run downloads several hundred MB; check the network and delete `.venv`, then retry. Configure a pip mirror if needed.
- **Layout model failed to load**: on Windows install/repair Microsoft Visual C++ 2015-2022 (x64); make sure `assets/doclayout_yolo.onnx` exists; if it still fails, delete `.venv` and rerun the start script. See `logs/app.log`.
- **Interrupted translation / cache cleanup**: start again to reuse finished segments in `~/.cache/pdf2zh/`; use "清空缓存" under Advanced to reset.
- **OCR models**: downloaded to `~/.pdf2zh_ocr_models/` on first OCR use; image-only PDFs enable OCR automatically.