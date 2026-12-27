# Quickstart

You can translate and convert documents either in the local Web UI or from a terminal. If Tesseract, extra OCR language packs, Ollama, or default models are not yet installed, click **Setup** in the Web UI top toolbar or **Get Models** inside **Translator** to install dependencies and stream model downloads (`MB / GB` and `%`) directly in the browser.

## Translate a Document in the Web UI

Run `loctran` with no arguments to start the local server on `http://127.0.0.1:8000` and open your default browser:

```bash
loctran
```

1. Select **Translator** on the landing screen.
2. Drop 1 to 50 `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` files (up to 50 MB each) onto the upload zone, or click `+ Add files` to append more documents and reorder them with the up/down controls.
3. When 2 or more files are queued, leave **Merge files into one document** off (the default) to translate each file separately into a navigable batch `index.html` report, or switch **Merge files into one document** on to combine all queued files in order into one continuous report.
4. Choose **Source Language** (`Auto-detect` or an explicit ISO language pack such as `French`) and **Target Language** (for example, `English`).
5. Pick a **Translation Model** (or click **Get Models** to pull curated presets `translategemma:4b`, `translategemma:12b` for 16 GB+ hosts, `glm-ocr:latest`, or any custom Ollama model tag with live streaming `MB / GB` and percentage progress via `GET /api/model-catalog` and `POST /api/pull-model`), and switch **Use Vision Model for OCR** on to route curved seals, dense tables, and low-contrast scans through `glm-ocr`.
6. Optionally edit **Output Name** to set a custom folder name (numbered series such as `invoice_01.pdf` + `invoice_02.pdf` automatically default to `invoice_batch` or `invoice_merged`).
7. Click the primary start button to follow the 4-stage progress strip, then click **View Report In Browser**, **View Batch Report**, or **View Merged Report** (or **Show in Finder** / your system file manager) when processing completes.

## Compress or Convert Files in the Web UI

1. Select **Converter** on the landing screen (or switch to **Converter** in the top toolbar).
2. Upload 1 to 50 `.pdf`, `.jpg`, `.jpeg`, or `.png` files up to 50 MB each and reorder queued items if needed.
3. When 2 or more files are queued, leave **Merge files into one PDF** off (the default) to convert each file separately under its own byte budget, or switch **Merge files into one PDF** on to combine all queued PDFs and images in order into a single byte-budget-compressed PDF.
4. Enter a target byte ceiling (`KB` or `MB`), pick the output format (`PDF`, `JPG`, or `PNG`), and optionally enter a custom **Output Name** (Loctran tries lossless passthrough, zero-reencode `/DCTDecode` JPEG-to-PDF, and lossless `/FlateDecode` PNG-to-PDF first, then searches `540..72 DPI` across a continuous two-band ladder of `4:4:4` `Q=68..100` and `4:2:0` `Q=25..86` with greedy lossless page promotion and `< 100 MB` `O(1)`-page-RAM streaming).
5. Click the primary start button to download the converted file, `<base>_converted_batch.zip` (for separate multi-file batches), `<base>_merged.pdf` (when merged), or `<stem>_compressed_pages.zip` (when exporting a multi-page PDF to images).

::::{container} loctran-gallery

:::{container} loctran-shot-card
![Multi-file translation merge in the Web UI](screenshots/multifile_merge.png)

**Multi-File Translation Merge** Queue multiple documents in **Translator**, toggle **Merge files into one document**, and save one combined HTML overlay report (`paris_guide_merged.html`).
:::

:::{container} loctran-shot-card
![Multi-file PDF merge and compression in Converter](screenshots/converter_merge.png)

**Multi-File PDF Merge & Compression** Queue PDFs and images in **Converter**, toggle **Merge files into one PDF**, and compress the combined document under a target byte ceiling (`site_survey_merged.pdf`).
:::

::::

## Translate from the CLI

Pass one or more files or directories to `loctran translate` for headless execution (separate outputs by default, or one combined report with `--merge`):

```bash
# Translate a single French PDF into English
loctran translate article.pdf --lang English --source-lang fr

# Translate multiple files into one merged HTML report with a custom output name
loctran translate cover.png body.pdf appendix.txt --lang English --merge --name full_dossier

# Batch-translate all supported files in a directory separately
loctran translate ./scans --lang German --source-lang en --output ./scans_de

# Run OCR extraction only without LLM translation
loctran translate notes.png --extract-only --use-ai-ocr \
  --ocr-model glm-ocr --output ./extracted_notes
```

When translating a multi-file directory without `--merge`, Loctran processes `.pdf`, `.jpg`, `.jpeg`, `.png`, and `.txt` files separately in sorted filename order. If one file fails extraction, Loctran logs that filename, completes the remaining files, and exits with status code `1`.

## Compress or Convert from the CLI

Use `loctran convert` to compress PDFs or images, convert image scans to byte-budgeted PDFs, or merge multiple inputs into one compressed PDF:

```bash
# Compress a PDF or convert an image to a PDF under 1 MB
loctran convert scan.png --size 1MB --format pdf

# Convert multiple files separately (writes unpacked outputs + batch .zip)
loctran convert page1.jpg page2.jpg report.pdf --size 800KB --format pdf --output ./converted

# Merge multiple PDFs and images in order into one named PDF compressed under 2 MB
loctran convert slide1.png slide2.png annex.pdf --merge --size 2MB --name briefing_pack --output ./merged
```

## Where Outputs Are Saved

| Workflow | Default Destination | Generated Artifacts |
| --- | --- | --- |
| Web UI **Translator** (1 file) | `~/Documents/Loctran_Translations/<stem>/` | `<stem>.html` overlay report, `input_data.json`, and `images/slide_*` |
| Web UI **Translator** (2+ files, separate) | `~/Documents/Loctran_Translations/<base>_batch/` | Batch `index.html` linking to each file's `<stem>/<stem>.html` report |
| Web UI **Translator** (2+ files, merged) | `~/Documents/Loctran_Translations/<base>_merged/` | Unified `<base>_merged.html`, `input_data.json`, and `images/slide_1..K` |
| Web UI **Converter** | `~/Documents/Loctran_Conversions/` | `<stem>_compressed.<ext>` (or `<custom>.<ext>`), `<base>_converted_batch.zip` (2+ separate), `<base>_merged.pdf` (merged), or `<stem>_compressed_pages.zip` |
| CLI `loctran translate` | `./outputs/<stem>/` (or `<base>_merged/` with `--merge`, or `--name <custom>`) | `<name>.html` (unless `--extract-only`), `input_data.json`, and `images/slide_*` |
| CLI `loctran convert` | `./outputs/` beside the first input (or `--output <dir>/`) | `<stem>_compressed.<ext>`, `<base>_converted_batch.zip` (2+ separate), `<base>_merged.<ext>` (`--merge`), or `<custom>.<ext>` / `<custom>.zip` (`--name`) |

In multi-file jobs, `<base>` automatically collapses numbered series (for example `invoice_01.pdf` + `invoice_02.pdf` -> `invoice`) and falls back to `<first_stem>` otherwise. Existing files, folders, and `.zip` archives on disk are never overwritten: collisions increment sequentially to `_2`, `_3`, and so on. See the [Web UI Guide](web-ui.md) and [CLI Reference](cli.md) for full option details.
