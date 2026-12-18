# Web UI Guide

The Loctran Web UI provides a local browser workspace served from `127.0.0.1:8000` with zero external CDN requests, fonts, or scripts. All styles, vector icons, and application logic load directly from the packaged static bundle.

## Server Lifecycle and Desktop Heartbeat

Running `loctran` (or `loctran serve`) starts the server in desktop mode (`--desktop`) and opens a browser tab once `/health` responds. While the tab remains open, the frontend maintains a WebSocket heartbeat on `/ws_heartbeat` with automatic reconnection backoff. When all browser tabs close, the server waits through a 30-second grace period (`GRACE_PERIOD = 30`) so page reloads or active jobs are not interrupted, then shuts down. Pass `--no-desktop --no-browser` when running Loctran as a persistent background service or inside a container.

## Instrument Toolbar and Appearance Control

The 40-pixel top toolbar displays the Loctran vector mark, a live engine status LED paired with a `127.0.0.1 · Local` monospace indicator, a contextual **Translator | Converter** workspace switcher, and a 3-way appearance segmented control.

- **Light**: Applies the lavender-stone palette (`#F5F3F7` background, `#FFFFFF` elevated cards, `#241E30` primary ink, `#6B5A8E` muted-purple control accents).
- **Dark**: Applies the plum-obsidian palette (`#121016` background, `#18151E` and `#201C27` surfaces, `#EAE6F2` primary ink, `#9E8EC2` muted-lavender control accents).
- **System**: Tracks the operating system `prefers-color-scheme: dark` media query in real time and serves as the initial default.

The appearance control supports WAI-ARIA `radiogroup` keyboard navigation (`ArrowLeft`, `ArrowRight`, `Home`, `End`) and stores your choice in `localStorage` under `loctran-theme`. Switching appearance updates both the workspace surfaces and the vector logo CSS custom properties immediately.

## Translator Workspace

The **Translator** workspace accepts `.pdf`, `.jpg`, `.jpeg`, `.png`, and `.txt` uploads up to 50 MB per file.

### Language and Model Controls

- **Source Language**: Defaults to `auto` (automatic language detection with Tesseract second-pass pack selection when confidence exceeds threshold) or accepts 26 explicit ISO language codes (`ar`, `zh-cn`, `zh-tw`, `cs`, `da`, `nl`, `en`, `fi`, `fr`, `de`, `hi`, `id`, `it`, `ja`, `ko`, `nb`, `fa`, `pl`, `pt`, `ru`, `es`, `sv`, `th`, `tr`, `uk`, `vi`). Selecting the known source language skips language guessing and loads the matching Tesseract language pack directly.
- **Target Language**: Specifies the output language passed to the translation model.
- **Translation Model**: Lists installed Ollama text and chat models filtered by translation capability, defaulting to `translategemma:4b`.
- **Use Vision Model for OCR**: Toggles Ollama vision-model extraction in place of Tesseract. Enable this control when documents contain curved circular seals, decorative calligraphy, handwritten annotations, dense borderless tables, or multiple non-Latin scripts on one scanned page without the corresponding Tesseract `.traineddata` packs installed. When switched on, the form reveals the **OCR Vision Model** selector (filtered to vision-capable tags such as `glm-ocr`, `llava`, `minicpm-v`, `pixtral`, `moondream`, and `phi4`) and disables **Start Translation** if no vision model is installed locally.

:::{container} loctran-wide-figure
![Translator workspace configured with French source pack, TranslateGemma 4B, and GLM-OCR](screenshots/translation_configured.png)

**Translator configuration**: Explicit source language selection (`French`), `translategemma:4b` translation model, and optional `glm-ocr:latest` vision extraction enabled.
:::

### Live 4-Stage Progress and Cooperative Cancellation

During execution, the progress view displays monotonic percentage completion alongside a 4-stage pipeline indicator:

1. `PDF / Raster`: Rasterizes PDF pages via pypdfium2 at adaptive resolution (`scale=2` / 144 DPI on pure digital pages, `scale=4` / 288 DPI on OCR pages, broken-`ToUnicode` pages, and pages with uncovered embedded raster images).
2. `OCR`: Extracts digital text coordinates via pypdfium2 `get_textpage()`, supplements embedded raster figures with Tesseract OCR, or runs single-pass 288 DPI Tesseract hOCR / Ollama Vision OCR with dark-background normalization and bilingual `<script>+eng` OSD pairing.
3. `Ollama LLM`: Translates deduplicated paragraph segments with cross-page memoization.
4. `Layout HTML`: Assembles the standalone HTML overlay report.

Clicking **Cancel** sends `POST /cancel/{job_id}` and triggers a cooperative cancellation predicate checked between pages, OCR segments, and translation batches. Cancelled jobs transition directly to `cancelled` in the SQLite job store (`~/.loctran/jobs.db`), clean up temporary upload files inside `$LOCTRAN_HOME/uploads`, and return the UI to the configuration form without freezing or requiring a server restart.

### Layout-Preserving HTML Overlay Report

Completed translations open at `/view/{job_id}/<stem>.html` and can also be revealed on disk (`~/Documents/Loctran_Translations` by default when triggered from the Web UI, or a user-chosen output folder). For each translated bounding box, Loctran samples perimeter pixels 4 pixels outside the source rectangle to match background RGB color and switches foreground text between `#000` and `#fff` by relative luminance. Segments that are already in the target language remain in the collision bounds without drawing redundant white boxes over native vector typography or logos. Single-line headings expand into free horizontal margin using Unicode East-Asian and combining-mark width estimates while stopping inside decorative borders, and Right-to-Left (RTL) scripts (Arabic, Hebrew, Persian, and Urdu) align to the right edge and expand leftward into free space. In the browser, an embedded `fitBox` script attaches a `ResizeObserver` and font-load listener to measure actual inner `.translated-span` dimensions and scale overflowing text cleanly. For scripts without word spaces (Chinese, Japanese, Korean, Thai, Lao, Khmer, and Myanmar), multi-box paragraphs divide characters proportionally across source boxes without emitting empty untranslated placeholders.

:::{container} loctran-wide-figure
![Side-by-side HTML overlay report comparing original French PDF slide with translated English overlay](screenshots/result.png)

**Translation Report viewer**: Side-by-side comparison pairing the rasterized source slide on the left with positioned, background-matched translated overlay boxes on the right.
:::

## Converter Workspace

The **Converter** workspace compresses PDFs and images to a target byte budget (`KB` or `MB`) and converts between `PDF`, `JPG`, and `PNG` without Ghostscript or external cloud services.

- **PDF to compressed PDF**: Searches across raster scales (`2.0x`, `1.5x`, `1.0x`) and JPEG qualities (`80`, `60`, `40`), returning the first candidate that meets your target byte size. If every candidate exceeds the original file size, Loctran preserves a byte-for-byte copy of the original PDF rather than inflating it.
- **Image to compressed JPG or PNG**: Optimizes PNG output losslessly or steps JPEG quality across `85`, `70`, `50`, and `30` to meet the target size, falling back to the original image if recompression enlarges the file.
- **Image to PDF**: Wraps `.jpg`, `.jpeg`, or `.png` inputs into a standards-compliant RGB PDF document.
- **PDF to JPG or PNG (`.zip` archive for multi-page documents)**: Renders single-page PDFs directly to a `.jpg` or `.png` download. When the source PDF contains 2 or more pages, Loctran renders every page (`<stem>_compressed_p001.png`, `<stem>_compressed_p002.png`, and so on) and packages them into a single `<stem>_compressed_pages.zip` archive served from `/view_file/{job_id}/<stem>_compressed_pages.zip`. Converter outputs are written to `~/Documents/Loctran_Conversions` unless you choose another folder.
