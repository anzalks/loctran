<p align="center">
  <img src="https://raw.githubusercontent.com/anzalks/loctran/main/loctran/server/static/logo.svg" alt="Loctran" width="420">
</p>

# Loctran: Local Document Translator and Converter

[![CI](https://github.com/anzalks/loctran/actions/workflows/release.yml/badge.svg)](https://github.com/anzalks/loctran/actions/workflows/release.yml)
[![Documentation](https://readthedocs.org/projects/loctran/badge/?version=latest)](https://loctran.readthedocs.io/en/latest/)
[![codecov](https://codecov.io/gh/anzalks/loctran/branch/main/graph/badge.svg)](https://codecov.io/gh/anzalks/loctran)
[![PyPI](https://img.shields.io/pypi/v/loctran)](https://pypi.org/project/loctran/)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)
[![Python](https://img.shields.io/pypi/pyversions/loctran)](https://pypi.org/project/loctran/)

Loctran translates and converts PDFs, scanned images, and text documents on local hardware using pypdfium2, Tesseract Optical Character Recognition (OCR), and Ollama Large Language Models (LLMs). Files stay on your machine and talk only to your local Ollama server (`127.0.0.1:11434` by default) with zero cloud uploads, telemetry, or external API keys.

Full documentation, configuration tables, security architecture, and Python API reference are hosted on Read the Docs at [loctran.readthedocs.io/en/latest/](https://loctran.readthedocs.io/en/latest/).

<p align="center">
  <img src="https://raw.githubusercontent.com/anzalks/loctran/main/demo/loctran_demo.gif" alt="Loctran demo: upload, translate, view" width="720">
</p>

## Capabilities

| Capability | Technical Mechanism |
| --- | --- |
| Unified PDF rasterization and digital extraction | Renders pages via pypdfium2 at adaptive resolution (`scale=2` / 144 DPI on pure digital pages, `scale=4` / 288 DPI on OCR, broken-`ToUnicode`, and mixed digital-plus-image pages) and reads digital character coordinates directly through PDFium without Poppler, Ghostscript, or pdfplumber |
| Single-pass hOCR and dark/bilingual OCR handling | Extracts words and line heights in one Tesseract hOCR pass with dark-background normalization, bilingual `<script>+eng` OSD pairing, `+`-combined multi-pack support (`--source-lang hi+ta`), and optional Ollama Vision OCR (`glm-ocr`) for curved seals, calligraphy, or handwriting |
| Model-aware local translation via Ollama | Routes `translategemma` tags through single-turn passage prompts and general chat models through repaired JSON batches |
| Layout-preserving HTML overlay output | Positions translated boxes over source page images with perimeter background color sampling, proportional CJK character distribution, and DOM font fitting |
| Local Web UI & Converter Engine | Supports 1 to 50 queued files (separate batching or one-click merge), custom/shared-series output naming with `_2`/`_3` non-overwriting increments, hard-ceiling quality maximization (`540..72 DPI`, continuous two-band `4:4:4 Q=68..100` / `4:2:0 Q=25..86` ladder, zero-reencode `/DCTDecode` & lossless `/FlateDecode` escalation, greedy lossless page promotion), and `< 100 MB` `O(1)`-page-RAM streaming (`16 MP` / `20 MP` / `26 MP` high-ceiling page caps) |
| Strict local security boundary | Enforces `$LOCTRAN_HOME/uploads` path confinement, same-origin Cross-Site Request Forgery (CSRF) checks, and a `script-src 'self'` Content Security Policy (CSP) |

---

## Screenshots

| 1. Home | 1.1 PDF Upload |
| --- | --- |
| ![1. Home](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/app_home.png) | ![1.1 PDF Upload](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/pdf_uploaded.png) |

| 2. Translation Configured | 2.1 Translation In Progress |
| --- | --- |
| ![2. Translation Configured](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/translation_configured.png) | ![2.1 Translation In Progress](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/translation_in_progress.png) |

| 3. Translation Complete | 3.1 Side-by-Side Result |
| --- | --- |
| ![3. Translation Complete](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/translation_complete.png) | ![3.1 Side-by-Side Result](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/result.png) |

| 4. System Setup & Dependency Installer | 4.1 Streaming Model Downloader |
| --- | --- |
| ![4. System Setup & Dependency Installer](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/setup_wizard.png) | ![4.1 Streaming Model Downloader](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/model_downloader.png) |

| 5. Multi-File Translation Merge | 5.1 Multi-File Converter PDF Merge |
| --- | --- |
| ![5. Multi-File Translation Merge](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/multifile_merge.png) | ![5.1 Multi-File Converter PDF Merge](https://raw.githubusercontent.com/anzalks/loctran/main/docs/screenshots/converter_merge.png) |

---

## Quick Install

`pip install loctran` installs 10 runtime dependencies on Python 3.11+ (11 on Python 3.10 with `tomli`) bundling the CLI, FastAPI Web UI, pypdfium2 rasterizer and digital text extractor, Pillow adaptive preprocessing, pytesseract, and Ollama client without OpenCV, NumPy, or pdfplumber.

```bash
pip install loctran
ollama pull glm-ocr
ollama pull translategemma:4b
loctran
# Opens Web UI at http://127.0.0.1:8000
```

You can also launch `loctran` right after `pip install loctran` and use the Web UI toolbar **Setup** button or **Get Models** panel to install missing dependencies and download curated (`translategemma:4b`, `translategemma:12b`, `glm-ocr:latest`) or custom Ollama models with live `MB / GB` and percentage progress.

Translate or convert single files, multi-file batches, or merged documents from the terminal:

```bash
loctran translate document.pdf --lang French --source-lang en
loctran translate cover.png report.pdf --lang English --merge --name full_report
loctran convert scan_01.jpg scan_02.jpg --merge --size 1.5MB --name scans_packet
```

---

## Processing Pipeline

```text
PDF / Image / TXT
 └─► rasterize pages at 144 or 288 DPI and read digital chars (pypdfium2)
      └─► single-pass Tesseract hOCR (with Pillow adaptive threshold) or Ollama Vision OCR (glm-ocr)
           └─► deduplicate bounding boxes & merge lines into paragraphs
                └─► translate segments locally via Ollama (translategemma:4b / 12b)
                     └─► write self-contained HTML overlay report
```

Each page renders as an image overlaid with positioned translation boxes sized to the source bounding coordinates. When a PDF carries an embedded digital text layer, pypdfium2 extracts character positions and font sizes directly via `get_textpage()` and rasterizes the background at 144 DPI (`scale=2`) without invoking OCR unless `--force-ocr` or Vision OCR is selected.

---

## System Requirements

- **Operating system**: macOS, Linux, or Windows
- **Python**: 3.10, 3.11, 3.12, or 3.13
- **Ollama**: Local daemon listening on `127.0.0.1:11434` ([ollama.com/download](https://ollama.com/download), `brew install --cask ollama` on macOS, or `winget install -e --id Ollama.Ollama` on Windows)
- **Tesseract OCR**:
  - macOS: `brew install tesseract tesseract-lang`
  - Debian / Ubuntu: `sudo apt-get install -y tesseract-ocr tesseract-ocr-all`
  - Windows: [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki) or `choco install tesseract`

On startup, Loctran checks whether an Ollama daemon is already reachable, starts a managed `ollama serve` child process only when none is running, and verifies both the configured translation model and vision OCR model individually when network access is available.

Verify all dependencies with `loctran doctor` (or `loctran-doctor`):

```text
loctran-doctor v0.1.8
─────────────────────────────────────
✓  Python            3.12.4
✓  Tesseract         5.3.4  (langs: eng fra deu jpn +47)
✓  Ollama            0.3.1  (running)
✓  glm-ocr           pulled (2.2 GB)
✓  translategemma:4b pulled (3.3 GB)
─────────────────────────────────────
All required dependencies satisfied.
```

---

## Web UI

Launch the local browser workspace:

```bash
loctran serve
# -> http://127.0.0.1:8000
```

- **Appearance & System Setup**: Switch between `Light`, `Dark`, and `System` in the top toolbar (persisted in `localStorage`, defaulting to `System` with live OS color-scheme tracking), or click **Setup** at any time to inspect and install Tesseract OCR, extra Tesseract language packs, the Ollama runtime, and required models.
- **Translator & In-UI Model Downloader**: Queue 1 to 50 `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` files (up to 50 MB each) with drag-and-drop append and up/down reordering, customize the **Output Name** (with automatic shared-series detection such as `invoice_01.pdf` + `invoice_02.pdf` -> `invoice` and non-overwriting `_2`/`_3` increments), translate files separately by default into a navigable batch `index.html` report or enable **Merge files into one document** for one continuous report, open **Get Models** (`GET /api/model-catalog` and `POST /api/pull-model`) for one-click downloads of RAM-aware presets (`translategemma:4b`, `translategemma:12b` for 16 GB+ hosts, `glm-ocr:latest`) or custom Ollama tags with live streaming `MB / GB` and percentage progress, toggle **Use Vision Model for OCR** (`glm-ocr`), and cancel running jobs cooperatively at any stage.
- **Converter**: Queue 1 to 50 `.pdf`, `.jpg`, `.jpeg`, or `.png` files, treat your byte size (`KB` or `MB`) as an upper ceiling (`<= target_size`) while maximizing visual fidelity via lossless passthrough, zero-reencode `/DCTDecode` JPEG-to-PDF and lossless `/FlateDecode` RGB/Indexed PNG-to-PDF, dynamic vector preservation with greedy lossless page promotion, 6-probe on-disk binary search across `540..72` DPI (`4:4:4` `Q=68..100` then `4:2:0` `Q=25..86`, with skipped-DPI verification and high-DPI/Flate escalation), and true-color 24-bit PNG scale search before 8-bit palettes in `< 100 MB` `O(1)` page RAM (`16 MP` PDF / `20 MP` image / `26 MP` high-ceiling caps), exporting separate batches (`<base>_converted_batch.zip`) or one-click merged PDFs.

---

## CLI & Environment Reference

```text
Usage: loctran [--version] [--debug] COMMAND [ARGS]...

Commands:
  serve      Run the local web UI server.
  translate  Translate one or more files or folders using local OCR + Ollama.
  convert    Compress or convert PDFs and images locally.
  doctor     Run environment diagnostics for dependencies and models.
```

### `loctran serve` Options

- `--host TEXT`: Interface to bind (default `127.0.0.1`).
- `--port INTEGER`: TCP port (default `8000` from `~/.loctran/config.toml`).
- `--desktop / --no-desktop`: Auto-shutdown 30 seconds after the last browser tab disconnects (default `--desktop`).
- `--no-browser`: Start the server without opening a browser window.

### `loctran translate INPUT_PATH...` Options

- `INPUT_PATH...`: One or more files or folders containing `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` files.
- `--lang TEXT`: Target translation language (default `English` from `config.toml`).
- `--source-lang TEXT`: Source language ISO code, name, or `+`-joined multi-pack code for OCR (default `auto`, e.g. `fr`, `zh-cn`, `hi+ta`).
- `--model TEXT`: Ollama translation model tag (default `translategemma:4b`).
- `--ocr-model TEXT`: Ollama vision OCR model tag used with `--use-ai-ocr` (default `glm-ocr`).
- `--output PATH`: Output directory for generated `<stem>/` folders (default `outputs/` next to the first input file, or inside the input directory).
- `--name TEXT`, `-n TEXT`: Custom base name for the output folder and HTML report (never overwrites existing paths, incrementing to `_2`, `_3`, ...).
- `--batch-size INTEGER`: Maximum segments per LLM batch call (default `5`).
- `--merge`: Combine multiple input files in argument order into a single `<base>_merged/` (or `--name`) report with incremental temp cleanup.
- `--extract-only`: Run rasterization and OCR extraction without translation.
- `--force-ocr`: Ignore embedded PDF digital text and force OCR across all pages.
- `--use-ai-ocr`: Route OCR extraction through the Ollama vision model (`--ocr-model`).

### `loctran convert INPUT_PATHS...` Options

- `INPUT_PATHS...`: One or more `.pdf`, `.jpg`, `.jpeg`, or `.png` files (or folders containing them).
- `--size TEXT`: Target maximum byte budget per file, or for the combined file when `--merge` is set (default `1MB`).
- `--format [pdf|jpg|png]`: Output file format (default `pdf`).
- `--merge`: Merge multiple PDFs and images in argument order into one compressed output file.
- `--name TEXT`, `-n TEXT`: Custom base name for the saved output file or batch `.zip` archive (auto-detects numbered series when omitted and increments `_2`, `_3` rather than overwriting).
- `--output PATH`: Output directory for converted files and batch `.zip` archives (default `outputs/` beside the first input).

```bash
# Translate a French report to Spanish with the 12B TranslateGemma model
loctran translate report.pdf --lang Spanish --source-lang fr --model translategemma:12b

# Merge and translate multiple mixed-format inputs into one continuous report
loctran translate intro.pdf page2.png notes.txt --lang English --merge

# Translate a scanned PDF using Ollama Vision OCR
loctran translate scan.pdf --lang English --force-ocr --use-ai-ocr --ocr-model glm-ocr

# Merge multiple scans and PDFs into one PDF compressed under 2 MB
loctran convert receipt1.jpg receipt2.png summary.pdf --merge --size 2MB --output ./merged
```

### Key Environment Variables

- `LOCTRAN_HOME`: Runtime directory for `config.toml`, `jobs.db`, `uploads/`, and `outputs/` (default `~/.loctran`).
- `OLLAMA_HOST`: Ollama server URL for container or remote-host setups (default `http://127.0.0.1:11434`).
- `LOCTRAN_OLLAMA_TIMEOUT` / `LOCTRAN_TRANSLATE_TIMEOUT`: Vision OCR and translation request timeouts in seconds (default `120`).
- `LOCTRAN_NUM_CTX`: Token context window passed to Ollama translation calls (default `8192`).
- `LOCTRAN_TRANSLATE_WORKERS`: Concurrent worker threads for single-turn `translategemma` chunk translation (default `2`).

---

## Docker

Inside a container, `127.0.0.1` points to the container namespace rather than the host, so pass `OLLAMA_HOST`:

```bash
docker build -t loctran .

docker run --rm -p 127.0.0.1:8000:8000 \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  -v loctran_data:/root/.loctran \
  -v loctran_reports:/root/Documents \
  loctran
```

On Linux Docker Engine, add `--add-host=host.docker.internal:host-gateway`. The default image installs 9 common Tesseract language packs (~350 MB smaller than `tesseract-ocr-all`), and you can pass `--build-arg TESSERACT_LANGS="tesseract-ocr-all"` during `docker build` when all ~160 language packs are needed. The container starts with `--no-desktop --no-browser --host 0.0.0.0` automatically.

---

## Documentation & Contributing

- **Documentation**: [loctran.readthedocs.io/en/latest/](https://loctran.readthedocs.io/en/latest/) (build locally with `pip install -e ".[docs]"` and `make docs`).
- **Contributing**: See [CONTRIBUTING.md](https://github.com/anzalks/loctran/blob/main/CONTRIBUTING.md) for test, lint, type-check, screenshot, and pull request workflows.
- **Security & Third-Party Notices**: See [SECURITY.md](https://github.com/anzalks/loctran/blob/main/SECURITY.md) and [THIRD_PARTY_NOTICES.md](https://github.com/anzalks/loctran/blob/main/THIRD_PARTY_NOTICES.md).
- **Release History**: See [CHANGELOG.md](https://github.com/anzalks/loctran/blob/main/CHANGELOG.md).

---

## License

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)

Loctran is dual-licensed:

- **Open source**: [GNU Affero General Public License v3.0](https://github.com/anzalks/loctran/blob/main/LICENSE) (`AGPL-3.0-or-later`). You may use, modify, and distribute Loctran under the AGPL, which requires that modified versions or networked services built on Loctran also release full source code under the AGPL.
- **Commercial**: A proprietary license is available for organizations unable to adopt AGPL copyleft terms. Contact **anzal.ks@gmail.com** for licensing terms.

Copyright (C) 2026 Anzal K. Shahul. All rights reserved.

All runtime Python dependencies (`BSD`, `MIT`, `Apache-2.0`), external system tools (`Tesseract OCR` and `Ollama`), and recommended Ollama model terms (TranslateGemma and GLM-OCR) are inventoried in [THIRD_PARTY_NOTICES.md](https://github.com/anzalks/loctran/blob/main/THIRD_PARTY_NOTICES.md) and [THIRD_PARTY_LICENSES.md](https://github.com/anzalks/loctran/blob/main/THIRD_PARTY_LICENSES.md).
