# Models & Configuration

Loctran separates Optical Character Recognition (OCR) from text translation across two local Ollama models. Keeping a dedicated vision model for difficult page layouts and a dedicated text model for translation lowers peak memory consumption and prevents general vision models from drifting during multi-paragraph translation.

## Recommended Model Pairings

Any model listed by `ollama list` appears in Loctran automatically, filtered by role in the Web UI. The table below lists the tested pairings across common workstation profiles.

| Workload | OCR Model (`ocr_model`) | Translation Model (`translation_model`) | Disk Footprint | Behavior |
| --- | --- | --- | --- | --- |
| Default workstation | `glm-ocr` | `translategemma:4b` | ~2.2 GB + ~3.3 GB | Uses pypdfium2 digital extraction or Tesseract hOCR by default and loads `glm-ocr` only when Vision OCR is enabled. |
| Higher translation fidelity | `glm-ocr` | `translategemma:12b` | ~2.2 GB + ~8.1 GB | Improves terminology consistency on technical manuscripts at higher latency per page. |
| Dense tables and low-contrast scans | `glm-ocr` (Vision OCR active) | `translategemma:4b` | ~2.2 GB + ~3.3 GB | Extracts full-page or regional text via `glm-ocr` before passing segments to `translategemma:4b`. |

### Prompt Routing by Model Family

Loctran adapts its translation request strategy to the selected model tag:

- **TranslateGemma (`translategemma:*`)**: TranslateGemma checkpoints are fine-tuned on a single-user-turn prompt structure specifying `{SOURCE_LANG} ({SOURCE_CODE}) to {TARGET_LANG} ({TARGET_CODE})` followed by two blank lines before the passage. Loctran infers the source script and language per paragraph group and sends each passage through that template with automatic retry, avoiding JSON formatting failures.
- **General Chat Models (`qwen`, `llama`, `mistral`, `deepseek`, `phi`, `gemma2`, `gemma3`)**: Loctran sends up to `batch_size` numbered segments per JSON prompt, validates that all expected segment IDs return non-empty translations, and repairs any dropped IDs individually.

## OCR Routing, Multi-Script Pages, and Vision OCR Boundaries

Loctran selects the fastest extraction path that preserves character fidelity on each page and falls back automatically when embedded PDF fonts or raster regions require OCR:

- **Digital PDFs and broken `ToUnicode` fallback**: Clean digital pages extract character boxes directly through `pypdfium2` at 144 DPI (`scale=2`). When a PDF font contains broken `/ToUnicode` mappings (such as `\ufffd` replacement glyphs, `(cid:...)` tokens, Private Use Area ligatures inside words, visual-order Indic combining vowel signs, or intra-word ASCII glyph collisions), Loctran discards the corrupted digital text layer and runs 288 DPI (`scale=4`) OCR across the page.
- **Mixed digital text and embedded raster images**: When a page combines clean digital paragraphs with embedded raster figures, banners, screenshots, or stamps (`FPDF_PAGEOBJ_IMAGE` covering at least `1.5%` of page area with under `15%` digital word overlap), Loctran rasterizes at 288 DPI, keeps the exact vector digital segments, and merges non-overlapping OCR segments from the image regions.
- **Light and dark backgrounds**: Scanned pages with dark backgrounds (median luminance below `110`) are inverted to dark-ink-on-light-background before Tesseract OCR, Orientation and Script Detection (OSD), adaptive thresholding, and dropped-word gap recovery. Rendered HTML overlays sample the original dark surface RGB and set foreground text to `#fff` without flashing white on hover.
- **Tesseract language packs and multi-script combinations**: In `auto` mode, Loctran masks high-confidence Latin text during OSD probing so interleaved bilingual pages detect the non-Latin script and pair `<script>+eng` (`hin+eng`, `jpn+eng`, `ara+eng`) whenever `eng` is installed. Auto-OSD selects one primary non-Latin script per page, and Tesseract can only recognize scripts whose `.traineddata` packs are installed locally (`brew install tesseract-lang` on macOS, `apt-get install tesseract-ocr-all` on Debian/Ubuntu, or `--build-arg TESSERACT_LANGS="tesseract-ocr-all"` in Docker). When a scanned page mixes two different non-Latin scripts without English (for example, Hindi and Tamil on the same scan), pass an explicit `+`-combined code such as `--source-lang hi+ta` (or `--source-lang hin+tam`) on the CLI, or enable Vision OCR.
- **Curved seals, stylized lettering, and handwriting**: Standard Tesseract horizontal line segmentation skips circular university seals, curved stamps, decorative calligraphy, dense borderless tables, and handwritten notes. Enable **Vision OCR** in the Web UI (or pass `--use-ai-ocr --ocr-model glm-ocr` on the CLI) when documents contain these visual elements.

## Hardware RAM Sizing

During startup, `loctran.model_policy` estimates system memory through standard-library OS calls (`os.sysconf` on POSIX and `ctypes` `GlobalMemoryStatusEx` on Windows) and warns when a selected model tag exceeds installed RAM using an approximation of `0.7 GiB` per billion parameters.

| Installed RAM | Recommended `translation_model` | Recommended `batch_size` | Operational Guidance |
| --- | --- | --- | --- |
| 8 GB | `translategemma:4b` | `3` to `5` | Keep Vision OCR off unless Tesseract fails on a scanned page so only one Ollama model stays resident in memory. |
| 16 GB | `translategemma:4b` or `translategemma:12b` | `5` | Supports concurrent Vision OCR and 4B translation, or 12B translation with standard Tesseract OCR. |
| 32 GB+ | `translategemma:12b` | `5` to `8` | Accommodates `glm-ocr` and `translategemma:12b` simultaneously without swap pressure. |

Pull the required checkpoints before running offline jobs:

```bash
ollama pull glm-ocr
ollama pull translategemma:4b
# Optional 12B tier for 16 GB+ machines:
ollama pull translategemma:12b
```

## Configuration File (`config.toml`)

Loctran stores persistent user defaults in `~/.loctran/config.toml` (or `$LOCTRAN_HOME/config.toml` when `LOCTRAN_HOME` is defined). If the file does not exist when `loctran` starts, `write_defaults()` creates it with the values below.

```toml
[models]
ocr_model = "glm-ocr"
translation_model = "translategemma:4b"
default_lang = "English"

[server]
port = 8000
batch_size = 5
auto_open_browser = true
```

| Section & Key | Type | Default | Description |
| --- | --- | --- | --- |
| `models.ocr_model` | String | `"glm-ocr"` | Default Ollama vision model used by `--use-ai-ocr`, the Web UI Vision OCR selector, and `loctran doctor`. |
| `models.translation_model` | String | `"translategemma:4b"` | Default Ollama translation model used by `loctran translate`, the Web UI, and `loctran doctor`. |
| `models.default_lang` | String | `"English"` | Default target language when `--lang` is omitted on the CLI. |
| `server.port` | Integer | `8000` | Default TCP port for `loctran serve` when `--port` is not supplied. |
| `server.batch_size` | Integer | `5` | Default maximum segments per translation batch. |
| `server.auto_open_browser` | Boolean | `true` | Opens the system web browser automatically on `loctran serve` unless `--no-browser` is passed. |

Legacy `[translate]` sections from pre-0.1.3 configurations (`default_model`, `default_lang`, `batch_size`) remain readable as automatic fallbacks when the corresponding `[models]` or `[server]` keys are absent.

## Environment Variables

Environment variables override runtime paths, remote Ollama endpoints, and request timeouts without editing `config.toml`.

| Variable | Default | Description |
| --- | --- | --- |
| `LOCTRAN_HOME` | `~/.loctran` | Base runtime directory containing `config.toml`, `jobs.db`, `uploads/`, and `outputs/`. Useful for isolating test runs, containers, or shared workstations. |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | HTTP or HTTPS endpoint of the Ollama server. Accepts `host:port` or a full URL (such as `http://host.docker.internal:11434`). |
| `LOCTRAN_OLLAMA_TIMEOUT` | `120` | Per-request timeout in seconds for Ollama vision OCR calls in `loctran.extract`. |
| `LOCTRAN_TRANSLATE_TIMEOUT` | `120` | Per-request timeout in seconds for Ollama translation calls in `loctran.translate`. Increase to `240` or `300` when running 12B+ models on CPU-only hosts. |
| `LOCTRAN_NUM_CTX` | `8192` | Token context window (`num_ctx`) passed to Ollama during translation calls alongside `temperature = 0`. |
| `LOCTRAN_TRANSLATE_WORKERS` | `2` | Maximum concurrent worker threads used when translating `translategemma` chunks via single-turn requests. |
| `LOCTRAN_DEBUG` | Unset (`0`) | When set to `1`, enables `DEBUG`-level logging and full exception tracebacks. |
| `LOCTRAN_DESKTOP_MODE` | Set by CLI | Controls WebSocket heartbeat auto-shutdown (`1` active, `0` disabled) when embedding or running the FastAPI app under an external ASGI runner. |

## Third-Party Model Licenses

Loctran itself is dual-licensed under AGPL-3.0-or-later and a commercial license, while model checkpoints downloaded through Ollama carry upstream terms:

- **GLM-OCR** (`glm-ocr`): Model weights use the MIT License and accompanying code uses Apache-2.0.
- **TranslateGemma** (`translategemma:4b`, `translategemma:12b`): Distributed by Google under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms) and the Gemma Prohibited Use Policy. Commercial use is permitted, and downstream redistributors of the model weights must include the Gemma Terms of Use.
