# Quickstart

Once Tesseract, Ollama, `glm-ocr`, and `translategemma:4b` are installed, you can translate and convert documents either in the local Web UI or from a terminal.

## Translate a Document in the Web UI

Run `loctran` with no arguments to start the local server on `http://127.0.0.1:8000` and open your default browser:

```bash
loctran
```

1. Select **Translator** on the landing screen.
2. Drop a `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` file (up to 50 MB) onto the upload zone, or click to browse.
3. Choose **Source Language** (`Auto-detect` or an explicit ISO language pack such as `French`) and **Target Language** (for example, `English`).
4. Leave **Use Vision Model for OCR** off for digital PDFs and clean scans, or switch **Use Vision Model for OCR** on to route curved seals, dense tables, and low-contrast scans through `glm-ocr`.
5. Click **Start Translation** to follow the 4-stage progress strip, then click **View Report In Browser** (or **Show in Finder** / your system file manager) when processing completes.

## Compress or Convert a File in the Web UI

1. Select **Converter** on the landing screen (or switch to **Converter** in the top toolbar).
2. Upload a `.pdf`, `.jpg`, `.jpeg`, or `.png` file up to 50 MB.
3. Enter a target byte budget (`KB` or `MB`) and pick the output format (`PDF`, `JPG`, or `PNG`).
4. Click **Start Conversion** to download the compressed file (or a `<stem>_compressed_pages.zip` archive when exporting a multi-page PDF to images).

## Translate from the CLI

Pass a single file or a directory to `loctran translate` for headless execution:

```bash
# Translate a single French PDF into English
loctran translate article.pdf --lang English --source-lang fr

# Batch-translate all supported files in a directory
loctran translate ./scans --lang German --source-lang en --output ./scans_de

# Run OCR extraction only without LLM translation
loctran translate notes.png --extract-only --use-ai-ocr \
  --ocr-model glm-ocr --output ./extracted_notes
```

When translating a multi-file directory, Loctran processes `.pdf`, `.jpg`, `.jpeg`, `.png`, and `.txt` files in sorted filename order. If one file fails extraction, Loctran logs that filename, completes the remaining files, and exits with status code `1`.

## Where Outputs Are Saved

| Workflow | Default Destination | Generated Artifacts |
| --- | --- | --- |
| Web UI **Translator** | `~/Documents/Loctran_Translations/<stem>/` (or chosen folder) | `<stem>.html` overlay report, `input_data.json`, and `images/slide_*.jpg` |
| Web UI **Converter** | `~/Documents/Loctran_Conversions/` (or chosen folder) | `<stem>_compressed.<ext>` (or `<stem>_compressed_pages.zip` for multi-page PDF image exports) |
| CLI `loctran translate` | `./outputs/<stem>/` beside the input (or `--output <dir>/<stem>/`) | `<stem>.html` (unless `--extract-only`), `input_data.json`, and `images/slide_*.jpg` |

If a target `<stem>/` folder already exists and is non-empty, Loctran appends a Unix timestamp (`<stem>_<timestamp>/`) rather than overwriting prior results. See the [Web UI Guide](web-ui.md) and [CLI Reference](cli.md) for full option details.
