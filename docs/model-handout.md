# Loctran Model Handout

Quick operational reference for pulling, sizing, and configuring Loctran Optical Character Recognition (OCR) and translation models with Ollama.

## 1. Baseline Setup

```bash
pip install loctran
ollama pull glm-ocr
ollama pull translategemma:4b
loctran doctor
loctran
```

The Web UI starts at `http://127.0.0.1:8000` by default.

## 2. Model Pairings

| Workload | OCR Model | Translation Model | Operational Notes |
| --- | --- | --- | --- |
| Default workstation | `glm-ocr` | `translategemma:4b` | Standard pairing (~5.5 GB combined disk usage). |
| Higher translation fidelity (16 GB+ RAM) | `glm-ocr` | `translategemma:12b` | Higher accuracy on technical documents with longer per-page runtime. |
| Complex tables and degraded scans | `glm-ocr` (Vision OCR active) | `translategemma:4b` | Enable Vision OCR selectively for pages where Tesseract misses layout structure. |

## 3. Hardware RAM Sizing

| System RAM | Recommended Translation Model | Expected Behavior |
| --- | --- | --- |
| 8 GB | `translategemma:4b` | Holds one model in memory at a time, so keep Vision OCR off. |
| 16 GB | `translategemma:4b` or `translategemma:12b` | Supports 4B with Vision OCR or 12B with standard Tesseract OCR. |
| 32 GB+ | `translategemma:12b` | Holds both `glm-ocr` and `translategemma:12b` in memory simultaneously. |

## 4. Operational Notes

1. Select a vision-capable Ollama checkpoint (such as `glm-ocr`) for OCR tasks, because text-only checkpoints reject image inputs.
2. Every checkpoint installed in `ollama list` appears in the Loctran model selectors automatically.
3. Set `LOCTRAN_NUM_CTX` (default `8192`) and `LOCTRAN_TRANSLATE_TIMEOUT` (default `120`) via environment variables when running long batches on slower hardware.
4. On scanned PDFs, page rasterization and OCR dominate wall-clock runtime relative to 4B translation.

## 5. Configuration File (`~/.loctran/config.toml`)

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

## 6. Daily Commands

```bash
# Launch the local Web UI
loctran

# Translate a single file from the terminal
loctran translate document.pdf --lang French --source-lang en

# Translate an entire folder of PDFs or images separately
loctran translate ./scans --lang English --output ./translated

# Merge multiple files into one named translated report
loctran translate cover.png report.pdf --lang English --merge --name full_report

# Compress or merge files to a target byte budget
loctran convert scan_01.jpg scan_02.jpg --merge --size 1.5MB --name scans_packet
```

## 7. Troubleshooting

- **No models listed**: Start the daemon with `ollama serve`, verify `ollama list`, and pull `glm-ocr` and `translategemma:4b`.
- **OCR model rejected**: Switch `--ocr-model` (or the Web UI Vision OCR selector) to a vision-capable model such as `glm-ocr`.
- **Tesseract missing**: Install `tesseract` and language packs (`brew install tesseract tesseract-lang` on macOS, or `sudo apt-get install -y tesseract-ocr tesseract-ocr-all` on Debian/Ubuntu), then re-run `loctran doctor`.
