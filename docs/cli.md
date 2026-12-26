# CLI Reference

Loctran installs two console entry points: `loctran` for launching the web server, translating documents, compressing or converting files, and running diagnostics, and `loctran-doctor` as a direct alias for `loctran doctor`.

## Root Command: `loctran`

Running `loctran` without a subcommand writes `~/.loctran/config.toml` if absent and launches `loctran serve --desktop --host 127.0.0.1`.

```text
loctran [--version] [--debug] [COMMAND] [ARGS]...
```

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `--version` | Flag | Off | Prints the installed `loctran` package version and exits. |
| `--debug` | Flag | Off | Sets `LOCTRAN_DEBUG=1`, elevates logger output to `DEBUG`, and prints full Python tracebacks on unhandled errors. |
| `--help` | Flag | Off | Displays command usage and exits. |

Place `--debug` before the subcommand name when diagnosing a specific operation:

```bash
loctran --debug translate paper.pdf --lang French
```

## `loctran serve`

Starts the local FastAPI and Uvicorn web server for the browser interface.

```text
loctran serve [OPTIONS]
```

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `--desktop / --no-desktop` | Boolean flag | `--desktop` | Sets `LOCTRAN_DESKTOP_MODE` (`1` or `0`). In desktop mode, the server shuts down 30 seconds after the last browser WebSocket disconnects. |
| `--no-browser` | Flag | Off | Prevents Loctran from opening the default system browser after `/health` responds. |
| `--host TEXT` | String | `127.0.0.1` | Network interface bound by Uvicorn. Keep `127.0.0.1` on local workstations, or pass `0.0.0.0` inside isolated containers. |
| `--port INTEGER` | Integer | `config.toml` (`8000`) | TCP port bound by Uvicorn. Overrides `server.port` in `config.toml` when provided. |

### Server Examples

```bash
# Default local desktop launch on http://127.0.0.1:8000
loctran serve

# Persistent headless service on custom port 9000
loctran serve --no-desktop --no-browser --port 9000
```

## `loctran translate`

Extracts text segments from one or more files or directories and translates them through Ollama into layout-preserving HTML overlay reports.

```text
loctran translate [OPTIONS] INPUT_PATH...
```

### Positional Arguments

- `INPUT_PATH...`: One or more existing file or directory paths. When a path points to a directory, Loctran scans its immediate children in sorted filename order and collects all files matching `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt`. If no supported files resolve across the supplied arguments, the command prints an error and exits with code `1`.

### Options

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `--lang TEXT` | String | `config.toml` (`English`) | Target translation language (display name or ISO 639-1 code, such as `French`, `German`, `Japanese`, or `es`). |
| `--source-lang TEXT` | String | `auto` | Source document language ISO code, display name, Tesseract pack code, or `+`-joined multi-pack code (such as `fr`, `zh-cn`, `hi+ta`, `hin+tam`, or `auto`). Single non-English codes pair automatically with `+eng` when `eng` is installed. |
| `--model TEXT` | String | `config.toml` (`translategemma:4b`) | Ollama model tag used for text translation. |
| `--ocr-model TEXT` | String | `config.toml` (`glm-ocr`) | Ollama vision model tag used when `--use-ai-ocr` is enabled. |
| `--output PATH` | Path | `outputs/` beside first input | Destination directory for generated `<document_stem>/` (or `<first_stem>_merged/`) output folders. Defaults to `<first_file_parent>/outputs` for file inputs or `<first_dir>/outputs` for a directory input. |
| `--batch-size INTEGER` | Integer | `config.toml` (`5`) | Maximum number of segments grouped into each translation chunk. Lower values (such as `2` or `3`) reduce prompt size on dense multi-column pages. |
| `--merge` | Flag | Off | Combines multiple resolved input files in argument order into a single `<first_stem>_merged/` workspace and one continuous `<first_stem>_merged.html` Translation Report. |
| `--extract-only` | Flag | Off | Performs page rasterization and text extraction (`input_data.json` and page JPEGs) without running LLM translation. |
| `--force-ocr` | Flag | Off | Ignores embedded PDF digital text layers and forces OCR across every rasterized page. |
| `--use-ai-ocr` | Flag | Off | Routes page OCR through the Ollama vision model specified by `--ocr-model` instead of Tesseract. |

### Exit Codes and Output Layout

For each processed document `<stem>`, Loctran writes the following artifacts inside `<output_dir>/<stem>/`:

- `images/slide_1.jpg`, `images/slide_2.jpg`, ...: Rasterized page images (`scale=2` / 144 DPI on pure digital PDF pages, `scale=4` / 288 DPI on OCR pages, broken-`ToUnicode` digital pages, and pages containing uncovered embedded raster images).
- `input_data.json`: Extracted page dimensions, bounding boxes, font metrics, and OCR provenance.
- `<stem>.html`: Self-contained HTML overlay report showing all translated pages (omitted when `--extract-only` is set).

If `<output_dir>/<stem>/` already exists and is not empty, Loctran appends a Unix timestamp to the folder name (`<stem>_<timestamp>/`) instead of overwriting earlier results.

`loctran translate` exits with `0` when every target file finishes and `1` if one or more files fail extraction or translation.

### Translation Examples

```bash
# Translate a French PDF into English using explicit source language pack
loctran translate rapport.pdf --lang English --source-lang fr

# Translate with the 12B TranslateGemma tier and smaller batch size
loctran translate thesis.pdf --lang Spanish --model translategemma:12b --batch-size 3

# Force Ollama vision OCR on a low-contrast scan, curved seal, or handwritten PDF
loctran translate archival_scan.pdf --lang English --force-ocr --use-ai-ocr --ocr-model glm-ocr

# Translate a scanned page combining two non-English scripts (Hindi + Tamil)
loctran translate dual_script_scan.pdf --lang English --source-lang hi+ta

# Batch-translate an entire directory of scans separately into a custom output folder
loctran translate ./scans --lang English --source-lang de --output ./scans_en

# Merge multiple mixed-format inputs in order into one continuous translated report
loctran translate intro.pdf figure1.png notes.txt --lang English --merge --output ./merged_out
```

## `loctran convert`

Compresses PDFs and images toward a target byte budget, converts between `PDF`, `JPG`, and `PNG`, and optionally merges multiple inputs into one document without Ghostscript.

```text
loctran convert [OPTIONS] INPUT_PATHS...
```

### Positional Arguments

- `INPUT_PATHS...`: One or more existing `.pdf`, `.jpg`, `.jpeg`, or `.png` file paths (or directories containing them). Plain-text `.txt` files are rejected with a non-zero exit status because Converter operates on visual page and image formats.

### Options

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `--size TEXT` | String | `1MB` | Target maximum byte budget (for example `500KB`, `1.5MB`, or `10MB`). Applies per file in default separate mode, or to the combined output file when `--merge` is passed. |
| `--format [pdf\|jpg\|png]` | Choice | `pdf` | Output format (case-insensitive). Multi-page PDFs exported to `jpg` or `png` produce `<stem>_compressed_pages.zip`. |
| `--merge` | Flag | Off | Imports all resolved PDFs and EXIF-upright images in argument order into one combined document (`<first_stem>_merged.<ext>`) compressed toward `--size`. |
| `--output PATH` | Path | `outputs/` beside first input | Destination directory for converted files and `<first_stem>_converted_batch.zip` archives. |

### Conversion Examples

```bash
# Compress a single PDF or convert an image scan into a PDF under 1 MB
loctran convert scan.jpg --size 1MB --format pdf

# Convert multiple files separately (saves unpacked files plus <first_stem>_converted_batch.zip)
loctran convert p1.png p2.png annex.pdf --size 750KB --format pdf --output ./converted

# Merge multiple PDFs and images in order into one compressed PDF under 2 MB
loctran convert cover.png chapter1.pdf chapter2.pdf --merge --size 2MB --output ./merged
```

## `loctran doctor` and `loctran-doctor`

Verifies the runtime environment and prints a status table covering five checks: Python interpreter version, `tesseract` binary path and installed language packs, Ollama socket reachability at `OLLAMA_HOST`, the configured `ocr_model`, and the configured `translation_model`.

```bash
loctran doctor
# Equivalent standalone console script:
loctran-doctor
```

Exits with code `0` when all checks succeed and code `1` with operating-system-specific installation hints when any check fails.
