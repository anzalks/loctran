# CLI Reference

Loctran installs two console entry points: `loctran` for launching the web server, translating documents, and running diagnostics, and `loctran-doctor` as a direct alias for `loctran doctor`.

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

Extracts text segments from a single file or a directory of files and translates them through Ollama into layout-preserving HTML overlay reports.

```text
loctran translate [OPTIONS] INPUT_PATH
```

### Positional Argument

- `INPUT_PATH`: Path to an existing input file or directory. When `INPUT_PATH` points to a directory, Loctran scans its immediate children in sorted filename order and processes all files matching `.pdf`, `.jpg`, `.jpeg`, `.png`, or `.txt`. If the directory contains zero supported files, the command prints an error and exits with code `1`.

### Options

| Option | Type | Default | Description |
| --- | --- | --- | --- |
| `--lang TEXT` | String | `config.toml` (`English`) | Target translation language (display name or ISO 639-1 code, such as `French`, `German`, `Japanese`, or `es`). |
| `--source-lang TEXT` | String | `auto` | Source document language ISO code, display name, Tesseract pack code, or `+`-joined multi-pack code (such as `fr`, `zh-cn`, `hi+ta`, `hin+tam`, or `auto`). Single non-English codes pair automatically with `+eng` when `eng` is installed. |
| `--model TEXT` | String | `config.toml` (`translategemma:4b`) | Ollama model tag used for text translation. |
| `--ocr-model TEXT` | String | `config.toml` (`glm-ocr`) | Ollama vision model tag used when `--use-ai-ocr` is enabled. |
| `--output PATH` | Path | `outputs/` beside the input | Destination directory for generated `<document_stem>/` output folders. Defaults to `<file_parent>/outputs` for a file input or `<input_dir>/outputs` for a directory input. |
| `--batch-size INTEGER` | Integer | `config.toml` (`5`) | Maximum number of segments grouped into each translation chunk. Lower values (such as `2` or `3`) reduce prompt size on dense multi-column pages. |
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

# Batch-translate an entire directory of scans into a custom output folder
loctran translate ./scans --lang English --source-lang de --output ./scans_en
```

## `loctran doctor` and `loctran-doctor`

Verifies the runtime environment and prints a status table covering five checks: Python interpreter version, `tesseract` binary path and installed language packs, Ollama socket reachability at `OLLAMA_HOST`, the configured `ocr_model`, and the configured `translation_model`.

```bash
loctran doctor
# Equivalent standalone console script:
loctran-doctor
```

Exits with code `0` when all checks succeed and code `1` with operating-system-specific installation hints when any check fails.
