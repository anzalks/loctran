# Loctran

::::{container} loctran-hero
Loctran translates and converts PDFs, scanned images, and plain-text documents on local hardware using pypdfium2, Tesseract Optical Character Recognition (OCR), and Ollama Large Language Models (LLMs).

Files remain on your machine and communicate only with your local Ollama daemon (`127.0.0.1:11434` by default), with zero cloud uploads, telemetry, or external API keys.

:::{container} loctran-pills
`Python 3.10–3.13` `100% On-Device` `PDFium + Tesseract + Ollama` `macOS · Linux · Windows`
:::
::::

:::{container} loctran-demo-showcase
![Animated preview of Loctran translating a French PDF to English and rendering the side-by-side HTML overlay report](../demo/loctran_demo.gif)

**End-to-end local workflow**: Upload a PDF, choose source and target languages with local Ollama models, track the 4-stage pipeline strip, and inspect the layout-preserving HTML overlay report.
:::

## Quick Install

Install the Python package, pull the default local OCR and translation models in Ollama, and launch the browser workspace on `http://127.0.0.1:8000`:

```bash
pip install loctran
ollama pull glm-ocr
ollama pull translategemma:4b
loctran
```

## Explore the Documentation

::::{container} loctran-nav-grid

:::{container} loctran-nav-card
**Setup**

[Installation & Diagnostics](installation.md)

Install Python 3.10+, platform Tesseract language packs, and local Ollama models, then verify dependencies with the built-in health check.
:::

:::{container} loctran-nav-card
**Tutorial**

[Quickstart](quickstart.md)

Translate your first PDF in the Web UI, batch-process a folder of scans from the terminal, or compress a document to a target byte size.
:::

:::{container} loctran-nav-card
**Browser Workspace**

[Web UI Guide](web-ui.md)

Walk through the 6-screen interface tour covering language packs, Vision OCR, live 4-stage progress, cancellation, and format conversion.
:::

:::{container} loctran-nav-card
**Terminal & Batch**

[CLI Reference](cli.md)

Look up subcommands, flags, exit codes, multi-script language pack codes, and output directory layouts for automated pipelines.
:::

:::{container} loctran-nav-card
**Extraction & LLM**

[Models, OCR & Configuration](models.md)

Understand digital-vs-OCR routing, TranslateGemma RAM sizing, persistent configuration files, and runtime environment variables.
:::

:::{container} loctran-nav-card
**Privacy & Containers**

[Security & Privacy](security.md)

Review loopback isolation, upload directory confinement, same-origin request guards, Content Security Policy headers, and process safety.
:::

::::

## Architecture at a Glance

Loctran preserves source page geometry by separating page rasterization from text extraction and positioning translated boxes directly over each rendered page image.

```text
Input file (.pdf, .jpg, .jpeg, .png, .txt)
  -> Adaptive rasterization (pypdfium2: 144 DPI digital / 288 DPI OCR)
  -> Digital text (get_textpage) or OCR (Tesseract hOCR / Ollama vision)
  -> Cross-script-safe box deduplication and paragraph line grouping
  -> Local Ollama translation (TranslateGemma prompt or JSON batch)
  -> Standalone HTML overlay report with ResizeObserver DOM fitting
```

| Capability | Summary |
| --- | --- |
| Adaptive PDF rendering & digital extraction | Reads clean digital PDF text coordinates directly via pypdfium2 at 144 DPI without Poppler, Ghostscript, or pdfplumber, upgrading to 288 DPI only when OCR is required |
| Resilient bilingual & dark-page OCR | Recovers broken PDF font encodings automatically, pairs non-Latin scripts with English on bilingual pages, normalizes dark backgrounds, and routes seals or handwriting to Vision OCR |
| Model-aware local translation | Formats TranslateGemma requests with its native single-turn language prompt and validates batched JSON outputs across general Ollama chat models |
| Layout-preserving HTML overlay | Matches outer-perimeter background color and contrast, preserves native vector typography on target-language text, expands headings inside page borders, and supports CJK and RTL scripts |
| Byte-budget conversion & compression | Compresses PDFs and images to target KB/MB budgets, converts images to PDF, and exports multi-page PDFs to `.zip` image archives locally |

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
:caption: User Guides

web-ui
cli
```

```{toctree}
:maxdepth: 2
:hidden:
:caption: Architecture & Operations

models
security
docker
```

```{toctree}
:maxdepth: 2
:hidden:
:caption: Reference & Project

api
contributing
changelog
```
