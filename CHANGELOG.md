# Changelog

All notable changes to this project are documented in this file. The format follows [Keep a Changelog](https://keepachangelog.com/) and this project adheres to Semantic Versioning where practical.

## [Unreleased]

## [0.1.8] - 2026-12-27

### Added
- Multi-file upload queue (1 to 50 files with `+ Add files`, drag-and-drop append, up/down reordering, and per-file removal) across both **Translator** and **Converter** in the Web UI, processing files separately by default and exposing an optional one-click **Merge files into one document** / **Merge files into one PDF** switch when 2 or more files are queued.
- Custom **Output Name** field with live extension preview in the Web UI, `--name` / `-n` option on `loctran translate` and `loctran convert`, automatic shared-series base detection (`invoice_01.pdf` + `invoice_02.pdf` -> `invoice`), `saved_as` job result metadata, and sequential `_2`, `_3` non-overwriting path increments across single files, folders, and batch `.zip` archives (`exact_zip_stem` support in `batch_compress_files`).
- Merged multi-file extraction (`loctran.extraction.process_files_merged`) and separate batch translation index generation (`loctran.translate.write_batch_index_html`), alongside `loctran.server.compress.merge_and_compress_files` (importing vector PDF pages via `pypdfium2.PdfDocument.import_pages`) and `batch_compress_files` (`<base>_converted_batch.zip` plus unpacked files on disk).
- FastAPI `POST /process/batch` and `POST /convert/batch` endpoints validating `$LOCTRAN_HOME/uploads` confinement across every queued item, enforcing a 50-file batch cap, rejecting `.txt` inputs on Converter jobs, and supporting cooperative mid-batch cancellation.
- CLI multi-file `INPUT_PATH...` and `--merge` support on `loctran translate`, plus a new `loctran convert INPUT_PATHS... [--size 1MB] [--format pdf|jpg|png] [--merge] [--name NAME] [--output DIR]` subcommand with lazy imports.
- Added `THIRD_PARTY_NOTICES.md` (bundled via `MANIFEST.in`) inventorying all 11 runtime Python dependencies, optional `docs`/`test`/`dev` packages, external runtimes (`Tesseract OCR` and `Ollama`), first-party static Web UI assets, and upstream model terms, alongside expanded TLS verification, air-gapped CSP, and synthetic-fixture compliance policies in `SECURITY.md`, `CONTRIBUTING.md`, and `docs/security.md`.
- Always-accessible toolbar **Setup** button (`#toolbar-setup-btn`) with missing-dependency indicator dot, inline Translator **Install Tesseract** and **Install Language Packs** (`tesseract-langs` via `brew`, `apt`, `dnf`, and `pacman`) repair banners, Windows `winget` / `choco` Ollama runtime installation with copyable manual fallback commands, and post-install binary path discovery across standard macOS (`/opt/homebrew/bin`, `/usr/local/bin`, `/Applications/Ollama.app/Contents/Resources/ollama`) and Windows (`C:\Program Files\Tesseract-OCR`, `%LOCALAPPDATA%\Programs\Tesseract-OCR`, `%LOCALAPPDATA%\Programs\Ollama`) locations.
- In-UI **Get Models** on-demand downloader (`#model-manager-panel` backed by `GET /api/model-catalog`, `POST /api/pull-model`, and `GET /api/pull-status/{model_name}`) offering one-click downloads for RAM-aware curated presets (`translategemma:4b`, `translategemma:12b` on 16 GB+ hosts, and `glm-ocr:latest`), custom Ollama model tags, automatic selector refresh, and live streaming `MB / GB` and percentage progress across both Translator model pulls and Setup Wizard pulls (`GET /api/setup/progress`).

### Changed
- Upgraded Converter to treat `target_size` as a strict upper ceiling (`<= target_size`) while maximizing visual fidelity in `< 100 MB` `O(1)`-page-RAM streaming (`16 MP` standard PDF page cap, `20 MP` standard single-image cap, `26 MP` high-ceiling cap at `>= 8 MB`, strip-streamed Flate compression, disk-backed candidate assembly, deterministic handle closure): tries lossless passthrough/repack first, wraps within-budget upright JPEGs via zero-reencode `/DCTDecode` and PNGs via lossless `/DeviceRGB` or `/Indexed /FlateDecode`, preserves vector pages dynamically (`<= 85%` per-page / `<= 75%` cumulative budget) with greedy lossless page promotion, runs 6-probe on-disk binary search with skipped-DPI recovery across `540..72` DPI (`300..72` base tiers escalating to `420`/`540` DPI and per-page or scaled lossless `/FlateDecode` when `300 DPI, Q=100` leaves `> 10%` headroom) over a continuous two-band JPEG ladder (**Band 1**: `4:4:4` `subsampling=0` across `Q=68..100`, **Band 2**: `4:2:0` `subsampling=2` across `Q=25..86` / `28..86`), and runs 24-bit true-color Lanczos scale search (`0.72x..0.98x`) before 8-bit palette quantization on high-color PNGs.
- Bounded Extractor memory and temporary disk footprint via one-page-at-a-time PDF rasterization (`16 MP` per-page pixel ceiling, `quality=92` slide JPEGs, EXIF upright normalization on rotated photos), sequential `_2`, `_3` folder collision numbering, and incremental per-file move-and-cleanup inside `process_files_merged`.

### Fixed
- Image-to-PDF conversions in `_convert_image_to_pdf`, `merge_and_compress_files`, and `compress_file` now normalize EXIF camera orientation (`ImageOps.exif_transpose`), composite alpha channels onto white RGB, wrap within-budget upright JPEGs directly in zero-reencode `/DCTDecode` PDF XObjects and `.png` inputs in lossless `/Indexed` or `/DeviceRGB /FlateDecode` PDF XObjects before falling back to single-pass two-band PDF JPEG encoding (`4:4:4` `Q=68..100` then `4:2:0` `Q=28..86`, with `0.75x..0.98x` scaled lossless `/FlateDecode` escalation when `Q=100` saturates below `90%` of ceiling), and suppress negative or zero size-reduction badges when output bytes equal or exceed source bytes.
- Startup AI readiness check in `check_ai_engine()` now passes both the RAM-selected `translation_model` and `SETTINGS.ocr_model` explicitly to `ensure_startup_model()`, preventing unrelated locally installed Ollama models from masking missing `translategemma:4b` or `glm-ocr` defaults.
- Sphinx documentation headings no longer contain a literal pilcrow (`U+00B6`): `docs/conf.py` sets `html_permalinks_icon = ""`, `docs/_static/custom.css` hides page-title anchors and draws section permalinks as a CSS `::after` `#` marker, and an `html-page-context` hook adds escaped `description`, OpenGraph (`og:title`, `og:description`, `og:url`, `og:image` at `_static/logo.png`), and Twitter Card meta tags so Read the Docs link previews show the plain `Loctran` title without a trailing pilcrow.

## [0.1.7] - 2026-12-18

### Added
- Deterministic vector brand generator (`scripts/generate_logo.py` and `make logo`) producing adaptive light/dark `loctran/server/static/logo.svg`, `loctran/server/static/logo-mark.svg`, and high-resolution transparent `loctran/server/static/logo.png`.
- Muted macOS Human Interface Guidelines (HIG) Web UI redesign featuring lavender-stone light (`#F5F3F7`) and plum-obsidian dark (`#121016` / `#18151E`) palettes with unified muted-purple accents (`#6B5A8E` / `#9E8EC2`), a 3-way `Light | Dark | System` appearance segmented control with live OS color-scheme sync, `0.5px` Retina hairlines, and a 4-stage pipeline telemetry strip.
- CLI directory batch input for `loctran translate`, `--source-lang` ISO/Tesseract language selection, `--ocr-model` vision OCR model flag, and `LOCTRAN_HOME` runtime state directory configuration.
- Cooperative mid-pipeline cancellation (`cancel_check`) across `process_file`, `translate_segments`, `process_folder`, and the FastAPI `/cancel/{job_id}` endpoint.
- Sphinx documentation suite (`docs/` using Furo, MyST-Parser, and `sphinx-copybutton`), `docs` optional dependency group in `pyproject.toml`, `make docs` strict build target, and Read the Docs v2 configuration (`.readthedocs.yaml`).

### Changed
- Web UI JavaScript now loads exclusively from `loctran/server/static/app.js` with zero inline scripts, zero inline DOM event attributes, zero emoji glyphs (pure vector SVG icons via `createElementNS`), and zero `innerHTML` sinks.
- FastAPI security hardening: enforced `$LOCTRAN_HOME/uploads` directory confinement on `/process`, `/convert`, and temporary upload deletion, isolated `/view/` routes to completed translation directories, added same-origin Cross-Site Request Forgery (CSRF) validation (`Origin` and `Sec-Fetch-Site`), applied strict `script-src 'self'` Content Security Policy (CSP) headers on UI routes, and removed import-time directory creation side effects.
- Hermetic pytest fixture isolation redirecting `HOME` and `LOCTRAN_HOME` into temporary directories so running `pytest` leaves zero artifacts in `~/.loctran`.
- Removed 5 heavy runtime dependencies (`opencv-python-headless`, `pdfplumber`, `psutil`, `rich`, `tqdm`, reducing installed wheel footprint by ~192 MB) and pruned `docs/screenshots` from PyPI source distributions: digital PDF character extraction now runs through `pypdfium2` (`get_textpage()`), OCR image preprocessing uses pure-Pillow Gaussian adaptive thresholding, system RAM estimation uses Python `os.sysconf` and `ctypes`, and CLI diagnostics use Click ANSI output with lazy top-level imports.
- Accelerated extraction, compression, translation, and overlay rendering via single-pass Tesseract hOCR word and line-height parsing, adaptive PDF rasterization (`144 DPI` on digital pages, `288 DPI` on OCR pages), `ThreadPoolExecutor` page parallelism, scale-hoisted PDF compression (at most 3 PDFium renders across 9 quality candidates), single-decode Pillow background sampling in `get_overlay_html()`, cached `ollama.Client` instances, and bounded concurrent TranslateGemma workers (`LOCTRAN_TRANSLATE_WORKERS`, default `2`).
- Replaced hardcoded `tesseract-ocr-all` and editable install in `Dockerfile` with a configurable `TESSERACT_LANGS` build argument (9 core language packs by default, saving ~350 MB) and non-editable `pip install --no-cache-dir .`.

### Fixed
- Multi-page PDF-to-image conversions in `loctran/server/compress.py` and `loctran/server/server.py` now return the generated `<stem>_compressed_pages.zip` archive path, resolving HTTP 404 download errors on multi-page PDF exports.
- TranslateGemma (`translategemma:*`) translation calls now use a direct single-turn passage prompt instead of multi-item JSON arrays, eliminating JSON parse retries on 4B and 12B checkpoints.
- Multi-segment paragraph redistribution now slices scripts without word spaces (Chinese, Japanese, Korean, Thai, Lao, Khmer, and Myanmar) proportionally by character count and suppresses empty trailing boxes instead of rendering false untranslated placeholders.
- Full-page Vision OCR segments (`AI OCR (Page)`) now initialize overlay font sizing at `2.0cqw` before `fitBox` runs instead of scaling to full-page height.
- Startup Ollama daemon check now probes `is_ollama_reachable()` before spawning `ollama serve`, preventing duplicate daemon launches and protecting pre-existing user Ollama instances on shutdown.
- Web UI error handling now places `#error-panel` outside `#upload-section`, maps `#source-lang-select` options to canonical ISO codes, and validates installed vision models before starting Vision OCR jobs.
- Overlay report rendering now wraps box text inside `.translated-span` (`margin: auto 0`) with `ResizeObserver` and font-load refitting, vertical ink-row clearance over detached diacritics, border-safe horizontal heading expansion with East-Asian (`W`/`F`) width estimation, Right-to-Left (RTL) right alignment and leftward expansion, dark-surface-safe hover outlines, and native-typography preservation on target-language segments.
- Digital PDF extraction now rejects corrupted `/ToUnicode` and visual-order Indic CMap layers (falling back to 288 DPI OCR), supplements clean digital text with OCR when pages contain uncovered embedded raster images (`FPDF_PAGEOBJ_IMAGE`), blocks cross-script paragraph merging, normalizes dark-background scans before OSD and `langdetect`, supports `+`-combined `--source-lang` multi-pack codes (`hi+ta`, `hin+tam`), and formats `translategemma` requests with Google's official `{SOURCE_LANG} ({SOURCE_CODE}) to {TARGET_LANG} ({TARGET_CODE})` prompt template.

## [0.1.6] - 2026-07-24

### Fixed
- **Overlay font sizes match source geometry**: Per-segment font sizes (`font_px`) survive paragraph merging, multi-line paragraph boxes are no longer collapsed to 1.5 line heights, and client-side font fitting measures real DOM layout (`scrollWidth` and `scrollHeight`) instead of a canvas approximation while refitting on window resize.
- **OCR quality**: Tesseract reads the raw rasterized image first because adaptive-threshold preprocessing degraded clean high-DPI pages and is now reserved as a fallback for low-contrast scans.
- **Paragraph layout**: Tightened the merge threshold to 0.9x line height so separate paragraphs stay apart, and switched translation block grouping to line height instead of bounding-box height so each translated paragraph remains in its own box.
- Replaced deprecated Pillow `getdata` calls.
- Validated LLM translations, repaired dropped batch items individually, removed positional index shifting, and passed decoration-only segments through untouched.
- Fixed word fragmentation from `extra_attrs` that displaced overlay boxes by reading character font sizes directly from `page.chars`.

### Added
- Added Python 3.13 support to packaging metadata and CI matrix.
- Shipped `loctran/py.typed` PEP 561 marker.
- Added repository hygiene and security policy files (`SECURITY.md`, `THIRD_PARTY_LICENSES.md`, `CLA.md`).
- Added a live Tesseract OCR integration job in GitHub Actions CI.
- Raised the automated test coverage gate.
- Single-sourced package version lookup through `importlib.metadata`.

### Infrastructure
- Pinned `ruff` version and explicit lint rule selection in CI so upstream linter upgrades do not break builds unexpectedly, and resolved `mypy` diagnostics under newer Pillow type stubs.
- Repaired `scripts/bump_version.py` for single-sourced versions and added preflight guard rails (version ordering, changelog section check, tag collision check, behind-origin check, and `--release-current`).

## [0.1.3] - 2026-07-21

### Fixed
- **AI OCR full-page bounding box**: Full-page Vision OCR fallback previously emitted `bbox: None` segments that crashed the translation pipeline and overlay renderer, and now assigns a full-page bounding box.
- **OCR confidence filter**: Enforced the `min_conf` threshold so low-confidence inverted-pass words no longer overwrite higher-confidence normal-pass words.
- **Ollama SDK compatibility**: Updated `translate.py` and `diagnostics.py` to support both dictionary responses and Pydantic model objects returned by newer `ollama` Python SDK releases.
- **`--debug` flag initialization**: Added `reconfigure_logging()` so setting `LOCTRAN_DEBUG=1` from the CLI updates server logger levels after module import.
- **Managed Ollama subprocess tracking**: Stored the `Popen` handle created by `setup_deps.py` in `_ollama_proc` for clean exit termination.
- **Conversion job persistence**: Persisted `run_conversion` progress updates through `upsert_job()` in SQLite so job state survives server restarts.
- **Windows Tesseract user path**: Replaced hardcoded `C:\Users\AppData\...` lookup with `Path.home() / "AppData" / ...`.
- **Empty-translation fallback loop**: Fixed `translate.py` to iterate the unfiltered `segments` list when no translatable segments are present.
- **Null bounding-box handling**: Updated `render.py` and `_group_segments_into_paragraphs` to handle segments without bounding boxes from plain-text inputs.
- **Exact model tag matching**: Replaced prefix `startswith` matching in `diagnostics.py` with normalized tag comparisons.
- **Upload path warning**: Logged a warning on `/process` and `/convert` when `saved_path` fell outside `UPLOAD_DIR`.

### Changed
- **CI**: Removed duplicate `typecheck` job and upgraded GitHub Actions to v5 for Node.js 20+ runners.
- **Tests**: Expanded test suite to 415 tests at 89% overall coverage (`extract.py` 96%, `translate.py` 92%, `server.py` 82%).
- **Test determinism**: Eliminated threading races in model-pull and setup-install unit tests and made path assertions OS-independent for Windows CI.
- **Release script**: Added dirty-tree and branch preflight checks, targeted version regexes in documentation updates, tag-after-push ordering, and PEP 440 pre-release version matching.

### Earlier Audit Fixes (F1.1 to F7.9)
- **Extraction and OCR (F1.x)**: Added page-range clamping, DPI cap, empty-text guard, request timeouts, OCR retry logic, and ISO-to-Tesseract language mapping.
- **Overlay rendering (F2.x)**: Added extended Latin/CJK/Indic/Arabic font fallback stack, bounding-box clamping, and PNG alpha-channel conversion.
- **Translation layer (F3.x)**: Added streaming chunk assembly, source-language pass-through, and LLM timeout propagation.
- **Server and lifecycle (F4.x)**: Added WAL-mode SQLite persistence with thread locking, stale-upload cleanup, 2-job concurrency semaphore, `/cancel` endpoint, AppleScript string escaping, filename sanitization, and 30-second shutdown grace period.
- **Frontend UX (F5.x)**: Replaced `alert()` dialogs with an inline error panel, enforced monotonic 0% to 100% progress updates, added role-filtered model selectors, source-language dropdown, cancel button, and 50 MB client-side file size check.
- **Compression (F6.x)**: Fixed image-to-PDF output format, preserved real PNG encoding on `.png` targets, packaged multi-page PDF-to-image conversions as `.zip`, returned original files when every compression attempt increased byte size, and routed diagnostics through `logging`.
- **Packaging and model policy (F7.x)**: Removed unused dependencies (`fpdf`, `markdown`, `websockets`, `requests`) and obsolete extras, added `opencv-python-headless` to core dependencies, added `.dockerignore`, documented `OLLAMA_HOST` in `Dockerfile`, added `normalize_model_tag`, and switched large-model RAM warnings to `size_b * 0.7 GiB`.
- **Dual-model migration (2026-05-14)**: Switched defaults to `glm-ocr` for OCR and `translategemma:4b` for translation (with `translategemma:12b` documented for 16 GB+ hosts), added `scripts/capture_screenshots.py` and `make screenshots`, moved README screenshots into `docs/screenshots/`, and added `python -m build` plus `twine check` validation in CI.

## [0.1.1b1] - 2026-05-13

### Added
- Renamed package from `deepseek_translator` to `loctran`.
- Added `loctran-doctor` console script rendering dependency health tables with `rich` and a plain-text fallback.
- Added `--batch-size` CLI flag to control LLM translation chunk size.
- Added SQLite job persistence (`~/.loctran/jobs.db`) via `loctran/server/store.py` (`init_db`, `upsert_job`, `get_job`, `list_active_jobs`, `cleanup_old_jobs`).
- Added `CONTRIBUTING.md`, GitHub issue and pull request templates, and `Dockerfile`.

### Changed
- Reduced default translation model footprint so standard 8 GB and 16 GB laptops run out of the box.
- Updated `_start_ollama_if_needed()` and `_stop_ollama()` in `server.py` to track `_ollama_proc` PID handles rather than calling `pkill -f ollama`.
- Added `batch_size` parameter to `translate_segments` and `process_folder`.
