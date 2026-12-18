# Loctran Documentation

::::{container} loctran-hero
![Loctran logo](../loctran/server/static/logo.svg)

Loctran translates and converts PDFs, scanned images, and plain-text documents on local hardware using pypdfium2, Tesseract Optical Character Recognition (OCR), and Ollama Large Language Models (LLMs). Every document remains on the local filesystem and communicates only with your configured Ollama socket (`127.0.0.1:11434` by default), requiring zero cloud uploads, telemetry, or external API keys.

:::{container} loctran-pills
`Python 3.10–3.13` `100% On-Device` `PDFium + Tesseract + Ollama` `macOS · Linux · Windows`
:::
::::

::::{container} loctran-nav-grid

:::{container} loctran-nav-card
[Installation & Diagnostics](installation.md)

Install the lightweight Python package, platform Tesseract language packs, and default Ollama checkpoints (`glm-ocr` and `translategemma:4b`), then verify readiness with `loctran doctor`.
:::

:::{container} loctran-nav-card
[Quickstart](quickstart.md)

Launch the local Web UI with `loctran`, translate single PDFs or batch directories from the terminal, or run `--extract-only` OCR segmentation.
:::

:::{container} loctran-nav-card
[Web UI & Converter](web-ui.md)

Configure ISO source language packs, optional Vision OCR, `Light | Dark | System` themes, cooperative job cancellation, and byte-budget PDF/image compression.
:::

:::{container} loctran-nav-card
[Models, OCR & Security](models.md)

Tune `~/.loctran/config.toml`, TranslateGemma prompt routing, hybrid digital-plus-image OCR fallbacks, and local CSRF/CSP boundaries.
:::

::::

## Interface Walkthrough

The local browser workspace provides two instruments: **Translator** for layout-preserving document translation and **Converter** for byte-budget PDF compression and format conversion.

::::{container} loctran-gallery

:::{container} loctran-shot-card
![Loctran landing screen](screenshots/app_home.png)

**01 · Workspace & Appearance**
Select **Translator** or **Converter** and switch live between `Light`, `Dark`, and `System` palettes from the top toolbar.
:::

:::{container} loctran-shot-card
![PDF queued for processing](screenshots/pdf_uploaded.png)

**02 · Document Queued**
Drop a `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` file up to 50 MB and confirm file size and local Ollama model availability.
:::

:::{container} loctran-shot-card
![Translation models and languages configured](screenshots/translation_configured.png)

**03 · Language & Vision OCR**
Choose `Auto-detect` or 26 explicit ISO language packs, pick a TranslateGemma tier, and optionally enable `glm-ocr` for seals or complex scans.
:::

:::{container} loctran-shot-card
![Translation job in progress](screenshots/translation_in_progress.png)

**04 · 4-Stage Pipeline Telemetry**
Follow monotonic progress across `PDF / Raster`, `OCR`, `Ollama LLM`, and `Layout HTML` with mid-batch cooperative cancellation.
:::

:::{container} loctran-shot-card
![Completed translation summary](screenshots/translation_complete.png)

**05 · Completed Job Actions**
Open the finished translation directly in a browser tab (**View Report In Browser**) or reveal the saved folder in your system file manager.
:::

:::{container} loctran-shot-card
![Translated HTML overlay output](screenshots/result.png)

**06 · Side-by-Side HTML Overlay**
Compare source pages beside translated boxes matched to perimeter background luminance, native target-language typography, and border-safe bounds.
:::

::::

## Processing Pipeline

Loctran preserves source page geometry by separating visual page rasterization from text extraction and placing translated segments back onto each rendered page image.

```text
Input file (.pdf, .jpg, .jpeg, .png, .txt)
  -> Adaptive rasterization (pypdfium2: 144 DPI digital / 288 DPI OCR)
  -> Digital text (get_textpage) or OCR (Tesseract hOCR / Ollama vision)
  -> Cross-script-safe box deduplication and paragraph line grouping
  -> Local Ollama translation (TranslateGemma prompt or JSON batch)
  -> Standalone HTML overlay report with ResizeObserver DOM fitting
```

| Capability | Technical Mechanism |
| --- | --- |
| Unified PDF rasterization & digital extraction | Renders pages via pypdfium2 (`144 DPI` pure digital, `288 DPI` OCR and hybrid letterhead/figure pages) and reads character coordinates through PDFium without Poppler, Ghostscript, or pdfplumber |
| Bilingual, broken-CMap & dark-page OCR | Detects corrupted `/ToUnicode` layers, pairs non-Latin OSD scripts with `+eng`, normalizes dark backgrounds, and supports `+`-combined language packs (`--source-lang hi+ta`) |
| Model-aware local Ollama translation | Formats `translategemma` requests with Google's single-turn `{SOURCE_LANG} ({SOURCE_CODE}) to {TARGET_LANG} ({TARGET_CODE})` prompt and routes general chat models through validated JSON batches |
| Layout-preserving HTML overlay | Samples outer-perimeter background color, preserves native vector typography on target-language segments, estimates CJK/combining widths, and aligns RTL scripts cleanly |
| Strict local security boundary | Confines uploads to `$LOCTRAN_HOME/uploads`, isolates `/view/` routes to translation directories, validates same-origin CSRF headers, and enforces `script-src 'self'` CSP |

```{toctree}
:maxdepth: 2
:hidden:
:caption: Getting Started

installation
quickstart
```

```{toctree}
:maxdepth: 2
:hidden:
:caption: Interfaces

web-ui
cli
```

```{toctree}
:maxdepth: 2
:hidden:
:caption: Architecture & Operations

models
docker
security
```

```{toctree}
:maxdepth: 2
:hidden:
:caption: Reference & Project

api
contributing
changelog
```
