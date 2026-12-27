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

**End-to-end local workflow**: Queue 1 to 50 PDFs, images, or text files (translating or converting separately by default or toggling one-click Merge), customize **Output Name** without overwriting existing files, track the 4-stage pipeline strip, and inspect the layout-preserving HTML overlay report.
:::

## Quick Install

Install the Python package, pull the default local OCR and translation models in Ollama, and launch the browser workspace on `http://127.0.0.1:8000`:

```bash
pip install loctran
ollama pull glm-ocr
ollama pull translategemma:4b
loctran
```

You can also launch `loctran` right after `pip install loctran` and use the Web UI toolbar **Setup** button or **Get Models** panel to install missing dependencies and download curated (`translategemma:4b`, `translategemma:12b`, `glm-ocr:latest`) or custom Ollama models with live `MB / GB` and percentage progress.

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

Translate or convert single files, 50-file batches, or one-click merged documents in the Web UI and terminal with custom output names.
:::

:::{container} loctran-nav-card
**Browser Workspace**

[Web UI Guide](web-ui.md)

Walk through the 10-screen interface tour covering **Setup**, **Get Models**, multi-file queues, one-click Merge, Output Name, Vision OCR, 4-stage progress, and byte-budget conversion.
:::

:::{container} loctran-nav-card
**Terminal & Batch**

[CLI Reference](cli.md)

Look up `loctran serve`, `translate`, `convert`, and `doctor` flags, `--merge` and `--name` options, multi-script language pack codes, and output directory layouts.
:::

:::{container} loctran-nav-card
**Extraction & LLM**

[Models, OCR & Configuration](models.md)

Understand digital-vs-OCR routing, TranslateGemma RAM sizing, persistent configuration files, and runtime environment variables.
:::

:::{container} loctran-nav-card
**Privacy & Containers**

[Security & Privacy](security.md)

Review loopback isolation, batch upload confinement, same-origin CSRF guards, air-gapped CSP headers, TLS verification, and license compliance.
:::

::::

## Architecture at a Glance

Loctran preserves source page geometry by separating page rasterization from text extraction and positioning translated boxes directly over each rendered page image.

```text
Input files (1 to 50 .pdf, .jpg, .jpeg, .png, .txt; separate batch or one-click merge)
  -> Bounded O(1)-page-RAM rasterization (pypdfium2: 144 DPI digital / 288 DPI OCR, 16 MP cap)
  -> Digital text (get_textpage) or OCR (Tesseract hOCR / Ollama vision)
  -> Cross-script-safe box deduplication and paragraph line grouping
  -> Local Ollama translation (TranslateGemma prompt or JSON batch)
  -> Standalone HTML overlay report (or batch index.html) with ResizeObserver DOM fitting
```

| Capability | Summary |
| --- | --- |
| Multi-file batching, one-click merge & Output Name | Queues 1 to 50 files in Translator and Converter (separate batch outputs by default or one-click merged reports/PDFs), collapses numbered series (`invoice_01` + `invoice_02` -> `invoice`), and increments `_2`, `_3` without overwriting |
| Adaptive PDF rendering & digital extraction | Reads clean digital PDF text coordinates directly via pypdfium2 at 144 DPI (`16 MP` page cap) without Poppler, Ghostscript, or pdfplumber, upgrading to 288 DPI only when OCR is required |
| Resilient bilingual & dark-page OCR | Recovers broken PDF font encodings automatically, pairs non-Latin scripts with English on bilingual pages, normalizes dark backgrounds, and routes seals or handwriting to Vision OCR |
| Model-aware local translation | Formats TranslateGemma requests with its native single-turn language prompt and validates batched JSON outputs across general Ollama chat models |
| Layout-preserving HTML overlay | Matches outer-perimeter background color and contrast, preserves native vector typography on target-language text, expands headings inside page borders, and supports CJK and RTL scripts |
| `O(1)`-page-RAM byte-budget conversion | Preserves compact vector PDF pages losslessly, normalizes photos to `<= 842 pt` A4/Letter pages, binary-searches quality across `540`..`72` DPI on a continuous two-band JPEG ladder (`4:4:4` `Q=68..100`, then `4:2:0` `Q=25..86`) with true-color PNG scaling before adaptive palettes under `16`-`26 MP` page caps, and exports multi-page or batch `.zip` archives |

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
