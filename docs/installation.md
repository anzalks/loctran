# Installation & Diagnostics

Loctran runs on macOS, Linux, and Windows with Python 3.10 through 3.13. A complete local setup has three parts: the `loctran` Python package, the `tesseract` Optical Character Recognition (OCR) binary with language packs, and a local `ollama` daemon holding one vision OCR model and one text translation model.

## 1. Install the Python Package

Install Loctran from PyPI inside a virtual environment or user Python environment. The core wheel installs 10 permissive-licensed runtime dependencies on Python 3.11 through 3.13 (11 on Python 3.10 with `tomli`): `click`, `fastapi`, `langdetect`, `ollama`, `Pillow`, `pydantic`, `pypdfium2`, `pytesseract`, `python-multipart`, and `uvicorn` (without OpenCV, NumPy, Poppler, Ghostscript, or pdfplumber).

```bash
python -m pip install --upgrade pip
pip install loctran
```

To work from a local repository clone with test, screenshot, or documentation tooling, install the optional dependency groups from `pyproject.toml`:

```bash
git clone https://github.com/anzalks/loctran.git
cd loctran
pip install -e ".[test,docs]"
```

## 2. Install Tesseract OCR

Loctran invokes `tesseract` when processing scanned PDFs, JPG or PNG images, pages with embedded raster letterheads, or digital PDFs passed with `--force-ocr`. Installing additional language data packs lets Tesseract recognize non-English scripts during automatic or explicit language selection.

### macOS

Install Tesseract and all language packs via Homebrew. Loctran checks `PATH` first and also probes `/opt/homebrew/bin/tesseract` and `/usr/local/bin/tesseract`.

```bash
brew install tesseract tesseract-lang
```

### Linux

On Debian and Ubuntu, install `tesseract-ocr` together with `tesseract-ocr-all`:

```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-all
```

On Fedora or RHEL, install `tesseract` and the language packs required for your documents:

```bash
sudo dnf install -y tesseract tesseract-langpack-eng tesseract-langpack-fra tesseract-langpack-deu
```

### Windows

Install Tesseract with the [UB Mannheim Windows installer](https://github.com/UB-Mannheim/tesseract/wiki) or Chocolatey (`choco install tesseract`), selecting extra script and language packs during setup. Even when `tesseract.exe` is absent from `PATH`, Loctran probes three standard Windows locations automatically:

- `C:\Program Files\Tesseract-OCR\tesseract.exe`
- `C:\Program Files (x86)\Tesseract-OCR\tesseract.exe`
- `%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe`

## 3. Install Ollama and Default Models

Download Ollama from [ollama.com/download](https://ollama.com/download) or install it with your package manager (`brew install --cask ollama` on macOS, `apt`/`dnf`/`pacman` or the official Linux install script on Linux, and `winget install -e --id Ollama.Ollama` or `choco install ollama -y` on Windows). When `ollama` is not yet on `PATH` after installation, Loctran automatically probes `/opt/homebrew/bin/ollama`, `/usr/local/bin/ollama`, and `/Applications/Ollama.app/Contents/Resources/ollama` on macOS as well as `%LOCALAPPDATA%\Programs\Ollama\ollama.exe` on Windows. Once the `ollama` daemon is listening on `127.0.0.1:11434`, pull the default vision OCR and translation models in a terminal (or download them with live `MB / GB` and percentage progress from **Get Models** in the Web UI):

```bash
ollama pull glm-ocr
ollama pull translategemma:4b
```

`glm-ocr` occupies roughly 2.2 GB on disk, and `translategemma:4b` occupies roughly 3.3 GB. Workstations with 16 GB or more of RAM can also pull `translategemma:12b` (~8.1 GB) for higher terminology consistency on dense technical manuscripts.

## 4. Verify Readiness with `loctran doctor`

Run `loctran doctor` (or `loctran-doctor`) to verify your Python version, Tesseract binary and installed language count, Ollama socket reachability, and model pull status:

```text
loctran-doctor v0.1.8
─────────────────────────────────────
✓  Python           3.12.4
✓  Tesseract        5.3.4  (langs: eng fra deu jpn +47)
✓  Ollama           0.3.1  (running)
✓  glm-ocr          pulled (2.2 GB)
✓  translategemma:4b pulled (3.3 GB)
─────────────────────────────────────
All required dependencies satisfied.
```

The command exits with status `0` when all five checks pass and status `1` with platform-specific install commands when any component is missing.

## First-Run Configuration and Setup Wizard

On first launch, Loctran writes `~/.loctran/config.toml` (or `$LOCTRAN_HOME/config.toml` when `LOCTRAN_HOME` is set) with default model tags, port `8000`, and a batch size of 5 segments, and checks both the configured translation model and vision OCR model individually at startup so unrelated local Ollama models never mask missing defaults.

If Tesseract, Ollama, or a required model is missing when the Web UI opens, the System Setup modal launches automatically, and you can reopen it immediately at any time from the top toolbar **Setup** button (`#toolbar-setup-btn`, which displays an amber status dot whenever `/api/system-check` detects a missing dependency). From **Setup** (or from the inline Translator repair banner when a non-English source language is chosen on an English-only Tesseract setup), you can inspect or install **Tesseract OCR**, **extra Tesseract language packs** (`tesseract-langs` via `brew install tesseract-lang`, `apt-get install -y tesseract-ocr-all`, `dnf` language packs, or `pacman -S --noconfirm tesseract-data`), the **Ollama Runtime** (`brew`, Linux package managers or official install script, and Windows `winget` / `choco` with copyable manual fallback commands), and required models with live streaming `MB / GB` and percentage progress, or click **Manage & Download Models** to jump straight into the Translator model manager. Inside **Translator**, clicking **Get Models** opens an on-demand model downloader (`GET /api/model-catalog` and `POST /api/pull-model`) for curated RAM-aware presets (`translategemma:4b`, `translategemma:12b`, `glm-ocr:latest`) and custom Ollama tags.

::::{container} loctran-gallery

:::{container} loctran-shot-card
![System Setup modal opened from the Web UI toolbar](screenshots/setup_wizard.png)

**System Setup & Dependency Installer** Open **Setup** from the top toolbar on any screen to inspect or install Tesseract OCR, extra OCR language packs, the Ollama runtime, and default models, or jump directly to **Manage & Download Models**.
:::

:::{container} loctran-shot-card
![In-UI Download Local Models panel with live streaming progress](screenshots/model_downloader.png)

**On-Demand Streaming Model Downloader** Pull RAM-aware presets (`translategemma:4b`, `translategemma:12b` for 16 GB+ hosts, and `glm-ocr:latest`) or custom Ollama model tags with live `MB / GB` and percentage progress.
:::

::::

Continue to [Quickstart](quickstart.md) to run your first translation or document conversion.
