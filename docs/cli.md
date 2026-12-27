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
| `--output PATH` | Path | `outputs/` beside first input | Destination directory for generated `<document_stem>/` (or `<base>_merged/`) output folders. Defaults to `<first_file_parent>/outputs` for file inputs or `<first_dir>/outputs` for a directory input. |
| `--name TEXT`, `-n TEXT` | String | Smart auto-stem | Custom base name for the output folder and HTML report (strips trailing output extensions if typed). When omitted on 2+ files, numbered sequences such as `page_01.pdf` + `page_02.pdf` collapse to `page_merged`, falling back to `<first_stem>_merged`. |
| `--batch-size INTEGER` | Integer | `config.toml` (`5`) | Maximum number of segments grouped into each translation chunk. Lower values (such as `2` or `3`) reduce prompt size on dense multi-column pages. |
| `--merge` | Flag | Off | Combines multiple resolved input files in argument order into a single `<base>_merged/` (or `<custom_name>/`) workspace and one continuous HTML Translation Report with incremental temporary-folder cleanup. |
| `--extract-only` | Flag | Off | Performs page rasterization and text extraction (`input_data.json` and page JPEGs) without running LLM translation. |
| `--force-ocr` | Flag | Off | Ignores embedded PDF digital text layers and forces OCR across every rasterized page. |
| `--use-ai-ocr` | Flag | Off | Routes page OCR through the Ollama vision model specified by `--ocr-model` instead of Tesseract. |

### Exit Codes and Output Layout

For each processed document `<stem>`, Loctran writes the following artifacts inside `<output_dir>/<stem>/`:

- `images/slide_1.jpg`, `images/slide_2.jpg`, ...: Rasterized page images (`scale=2` / 144 DPI on pure digital PDF pages, `scale=4` / 288 DPI on OCR pages, broken-`ToUnicode` digital pages, and pages containing uncovered embedded raster images).
- `input_data.json`: Extracted page dimensions, bounding boxes, font metrics, and OCR provenance.
- `<stem>.html`: Self-contained HTML overlay report showing all translated pages (omitted when `--extract-only` is set).

If `<output_dir>/<stem>/` already exists and is non-empty (or collides with an existing file), Loctran appends a sequential counter (`<stem>_2/`, `<stem>_3/`, ...) instead of overwriting earlier results.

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

# Merge multiple mixed-format inputs in order under a custom output name
loctran translate intro.pdf figure1.png notes.txt --lang English --merge --name project_dossier --output ./merged_out
```

## `loctran convert`

Compresses PDFs and images to maximum visual fidelity under a strict byte ceiling (`<= --size`, trying lossless passthrough, zero-reencode `/DCTDecode` JPEG-to-PDF, and lossless `/FlateDecode` RGB/Indexed PNG-to-PDF first, preserving vector pages with greedy lossless page promotion, 6-probe on-disk binary-searching `540..72 DPI` across a continuous two-band ladder of `4:4:4` `Q=68..100` and `4:2:0` `Q=25..86` with lossless `/FlateDecode` escalation, searching 24-bit true-color PNG scales before 8-bit palettes, and streaming one page at a time under `< 100 MB` `O(1)` page RAM), converts between `PDF`, `JPG`, and `PNG`, and optionally merges multiple inputs without Ghostscript.

```text
loctran convert [OPTIONS] INPUT_PATHS...
```

### Positional Arguments

- `INPUT_PATHS...`: One or more existing `.pdf`, `.jpg`, `.jpeg`, or `.png` file paths (or directories containing them). Plain-text `.txt` files are rejected with a non-zero exit status because Converter operates on visual page and image formats.

### Options

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `--size TEXT` | String | `1MB` | Strict upper byte ceiling (for example `500KB`, `1.5MB`, or `10MB`). Maximizes visual quality up to `--size` per file in default separate mode, or across the combined output file when `--merge` is passed. |
| `--format [pdf\|jpg\|png]` | Choice | `pdf` | Output format (case-insensitive). Multi-page PDFs exported to `jpg` or `png` produce `<stem>_compressed_pages.zip`. |
| `--merge` | Flag | Off | Imports all resolved PDFs and EXIF-upright images in argument order into one combined document (`<base>_merged.<ext>`, or `<custom_name>.<ext>` when `--name` is set) compressed toward `--size`. |
| `--name TEXT`, `-n TEXT` | String | Smart auto-stem | Custom base name for the saved output file or batch `.zip` archive (omits automatic `_compressed`, `_merged`, or `_converted_batch` suffixes when set). Numbered multi-file series (`invoice_01.pdf` + `invoice_02.pdf`) automatically default to `invoice_merged` or `invoice_converted_batch`. Existing files or archives on disk never overwrite and increment to `_2`, `_3`, and so on. |
| `--output PATH` | Path | `outputs/` beside first input | Destination directory for converted files and batch `.zip` archives. |

### Conversion Examples

```bash
# Compress a single PDF or convert an image scan into a PDF under 1 MB
loctran convert scan.jpg --size 1MB --format pdf

# Convert multiple files separately into a named batch archive (plus unpacked files)
loctran convert p1.png p2.png annex.pdf --size 750KB --format pdf --name submission_pack --output ./converted

# Merge numbered scans and PDFs in order into one named PDF compressed under 2 MB
loctran convert scan_01.png scan_02.png chapter.pdf --merge --size 2MB -n final_packet --output ./merged
```

## `loctran doctor` and `loctran-doctor`

Verifies the runtime environment and prints a status table covering five checks: Python interpreter version, `tesseract` binary path and installed language packs, Ollama socket reachability at `OLLAMA_HOST`, the configured `ocr_model`, and the configured `translation_model`.

```bash
loctran doctor
# Equivalent standalone console script:
loctran-doctor
```

Exits with code `0` when all checks succeed and code `1` with operating-system-specific installation hints when any check fails.
