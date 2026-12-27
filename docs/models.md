# Models, OCR & Configuration

Loctran pairs adaptive page extraction with two distinct local Ollama roles: a vision model for complex visual OCR and a dedicated text model for translation. Separating those roles lowers peak RAM usage and avoids layout drift during multi-paragraph translation.

## Page Extraction and OCR Routing

Loctran chooses the fastest extraction path that preserves character accuracy on each page and upgrades automatically when font encodings or embedded images require OCR:

- **Clean digital PDFs (`144 DPI`)**: Pages with intact embedded text extract exact character coordinates and font sizes through `pypdfium2` (`get_textpage()`) while rendering the visual background at `scale=2` (`144 DPI`).
- **Broken `/ToUnicode` fallback (`288 DPI`)**: When a PDF font carries corrupted `/ToUnicode` tables (`\ufffd` replacement glyphs, `(cid:...)` tokens, Private Use Area ligatures inside words, visual-order Indic combining vowel signs, or intra-word ASCII glyph collisions), Loctran discards the broken digital text layer and runs `288 DPI` (`scale=4`) OCR across the page.
- **Hybrid digital text and embedded images (`288 DPI`)**: When a page combines clean digital body text with uncovered raster banners, letterheads, figures, or vector-outlined logos, Loctran upgrades rendering to `288 DPI`, masks the digital text regions to prevent duplicate reads, and merges supplemental OCR segments from the visual regions.
- **Light and dark backgrounds**: Pages with dark surfaces (median luminance below `110`) are inverted to dark-ink-on-light-paper prior to Tesseract OCR, Orientation and Script Detection (OSD), adaptive thresholding, and dropped-word gap recovery.
- **Bilingual and multi-script language packs**: In `auto` mode, Loctran masks high-confidence Latin words during OSD probing so bilingual pages detect the non-Latin script and pair `<script>+eng` (`hin+eng`, `jpn+eng`, `ara+eng`) automatically when `eng` is installed. Because Tesseract recognizes only scripts whose `.traineddata` packs exist locally, install `tesseract-lang` (macOS) or `tesseract-ocr-all` (Debian/Ubuntu). When one scanned page combines two non-English scripts without Latin text (such as Hindi and Tamil), pass an explicit `+`-joined pack code on the CLI (`--source-lang hi+ta` or `--source-lang hin+tam`) or enable Vision OCR.
- **When to enable Vision OCR**: Standard Tesseract horizontal line segmentation skips circular seals, curved stamps, decorative calligraphy, dense borderless tables, and handwriting. Switch on **Use Vision Model for OCR** in the Web UI (or pass `--use-ai-ocr --ocr-model glm-ocr` on the CLI) for documents containing those elements.

## Model Selection and Hardware RAM Sizing

Any checkpoint listed by `ollama list` appears automatically in Loctran, filtered by role in the Web UI.

| Workload | OCR Model (`ocr_model`) | Translation Model (`translation_model`) | Disk Size | Operational Notes |
| --- | --- | --- | --- | --- |
| Default workstation | `glm-ocr` | `translategemma:4b` | ~2.2 GB + ~3.3 GB | Uses PDFium digital extraction or Tesseract hOCR by default and loads `glm-ocr` only when Vision OCR is enabled |
| Technical manuscripts | `glm-ocr` | `translategemma:12b` | ~2.2 GB + ~8.1 GB | Improves domain terminology consistency at higher per-page latency |
| Seals, tables & noisy scans | `glm-ocr` (Vision OCR active) | `translategemma:4b` | ~2.2 GB + ~3.3 GB | Extracts visual text via `glm-ocr` before translating segments with `translategemma:4b` |

At startup, `loctran.model_policy` queries installed RAM via standard-library OS calls (`os.sysconf` on POSIX and `ctypes` `GlobalMemoryStatusEx` on Windows), verifies both the configured translation model and vision OCR model individually so unrelated installed Ollama checkpoints do not mask missing defaults, and logs a warning if a chosen model exceeds available memory (~`0.7 GiB` per billion parameters):

| System RAM | Recommended `translation_model` | Recommended `batch_size` | Guidance |
| --- | --- | --- | --- |
| 8 GB | `translategemma:4b` | `3` to `5` | Leave Vision OCR off unless Tesseract fails on a scan so only one Ollama model stays resident in memory |
| 16 GB | `translategemma:4b` or `translategemma:12b` | `5` | Supports concurrent Vision OCR + 4B translation, or 12B translation with Tesseract OCR |
| 32 GB+ | `translategemma:12b` | `5` to `8` | Holds `glm-ocr` and `translategemma:12b` in memory simultaneously without swap pressure |

### In-UI On-Demand Model Downloader

In the Web UI **Translator** workspace, clicking **Get Models** toggles the inline **Download Local Models** panel (`GET /api/model-catalog` and `POST /api/pull-model`) so you can pull models without leaving the browser:

- **Curated RAM-aware presets**: Lists `translategemma:4b` (~3.3 GB, translation, recommended under 16 GB RAM), `translategemma:12b` (~8.1 GB, translation, recommended on 16 GB+ RAM hosts), and `glm-ocr:latest` (~2.2 GB, vision OCR, recommended across all RAM tiers) with `Installed` and `Recommended` status badges.
- **Custom Ollama model tags**: Accepts any checkpoint tag from the Ollama registry (such as `qwen2.5:7b` or `mistral:7b`) for one-click background pulling.
- **Live streaming progress**: Polls `GET /api/pull-status/<model>` to report live `MB / GB` byte totals and percentage progress (`0%` to `100%`), then refreshes the model dropdowns and selects the newly pulled model automatically.

### Prompt Routing by Model Family

- **TranslateGemma (`translategemma:*`)**: Uses Google's single-turn prompt template `{SOURCE_LANG} ({SOURCE_CODE}) to {TARGET_LANG} ({TARGET_CODE})` followed by two blank lines before each passage, inferring source script and language per paragraph group so multi-script pages avoid JSON parse retries.
- **General Chat Models (`qwen`, `llama`, `mistral`, `deepseek`, `phi`, `gemma2`, `gemma3`)**: Batches up to `batch_size` numbered segments per JSON request, verifies every expected ID returns a non-empty string, and repairs dropped IDs individually.

## Persistent Configuration (`config.toml`)

Loctran stores user defaults in `~/.loctran/config.toml` (or `$LOCTRAN_HOME/config.toml` when `LOCTRAN_HOME` is set), creating the file automatically on first launch:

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

| Key | Type | Default | Description |
| --- | --- | --- | --- |
| `models.ocr_model` | String | `"glm-ocr"` | Default Ollama vision model for `--use-ai-ocr`, the Web UI Vision OCR selector, and `loctran doctor` |
| `models.translation_model` | String | `"translategemma:4b"` | Default Ollama translation model for `loctran translate`, the Web UI, and `loctran doctor` |
| `models.default_lang` | String | `"English"` | Default target language when `--lang` is omitted on the CLI |
| `server.port` | Integer | `8000` | Default TCP port for `loctran serve` when `--port` is omitted |
| `server.batch_size` | Integer | `5` | Default maximum segments grouped into each chat-model translation batch |
| `server.auto_open_browser` | Boolean | `true` | Opens the default browser on `loctran serve` unless `--no-browser` is passed |

Legacy `[translate]` sections from pre-0.1.3 configurations (`default_model`, `default_lang`, `batch_size`) remain supported as automatic fallbacks.

## Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `LOCTRAN_HOME` | `~/.loctran` | Runtime directory storing `config.toml`, `jobs.db`, `uploads/`, and `outputs/` |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama daemon URL or `host:port` (for example, `http://host.docker.internal:11434` in Docker) |
| `LOCTRAN_OLLAMA_TIMEOUT` | `120` | Request timeout in seconds for Ollama vision OCR calls |
| `LOCTRAN_TRANSLATE_TIMEOUT` | `120` | Request timeout in seconds for Ollama translation calls (raise to `240`–`300` for 12B+ models on CPU) |
| `LOCTRAN_NUM_CTX` | `8192` | Token context window (`num_ctx`) passed to Ollama translation calls with `temperature = 0` |
| `LOCTRAN_TRANSLATE_WORKERS` | `2` | Concurrent worker threads used for single-turn `translategemma` passage requests |
| `LOCTRAN_DEBUG` | `0` | Elevates logging to `DEBUG` and prints full tracebacks when set to `1` |
| `LOCTRAN_DESKTOP_MODE` | Set by CLI | Enables (`1`) or disables (`0`) WebSocket heartbeat auto-shutdown under external ASGI servers |

## Third-Party Model Licenses

Loctran is dual-licensed under `AGPL-3.0-or-later` and a commercial license (see [THIRD_PARTY_NOTICES.md](https://github.com/anzalks/loctran/blob/main/THIRD_PARTY_NOTICES.md) for the complete dependency and runtime license inventory), while Ollama model checkpoints carry separate upstream terms:

- **GLM-OCR** (`glm-ocr`): Model weights use the MIT License and accompanying code uses Apache-2.0.
- **TranslateGemma** (`translategemma:4b`, `translategemma:12b`): Distributed by Google under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms) and the Gemma Prohibited Use Policy. Commercial use is permitted, and redistributors of model weights must include the Gemma Terms of Use.
