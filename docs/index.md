# Loctran Documentation

![Loctran logo](../loctran/server/static/logo.svg)

Loctran translates and converts PDFs, scanned images, and plain-text documents on local hardware. Both page rendering and digital PDF character extraction run through pypdfium2 without Poppler, Ghostscript, or pdfplumber. Scanned pages combine single-pass Tesseract Optical Character Recognition (OCR) and pure-Pillow Gaussian adaptive thresholding with optional vision-model OCR, and translation runs against a local Ollama Large Language Model (LLM) server. All document files remain on the local filesystem and communicate only with the configured Ollama endpoint (`127.0.0.1:11434` by default), requiring zero cloud accounts or external API keys.

## Processing Pipeline

Loctran preserves source page geometry by separating visual rasterization from text extraction and overlaying translated segments back onto each rendered page image.

```text
Input file (.pdf, .jpg, .jpeg, .png, .txt)
  -> Adaptive page rasterization (pypdfium2: 144 DPI digital / 288 DPI OCR)
  -> Digital text extraction (pypdfium2 get_textpage) or OCR (single-pass Tesseract hOCR / Ollama vision model)
  -> Bounding-box deduplication and line-height paragraph grouping
  -> Local LLM translation via Ollama (single-turn TranslateGemma or batched JSON chat)
  -> Self-contained HTML overlay report with DOM font fitting
```

Digital PDFs bypass OCR unless `--force-ocr` or Vision OCR is selected, extracting character boxes and font sizes directly through PDFium at 144 DPI (`scale=2`). Scanned pages render at 288 DPI (`scale=4`) and run through single-pass Tesseract hOCR with pure-Pillow Gaussian adaptive thresholding, an inverted-luminance fallback (minimum confidence 60), and orientation detection when initial word yield is sparse.

## Interface Walkthrough

The browser interface exposes two local tools: **Translator** for layout-preserving document translation and **Converter** for byte-budget PDF compression and format conversion.

| Landing & Mode Selection | Document Queued |
| --- | --- |
| ![Loctran landing screen](screenshots/app_home.png) | ![PDF queued for processing](screenshots/pdf_uploaded.png) |

| Language & Model Selection | Live 4-Stage Pipeline |
| --- | --- |
| ![Translation models and languages configured](screenshots/translation_configured.png) | ![Translation job in progress](screenshots/translation_in_progress.png) |

| Layout-Preserving HTML Overlay | Completed Job Controls |
| --- | --- |
| ![Translated HTML overlay output](screenshots/result.png) | ![Completed translation summary](screenshots/translation_complete.png) |

```{toctree}
:maxdepth: 2
:caption: User Guide

installation
quickstart
web-ui
cli
```

```{toctree}
:maxdepth: 2
:caption: Operations & Security

models
docker
security
```

```{toctree}
:maxdepth: 2
:caption: Reference

api
```

```{toctree}
:maxdepth: 1
:caption: Project

contributing
changelog
```
