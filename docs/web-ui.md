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

The 40-pixel top toolbar displays the Loctran vector mark, a live engine status LED paired with a `127.0.0.1 · Local` monospace indicator, a contextual **Translator | Converter** workspace switcher, a **Setup** button (`#toolbar-setup-btn`) with a dependency status dot, and a 3-way appearance control:

- **Light**: Applies the lavender-stone palette (`#F5F3F7` background, `#FFFFFF` elevated cards, `#241E30` primary ink, `#6B5A8E` muted-purple control accents).
- **Dark**: Applies the plum-obsidian palette (`#121016` background, `#18151E` and `#201C27` surfaces, `#EAE6F2` primary ink, `#9E8EC2` muted-lavender control accents).
- **System**: Tracks the operating system `prefers-color-scheme: dark` media query in real time and serves as the initial default.

The appearance control supports WAI-ARIA `radiogroup` keyboard navigation (`ArrowLeft`, `ArrowRight`, `Home`, `End`) and persists your preference in `localStorage` under `loctran-theme`.

Clicking **Setup** (`#toolbar-setup-btn`) opens the System Setup modal immediately on any screen (including the Home landing screen) and re-probes `/api/system-check`, even after you dismiss the initial startup check with **Skip for now** or when all checks already pass. The button shows an amber status dot whenever a dependency is missing, provides a **Manage & Download Models** shortcut into the Translator model manager, and offers one-click installation (`POST /api/setup/install` with live `/api/setup/progress` polling) or copyable manual fallback commands for **Tesseract OCR**, **extra Tesseract language packs** (`tesseract-langs` via `brew install tesseract-lang` on macOS, `apt-get install -y tesseract-ocr-all` on Debian/Ubuntu, `dnf` language packs on Fedora/RHEL, and `pacman -S --noconfirm tesseract-data` on Arch), the **Ollama Runtime** (`brew install --cask ollama` on macOS, `apt`/`dnf`/`pacman` or the official install script on Linux, and `winget install -e --id Ollama.Ollama` or `choco install ollama -y` on Windows), and missing default models with live `MB / GB` and percentage progress.

::::{container} loctran-gallery

:::{container} loctran-shot-card
![System Setup modal opened from the top toolbar](screenshots/setup_wizard.png)

**System Setup Modal** Open **Setup** from the toolbar at any time to verify or install Tesseract OCR, OCR language packs, the Ollama runtime, and AI models, or launch **Manage & Download Models**.
:::

:::{container} loctran-shot-card
![Download Local Models panel streaming a model pull](screenshots/model_downloader.png)

**Download Local Models Panel** Open **Get Models** inside Translator to pull RAM-aware presets (`translategemma:4b`, `translategemma:12b`, `glm-ocr:latest`) or custom Ollama tags with live `MB / GB` and percentage progress.
:::

::::

When launched via `loctran` (or `loctran serve --desktop`), the browser maintains a `/ws_heartbeat` WebSocket connection with automatic reconnection backoff. Closing all Loctran browser tabs starts a 30-second grace timer (`GRACE_PERIOD = 30`) so page refreshes or running jobs are never interrupted before automatic shutdown. Pass `--no-desktop --no-browser` when running Loctran as a persistent background service or inside Docker.

## Translator Workspace

The **Translator** workspace accepts 1 to 50 `.pdf`, `.jpg`, `.jpeg`, `.png`, and `.txt` files (up to 50 MB per file).

### Multi-File Queue, Output Naming, and One-Click Merge

- **Single-file view**: Selecting one file displays its filename, byte size, a `+ Add files` button to append additional documents without resetting the queue, and a clear button. The merge switch stays hidden while only one file is queued so single-file jobs remain uncluttered.
- **Ordered multi-file queue (`2` to `50` files)**: Adding a second file expands an ordered queue listing sequence numbers, format badges (`PDF`, `JPG`, `PNG`, `TXT`), individual and total byte sizes, up/down reorder buttons, and per-file remove controls.
- **Separate batch mode (default, merge off)**: Clicking **Translate N Files Separately** translates each file into its own subfolder inside `<base>_batch/` and writes a self-contained `index.html` batch summary (`/view/{job_id}/index.html`, opened via **View Batch Report (N files)**) linking to every document's individual `<stem>.html` report.
- **Merge files into one document (default off)**: Switching this toggle on combines all queued files in exact queue order into a single `<base>_merged/` workspace (`images/slide_1.*` through `images/slide_K.*`) and produces one continuous `<base>_merged.html` report (**View Merged Report**), moving and cleaning up each intermediate document folder incrementally so temporary disk usage stays bounded.
- **Output Name and non-overwriting `_2` / `_3` increments**: Whenever 1 or more files are queued, an **Output Name** row appears above the start button with a live monospace extension badge (`.html`, `/index.html`, `.pdf`, `.jpg`, `.png`, or `.zip`). When 2 or more files form a numbered sequence sharing a base of at least 3 characters (such as `invoice_01.pdf` and `invoice_02.pdf`), Loctran suggests that shared base (`invoice_batch` or `invoice_merged`), falling back to `<first_stem>_batch` or `<first_stem>_merged` for unrelated filenames. Entering a custom name saves directly under that stem without adding automatic suffixes, and existing folders or files on disk are never overwritten (collisions increment automatically to `_2`, `_3`, and so on).

::::{container} loctran-gallery

:::{container} loctran-shot-card
![Multi-file queue in Translator with Merge enabled](screenshots/multifile_merge.png)

**Translator Multi-File Merge** Queue 2 to 50 documents, enable **Merge files into one document**, and save under an automatic shared-series **Output Name** (`paris_guide_merged.html`).
:::

:::{container} loctran-shot-card
![Multi-file queue in Converter with Merge to PDF enabled](screenshots/converter_merge.png)

**Converter Multi-File PDF Merge** Combine mixed PDFs and images in queue order into a single byte-budget-compressed PDF (`site_survey_merged.pdf`) under your target `MB` or `KB` ceiling.
:::

::::

### Language and Model Controls

- **Source Language**: Defaults to `auto` (automatic script and language detection) or accepts 26 explicit ISO language codes (`ar`, `zh-cn`, `zh-tw`, `cs`, `da`, `nl`, `en`, `fi`, `fr`, `de`, `hi`, `id`, `it`, `ja`, `ko`, `nb`, `fa`, `pl`, `pt`, `ru`, `es`, `sv`, `th`, `tr`, `uk`, `vi`). Selecting a known source language skips guessing and loads the matching Tesseract language pack immediately.
- **Target Language**: Specifies the output language passed to the translation model.
- **Translation Model**: Lists installed Ollama text and chat models filtered by translation capability, defaulting to `translategemma:4b`.
- **Get Models (On-Demand Model Downloader)**: Clicking **Get Models** beside **Translation Model** (or when no vision OCR model is installed) toggles the inline **Download Local Models** panel backed by `GET /api/model-catalog` and `POST /api/pull-model`. The panel offers one-click downloads for three RAM-aware curated presets (`translategemma:4b` at ~3.3 GB recommended under 16 GB RAM, `translategemma:12b` at ~8.1 GB recommended on 16 GB+ RAM hosts, and `glm-ocr:latest` at ~2.2 GB for Vision OCR), accepts any custom Ollama model tag (for example, `qwen2.5:7b`), streams live `MB / GB` and percentage progress (`GET /api/pull-status/<model>`), and refreshes and selects the newly pulled checkpoint automatically when complete.
- **Inline Tesseract & Language-Pack Repair**: If Tesseract is missing, Translator shows an inline **Install Tesseract** banner inside the controls panel. If Tesseract has only English data installed and you select a non-English **Source Language**, Translator displays a one-click **Install Language Packs** action (`tesseract-langs`) so you can install multi-script `.traineddata` packs without leaving the browser.
- **Use Vision Model for OCR**: Switches extraction from Tesseract to an Ollama vision model. Enable this control for circular seals, decorative calligraphy, handwritten annotations, dense borderless tables, or multi-script scans whose Tesseract `.traineddata` packs are not installed. Switching it on reveals the **OCR Vision Model** dropdown (filtered to vision-capable tags such as `glm-ocr`, `llava`, `minicpm-v`, `pixtral`, `moondream`, and `phi4`) and disables **Start Translation** if no vision model is pulled locally.

### Live 4-Stage Progress and Cooperative Cancellation

Active jobs display monotonic percentage progress across four stages:

1. `PDF / Raster`: Rasterizes PDF pages one page at a time (`O(1)` page RAM, `16 MP` per-page pixel ceiling, `quality=92` JPEG slides) via pypdfium2 (`144 DPI` on pure digital pages, `288 DPI` on OCR, broken-`ToUnicode`, and mixed digital-plus-image pages) and normalizes EXIF-rotated photo uploads.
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

The **Converter** workspace accepts 1 to 50 `.pdf`, `.jpg`, `.jpeg`, and `.png` files (up to 50 MB per file, while `.txt` files are rejected in Converter mode), treats your target byte size (`KB` or `MB`) as a strict upper ceiling (`<= target_size`) while maximizing visual fidelity up to that ceiling, and converts between `PDF`, `JPG`, and `PNG` locally without Ghostscript:

- **Output Name, shared-series defaults, and zero overwrites**: Suggestions automatically collapse numbered series (`scan-1.jpg` + `scan-2.jpg` -> `scan_converted_batch.zip` or `scan_merged.pdf`) or use `<first_stem>`. Entering a custom **Output Name** saves the file or batch archive under that exact stem (without appending `_compressed` or `_converted_batch`), and any collision on disk increments sequentially to `_2`, `_3`, and so on.
- **Multi-file separate batching (default, merge off)**: Applies your target byte budget to each queued file individually, writes unpacked outputs (`<stem>_compressed.<ext>`, `<stem>_2_compressed.<ext>`, ...) to `~/Documents/Loctran_Conversions` (or your chosen output folder), and packages 2 or more results into `<base>_converted_batch.zip` (or `<custom_name>.zip` when named explicitly).
- **Merge files into one PDF (default off)**: Appears when 2 or more files are queued. Switching it on locks the output format to `PDF`, imports vector `.pdf` pages and EXIF-upright `.jpg`/`.png` pages (normalized to standard `<= 842 pt` A4/Letter page geometry) in exact queue order, and compresses the combined document toward your target byte budget (**Download Merged PDF**).
- **Continuous two-band quality ladder, `540..72` DPI escalation, and 6-probe binary search**: Files already within `target_size` pass through losslessly. On larger multi-page PDFs, Loctran keeps vector and chart pages lossless up to `85%` of the per-page budget (`<= 75%` cumulative budget), searches `300..72` DPI tiers across a continuous two-band JPEG ladder (**Band 1**: `4:4:4` chroma across `Q=68..100`, falling back to **Band 2**: `4:2:0` chroma across `Q=28..86` only when Band 1 `Q=68` exceeds budget) using 6-probe on-disk binary search and skipped-DPI verification, greedily promotes rasterized pages back to lossless vector pages, escalates to `420` and `540` DPI plus per-page lossless `/FlateDecode` whenever `300 DPI, Q=100` leaves over `10%` headroom, and returns the original PDF unchanged if recompression would not shrink it.
- **Zero-reencode DCT / lossless Flate Image-to-PDF and true-color PNG search**: Image-to-PDF wraps upright RGB or grayscale `.jpg` inputs (`<= 20 MP`, or `<= 26 MP` when `target_size >= 8 MB`) directly in `/Filter /DCTDecode` PDF XObjects with zero re-encoding when within budget, embeds `.png` inputs first as strip-streamed lossless `/Indexed` or `/DeviceRGB /FlateDecode` PDF streams when within budget, searches the continuous two-band ladder (`4:4:4` `Q=68..100` then `4:2:0` `Q=28..86`) across scales `1.0x` down to `0.40x` at normalized `<= 842 pt` A4/Letter geometry, and probes scaled lossless `/FlateDecode` (`0.75x..0.98x`) whenever `scale=1.0, Q=100` leaves over `10%` headroom. JPEG compression searches the same two-band ladder (`4:4:4` `Q=68..100` then `4:2:0` `Q=25..86`), while high-color (`> 256` colors) PNG compression binary-searches true-color 24/32-bit Lanczos scales (`0.72x` to `0.98x`) before falling back to `256`- or `128`-color adaptive palettes.
- **PDF to JPG or PNG (`.zip` archive for multi-page documents)**: Allocates per-page byte budgets across all pages, exports single-page PDFs directly as `.jpg` or `.png`, and packages multi-page PDFs into `<stem>_compressed_pages.zip`.
- **Bounded `O(1)`-page-RAM streaming**: Every PDF render, page import, and image conversion processes one page at a time under a `16 MP` standard PDF page cap (`20 MP` standard single-image cap, escalating up to `26 MP` on `>= 8 MB` high-ceiling jobs while keeping peak Python heap `< 100 MB`) with disk-backed temporary candidates, keeping memory usage flat on multi-hundred-page documents.
