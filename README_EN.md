# pdf2zh Desktop (Windows / macOS)

A desktop tool that translates PDF papers into Chinese (or other languages). It bundles the [PDFMathTranslate](https://github.com/Byaidu/PDFMathTranslate) library in a locally patched form (snapshot in `vendor/pdf2zh`) behind a PyQt5 interface.

Version: **3.0** (single source of truth: `ui/version.py`).

## Interface and product scope

![Interface](assets/icon.png)

The window has a single **Translate** page: parameter panel on the left (with a light / night theme toggle at its bottom), PDF preview on the right.

- Files: drop a single PDF onto the preview pane (no file/folder buttons, no batch). Dropping another PDF during a translation cancels the running job first and then switches to the new file.
- Services: only `Bing`, `Google` and `AI`. `AI` is an OpenAI-compatible endpoint: enter base URL, API key and model right below the selector (inline, no pop-ups, no presets). The "Test" button translates `hello` once and does not reset a running translation job.
- Languages and page range (all / first page / first 5 pages / custom); output is translated-only (monolingual).
- Advanced (collapsed by default): open when done, thread count, skip font subsetting, ignore cache, clear cache, chunked translation, scanned PDF mode, OCR, translate tables, translate figure captions, formula font regex, custom prompt, glossary. Prompt and glossary only apply to `AI`; glossary accepts `source=target`, TSV/CSV import (max 1 MB, UTF-8 only, symlinks rejected) and export (asks before overwriting).
- Preview: background render thread, only visible pages are rendered, byte-budget LRU cache (about 180 MB by default, override with `PDF2ZH_PREVIEW_CACHE_MB`), paging, zoom, fit width, background thumbnails and full screen. After a translation finishes the preview loads the generated translated PDF.
- No keyboard shortcuts, no AI Q&A / settings / history / manual pages, no Zotero integration.

## Output and local data

Only one monolingual output is produced:

- `name-mono.pdf` – translated text only

Writable locations are resolved per platform (all can be overridden by environment variables):

- Windows: `pdf2zh_files/` next to the app when that directory is writable; if installed under `Program Files` or another read-only location it falls back to `%LOCALAPPDATA%\pdf2zh\pdf2zh_files\` (`PDF2ZH_OUTPUT_DIR` overrides).
- macOS: `~/Library/Application Support/pdf2zh/pdf2zh_files/`; the app never writes into the signed `.app` bundle or relies on the current working directory.

| Data | Location | Notes |
| --- | --- | --- |
| Translation cache | `~/.cache/pdf2zh/cache.v1.db` | `PDF2ZH_CACHE_DIR` overrides; "Clear cache" in Advanced deletes and recreates it; empty translations are not cached |
| babeldoc font/assets cache | `~/.cache/babeldoc/` | Maintained by babeldoc |
| OCR models | `~/.pdf2zh_ocr_models/` | Downloaded on first OCR use, matching the selected source language |
| Layout detection model | bundled `assets/doclayout_yolo.onnx` | Works offline |
| Startup / runtime logs | `logs/` next to the app (falls back to writable data dir `logs/`) | Keeps the latest 10 `startup_*.log`; `app.log` rotates at 2 MB × 3 and records translation sessions |
| pdf2zh library config | `~/.config/PDFMathTranslate/config.json` (`PDF2ZH_CONFIG_DIR` overrides) | Non-secret options only; `API_KEY`/`TOKEN`/`SECRET`/`PASSWORD` are stripped or never written |

## Services and configuration security

| Service | Key required | Notes |
| --- | --- | --- |
| Bing | No | Free web translation; long text split into 900-character chunks; sid cached per translator instance |
| Google | No | Free web translation, needs access to Google; long text split into 4500-character chunks |
| AI | Yes | OpenAI-compatible endpoint: Base URL + API key + model name |

User settings live in `%USERPROFILE%\pdf2zh_gui_config.json` (`~/pdf2zh_gui_config.json` on macOS, `PDF2ZH_CONFIG_FILE` overrides):

- Writes are atomic (temp file + `fsync` + `os.replace`) with a `.bak` copy of the previous valid file; corrupt JSON is renamed to `*.broken.json` and recovery from `.bak` is attempted.
- On Windows, sensitive fields are encrypted with the current user's DPAPI (`dpapi:` prefix via `ctypes`/crypt32, no extra dependency) and the file ACL is restricted to the current user via `icacls` when possible.
- macOS/Linux have no DPAPI; sensitive fields fall back to reversible `b64:` encoding (not encryption). A keychain backend is not implemented.

## Layout

```
pdf2zh-desktop/
├─ pdf2zh.exe                             lightweight launcher exe (runs _launcher.py via core\runtime\pythonw.exe)
├─ pdf2zh.vbs / pdf2zh.bat                launchers (no console window)
├─ _launcher.py                           DLL/Qt plugin paths, rotating logs, imports ui.app
├─ app_paths.py                           resource / writable / output / log / config path resolution
├─ ui/                                    UI and pipeline
│  ├─ app.py                              QApplication, per-user single instance, exception hooks
│  ├─ main_window.py                      main window: parameter panel + PDF preview
│  ├─ theme.py                            light / night palettes + QSS
│  ├─ config.py                           user config I/O (atomic, DPAPI, backups)
│  ├─ services.py                         service definitions, language/page maps, connection test worker
│  ├─ glossary.py                         glossary parsing and import normalization
│  ├─ translate_worker.py                 the one translation pipeline
│  └─ pages/                              preview / translate_page / service_panel
├─ vendor/pdf2zh/                         locally patched pdf2zh source snapshot (baseline 1.9.9)
├─ tests/                                 unittest suite (offscreen Qt, no extra dependencies)
├─ assets/                                icons (including AppIcon.icns), layout model, font
├─ config/app.json                        generated from ui/version.py
├─ scripts/                               build_env.ps1, build_launcher_exe.ps1, gen_app_json.py,
│                                         build_macos.sh, diag_summary.py, verify_release.py, ...
├─ pdf2zh.spec                            PyInstaller spec for macOS
├─ LICENSE / THIRD_PARTY_NOTICES.md       license and third-party notices
├─ CHANGELOG.md                           changelog
├─ diagnostic.bat                         system diagnostics (version, sanitized config, sizes, recent log)
├─ install.bat / uninstall.bat            install (elevation + VC++ + shortcuts + manifest) / uninstall (backup then clean)
└─ core/runtime/、core/site-packages/    built runtime and dependencies (gitignored)
```

## Building from source

- Runtime: `core/runtime/python.exe` (embedded 3.12, no pip). Its `python312._pth` only lists runtime and `../site-packages`; `_launcher.py` inserts the app directory into `sys.path`.
- Bump version: edit `ui/version.py` only, then run `core\runtime\python.exe scripts\gen_app_json.py` to regenerate `config/app.json`.
- Run tests (offline, no new packages needed):

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
core\runtime\python.exe -m unittest discover -s tests -v
core\runtime\python.exe scripts\verify_release.py
```

- `vendor/pdf2zh` is the source of truth for the locally patched library: `scripts\build_env.ps1` and `scripts\build_macos.sh` copy `vendor/pdf2zh/*.py` into site-packages after installing dependencies and run an import smoke test. Edit `vendor/pdf2zh` (or sync immediately), not only the gitignored `core/`. See `vendor/README.md` for the change list and upgrade notes.
- Rebuild dependencies (Windows): adjust `requirements.in`, refresh `requirements.txt`, then run with a host 64-bit Python 3.12 that has pip:

```powershell
pwsh -File scripts\build_env.ps1 -PythonExe "C:\Python312\python.exe"
```

The script installs pinned requirements into `core\site-packages`, syncs `vendor/pdf2zh`, and regenerates `config/app.json`; pass `-RuntimeZip <python-3.12.x-embed-amd64.zip>` if `core\runtime` is missing. Shared pins in `requirements.txt` and `requirements-macos.txt` are checked by `scripts/verify_release.py` (`opencv-python-headless` and Windows-only `PyQt5-Qt5` are allowed platform differences). Wheel hashes are not yet attached because this offline environment cannot generate or verify them.

- Rebuild `pdf2zh.exe` (needs a Python 3.11+ with PyInstaller): `pwsh -File scripts\build_launcher_exe.ps1 -PythonExe <python.exe>`.
- macOS installer (must be built on macOS): `bash scripts/build_macos.sh` creates a venv, installs dependencies, syncs `vendor/pdf2zh`, regenerates `app.json`, runs tests, packages `pdf2zh.app` via `pdf2zh.spec`, and produces `dist/pdf2zh-desktop-<version>-macos-<arch>.dmg` plus a `.sha256`. Set `MACOS_SIGN_IDENTITY` (Developer ID Application) and optionally `NOTARY_PROFILE` (notarytool keychain profile) for signing/notarization; otherwise it falls back to ad-hoc signing.
- GitHub Actions:
  - `.github/workflows/build-macos.yml`: builds arm64 and x86_64 DMGs, runs tests and `verify_release.py`, uploads `.dmg` + `.sha256`, and attaches both to a GitHub Release on `v*` tags.
  - `.github/workflows/ci.yml`: Windows / macOS unit tests (offscreen Qt), `verify_release.py`, and Windows launcher build.
  - Local commits do not trigger any workflow. Actions are still referenced by major version tags because commit SHAs cannot be verified offline.

## Privacy and license

- No telemetry. Translation sends text fragments extracted from the PDF to the selected service: Bing / Google web translation, or the OpenAI-compatible endpoint you configure under `AI`. Check the service's terms and data policy yourself.
- Cache, outputs, logs and settings stay on the local machine (paths above). The uninstaller backs up settings and outputs first, then removes the cache/log/model directories created by this app.
- Released under AGPL-3.0; see `LICENSE` and `THIRD_PARTY_NOTICES.md`. If you distribute binaries, fulfill source and modification-disclosure obligations for `pdf2zh`, `babeldoc`, PyMuPDF (AGPL-3.0) and PyQt5 (GPL-3.0).

## Troubleshooting

- Nothing happens on launch / crash: read the newest `logs/startup_*.log` and `logs/app.log`, or run `diagnostic.bat` (version, sanitized config, directory sizes, recent log).
- Layout model failed to load: install `VC_redist.x64.exe` (or run `install.bat`), restart, and make sure `assets/doclayout_yolo.onnx` exists.
- Interrupted translation / cache cleanup: start again to reuse finished segments from `~/.cache/pdf2zh/`; use "Clear cache" under Advanced to reset.
- OCR models: downloaded to `~/.pdf2zh_ocr_models/` on first OCR use; image-only PDFs enable OCR automatically.