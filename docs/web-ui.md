# Web UI Guide

The Loctran Web UI provides a local browser workspace served from `127.0.0.1:8000` with zero external CDN requests, web fonts, or remote scripts. Every stylesheet, vector icon, and JavaScript module loads directly from the packaged static bundle.

## Visual Interface Tour

::::{container} loctran-gallery

:::{container} loctran-shot-card
![Loctran landing screen](screenshots/app_home.png)

**01 · Workspace & Appearance** Select **Translator** or **Converter** and switch live between `Light`, `Dark`, and `System` palettes from the top toolbar.
:::

:::{container} loctran-shot-card
![PDF queued for processing](screenshots/pdf_uploaded.png)

**02 · Document Queued** Drop 1 to 50 `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` files up to 50 MB each, reorder queued items, and confirm local Ollama model availability.
:::

:::{container} loctran-shot-card
![Translation models and languages configured](screenshots/translation_configured.png)

**03 · Language & Vision OCR** Choose `Auto-detect` or 26 explicit ISO language packs, pick a TranslateGemma tier, and optionally enable `glm-ocr` for seals or complex scans.
:::

:::{container} loctran-shot-card
![Translation job in progress](screenshots/translation_in_progress.png)

**04 · 4-Stage Pipeline Telemetry** Follow monotonic progress across `PDF / Raster`, `OCR`, `Ollama LLM`, and `Layout HTML` with mid-batch cooperative cancellation.
:::

:::{container} loctran-shot-card
![Completed translation summary](screenshots/translation_complete.png)

**05 · Completed Job Actions** Open the finished translation directly in a browser tab (**View Report In Browser**) or reveal the saved folder in your system file manager.
:::

:::{container} loctran-shot-card
![Translated HTML overlay output](screenshots/result.png)

**06 · Side-by-Side HTML Overlay** Compare source pages beside translated boxes matched to perimeter background luminance, native target-language typography, and border-safe bounds.
:::

::::

## Toolbar, Appearance Themes, and Desktop Lifecycle

The 40-pixel top toolbar displays the Loctran vector mark, a live engine status LED paired with a `127.0.0.1 · Local` monospace indicator, a contextual **Translator | Converter** workspace switcher, and a 3-way appearance control:

- **Light**: Applies the lavender-stone palette (`#F5F3F7` background, `#FFFFFF` elevated cards, `#241E30` primary ink, `#6B5A8E` muted-purple control accents).
- **Dark**: Applies the plum-obsidian palette (`#121016` background, `#18151E` and `#201C27` surfaces, `#EAE6F2` primary ink, `#9E8EC2` muted-lavender control accents).
- **System**: Tracks the operating system `prefers-color-scheme: dark` media query in real time and serves as the initial default.

The appearance control supports WAI-ARIA `radiogroup` keyboard navigation (`ArrowLeft`, `ArrowRight`, `Home`, `End`) and persists your preference in `localStorage` under `loctran-theme`.

When launched via `loctran` (or `loctran serve --desktop`), the browser maintains a `/ws_heartbeat` WebSocket connection with automatic reconnection backoff. Closing all Loctran browser tabs starts a 30-second grace timer (`GRACE_PERIOD = 30`) so page refreshes or running jobs are never interrupted before automatic shutdown. Pass `--no-desktop --no-browser` when running Loctran as a persistent background service or inside Docker.

## Translator Workspace

The **Translator** workspace accepts 1 to 50 `.pdf`, `.jpg`, `.jpeg`, `.png`, and `.txt` files (up to 50 MB per file).

### Multi-File Queue and One-Click Merge

- **Single-file view**: Selecting one file displays its filename, byte size, a `+ Add files` button to append additional documents without resetting the queue, and a clear button. The merge switch stays hidden while only one file is queued so single-file jobs remain uncluttered.
- **Ordered multi-file queue (`2` to `50` files)**: Adding a second file expands an ordered queue listing sequence numbers, format badges (`PDF`, `JPG`, `PNG`, `TXT`), individual and total byte sizes, up/down reorder buttons, and per-file remove controls.
- **Separate batch mode (default, merge off)**: Clicking **Translate N Files Separately** translates each file into its own subfolder inside `<first_stem>_batch/` and writes a self-contained `index.html` batch summary (`/view/{job_id}/index.html`, opened via **View Batch Report (N files)**) linking to every document's individual `<stem>.html` report.
- **Merge files into one document (default off)**: Switching this toggle on combines all queued files in exact queue order into a single `<first_stem>_merged/` workspace (`images/slide_1.*` through `images/slide_K.*`) and produces one continuous `<first_stem>_merged.html` report (**View Merged Report**).

### Language and Model Controls

- **Source Language**: Defaults to `auto` (automatic script and language detection) or accepts 26 explicit ISO language codes (`ar`, `zh-cn`, `zh-tw`, `cs`, `da`, `nl`, `en`, `fi`, `fr`, `de`, `hi`, `id`, `it`, `ja`, `ko`, `nb`, `fa`, `pl`, `pt`, `ru`, `es`, `sv`, `th`, `tr`, `uk`, `vi`). Selecting a known source language skips guessing and loads the matching Tesseract language pack immediately.
- **Target Language**: Specifies the output language passed to the translation model.
- **Translation Model**: Lists installed Ollama text and chat models filtered by translation capability, defaulting to `translategemma:4b`.
- **Use Vision Model for OCR**: Switches extraction from Tesseract to an Ollama vision model. Enable this control for circular seals, decorative calligraphy, handwritten annotations, dense borderless tables, or multi-script scans whose Tesseract `.traineddata` packs are not installed. Switching it on reveals the **OCR Vision Model** dropdown (filtered to vision-capable tags such as `glm-ocr`, `llava`, `minicpm-v`, `pixtral`, `moondream`, and `phi4`) and disables **Start Translation** if no vision model is pulled locally.

### Live 4-Stage Progress and Cooperative Cancellation

Active jobs display monotonic percentage progress across four stages:

1. `PDF / Raster`: Rasterizes PDF pages via pypdfium2 (`144 DPI` on pure digital pages, `288 DPI` on OCR, broken-`ToUnicode`, and mixed digital-plus-image pages).
2. `OCR`: Reads digital character coordinates via pypdfium2 `get_textpage()`, supplements embedded raster figures with Tesseract OCR, or runs 288 DPI Tesseract hOCR / Ollama Vision OCR.
3. `Ollama LLM`: Translates deduplicated paragraph segments with cross-page memoization.
4. `Layout HTML`: Builds the self-contained HTML overlay report.

Clicking **Cancel** sends `POST /cancel/{job_id}` and trips a cooperative cancellation check evaluated between pages, OCR segments, and translation batches. Cancelled jobs update `~/.loctran/jobs.db` to `cancelled`, remove temporary uploads inside `$LOCTRAN_HOME/uploads`, and return the workspace to the configuration form immediately.

### HTML Overlay Report Layout Rules

Completed translations open at `/view/{job_id}/<stem>.html` and save to `~/Documents/Loctran_Translations` by default:

- **Background and contrast matching**: Each translated box samples pixels 4 px outside its source rectangle to match local surface RGB color and switches text ink between `#000` and `#fff` by relative luminance without flashing white on dark-surface hover.
- **Native target-language preservation**: Segments already written in the target language remain in the collision map without drawing redundant opaque boxes over native vector typography, logos, or bilingual labels.
- **Border-safe horizontal and RTL expansion**: Single-line headings expand into open horizontal margin using Unicode East-Asian and combining-mark width estimates while stopping inside decorative page frames. Right-to-Left (RTL) scripts (Arabic, Hebrew, Persian, and Urdu) align right and expand leftward.
- **Non-whitespace script distribution**: Multi-box paragraphs in scripts without word spaces (Chinese, Japanese, Korean, Thai, Lao, Khmer, and Myanmar) divide characters proportionally across source boxes without leaving empty trailing placeholders.
- **Live DOM font fitting**: An embedded `fitBox` script attaches a `ResizeObserver` and font-load listener to measure actual `.translated-span` dimensions and scale overflowing text to fit on resize.

## Converter Workspace

The **Converter** workspace accepts 1 to 50 `.pdf`, `.jpg`, `.jpeg`, and `.png` files (up to 50 MB per file, while `.txt` files are rejected in Converter mode), compresses toward a target byte budget (`KB` or `MB`), and converts between `PDF`, `JPG`, and `PNG` locally without Ghostscript:

- **Multi-file separate batching (default, merge off)**: Applies your target byte budget to each queued file individually, writes unpacked outputs (`<stem>_compressed.<ext>`, `<stem>_2_compressed.<ext>`, ...) to `~/Documents/Loctran_Conversions` (or your chosen output folder), and packages 2 or more results into `<first_stem>_converted_batch.zip` (**Download Converted ZIP (N files)**).
- **Merge files into one PDF (default off)**: Appears when 2 or more files are queued. Switching it on locks the output format to `PDF`, imports vector `.pdf` pages and EXIF-upright `.jpg`/`.png` pages in exact queue order into a single PDF, and compresses the combined document toward your target byte budget (**Download Merged PDF**).
- **PDF to compressed PDF**: Evaluates raster scales (`2.0x`, `1.5x`, `1.0x`) across JPEG qualities (`80`, `60`, `40`) and returns the first candidate meeting your target size. If every candidate exceeds the original byte size, Loctran preserves the original PDF unchanged.
- **Image to compressed JPG or PNG**: Optimizes PNG output losslessly or steps JPEG quality across `85`, `70`, `50`, and `30`, returning the original image if recompression would enlarge the file.
- **Image to PDF (with target byte-budget enforcement)**: Normalizes EXIF camera orientation (`exif_transpose`), composites transparent pixels onto white RGB, and writes a lossless PDF when within your target byte budget, or searches scales (`1.0x`, `0.85x`, `0.70x`, `0.55x`) across JPEG qualities (`85`, `70`, `50`, `30`) to meet the requested size.
- **PDF to JPG or PNG (`.zip` archive for multi-page documents)**: Exports single-page PDFs directly as `.jpg` or `.png`, and packages multi-page PDFs (`<stem>_compressed_p001.png`, `<stem>_compressed_p002.png`, ...) into `<stem>_compressed_pages.zip` inside `~/Documents/Loctran_Conversions`.
