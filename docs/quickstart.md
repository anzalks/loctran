# Quickstart

Once Tesseract, Ollama, `glm-ocr`, and `translategemma:4b` are installed, you can translate documents either through the local Web UI or from a terminal.

## Translate a PDF in the Web UI

Run `loctran` with no arguments to start the local FastAPI server on `http://127.0.0.1:8000` and open your default browser.

```bash
loctran
```

1. Select **Translator** on the landing screen.
2. Drop a `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt` file (up to 50 MB) onto the drop zone, or click to browse.
3. Choose the **Source Language** (`Auto-detect` or an explicit ISO language pack such as `French`) and the **Target Language** (for example, `English`).
4. Leave **Use Vision Model for OCR** off for digital PDFs and clean scans, or switch **Use Vision Model for OCR** on to route complex tables, curved seals, and low-contrast scans through `glm-ocr`.
5. Click **Start Translation** to watch the 4-stage pipeline progress bar, then click **View Report In Browser** (or **Show in Finder** on macOS / your system file manager) when the HTML overlay report finishes.

## Translate a Single File from the CLI

Pass a file path and `--lang` to `loctran translate` to run extraction and translation headlessly. By default, Loctran writes outputs to an `outputs/<document_stem>/` folder beside the input file.

```bash
loctran translate article.pdf --lang English --source-lang fr
```

When the pipeline completes, open `outputs/article/article.html` in any browser to inspect the layout-preserving translated pages alongside the extracted page images.

## Translate a Folder of Documents

Pass a directory path to `loctran translate` to process every `.pdf`, `.jpg`, `.jpeg`, `.png`, and `.txt` file directly inside that directory in sorted filename order. Use `--output` to collect all generated document folders into a dedicated destination directory.

```bash
loctran translate ./incoming_scans --lang German --source-lang en --output ./translated_scans
```

If extraction fails on one file in a multi-file folder, Loctran logs the failing filename, finishes the remaining files, and exits with status code `1`.

## Run OCR Extraction Without Translation

Add `--extract-only` when you want page rasterization and text segment extraction (`input_data.json` plus page JPEGs) without calling the translation model. Add `--use-ai-ocr` and `--ocr-model` to extract complex layouts with a local Ollama vision model instead of Tesseract.

```bash
loctran translate lab_notes.png --extract-only --use-ai-ocr --ocr-model glm-ocr --output ./extracted_notes
```
