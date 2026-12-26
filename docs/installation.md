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

Download Ollama from [ollama.com/download](https://ollama.com/download) or install it with your package manager (`brew install --cask ollama` on macOS, or the official Linux install script). Once the `ollama` daemon is listening on `127.0.0.1:11434`, pull the default vision OCR and translation models:

```bash
ollama pull glm-ocr
ollama pull translategemma:4b
```

`glm-ocr` occupies roughly 2.2 GB on disk, and `translategemma:4b` occupies roughly 3.3 GB. Workstations with 16 GB or more of RAM can also pull `translategemma:12b` (~8.1 GB) for higher terminology consistency on dense technical manuscripts.

## 4. Verify Readiness with `loctran doctor`

Run `loctran doctor` (or `loctran-doctor`) to verify your Python version, Tesseract binary and installed language count, Ollama socket reachability, and model pull status:

```text
loctran-doctor v0.1.7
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

On first launch, Loctran writes `~/.loctran/config.toml` (or `$LOCTRAN_HOME/config.toml` when `LOCTRAN_HOME` is set) with default model tags, port `8000`, and a batch size of 5 segments. If the Web UI opens while Tesseract, Ollama, or a configured model is missing, an in-browser setup checklist offers one-click Ollama model pulls and exact package-manager install commands for your operating system.

Continue to [Quickstart](quickstart.md) to run your first translation or document conversion.
