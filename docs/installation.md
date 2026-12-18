# Installation

Loctran runs on macOS, Linux, and Windows with Python 3.10 through 3.13. A standard installation requires three components: the `loctran` Python package, Tesseract OCR with language packs, and a local Ollama server holding at least one vision OCR model and one translation model.

## Install the Python Package

Install Loctran from PyPI inside a virtual environment or user Python environment. The core distribution pulls 10 runtime dependencies bundling the FastAPI web server, the command-line interface (CLI), pypdfium2 page rasterization and digital text extraction, pure-Pillow adaptive image preprocessing, pytesseract, and the Ollama Python client (without OpenCV, NumPy, Poppler, Ghostscript, or pdfplumber).

```bash
python -m pip install --upgrade pip
pip install loctran
```

To install from a local source checkout with test, screenshot, or documentation extras, specify the optional dependency groups defined in `pyproject.toml`.

```bash
git clone https://github.com/anzalks/loctran.git
cd loctran
pip install -e ".[test,docs]"
```

## Install Tesseract OCR

Loctran calls the `tesseract` binary when translating scanned PDFs, JPG or PNG images, or digital PDFs passed with `--force-ocr`. Installing the multi-language data packages allows Tesseract to recognize non-English scripts when a source language is selected or auto-detected.

### macOS

Install Tesseract and all language data packs with Homebrew. Loctran checks `PATH` first and also probes `/opt/homebrew/bin/tesseract` and `/usr/local/bin/tesseract`.

```bash
brew install tesseract tesseract-lang
```

### Linux

On Debian and Ubuntu distributions, install `tesseract-ocr` and `tesseract-ocr-all` via `apt-get`.

```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-all
```

On Fedora or RHEL distributions, install `tesseract` together with the language packs required for your documents.

```bash
sudo dnf install -y tesseract tesseract-langpack-eng tesseract-langpack-fra tesseract-langpack-deu
```

### Windows

Install Tesseract using the [UB Mannheim Windows installer](https://github.com/UB-Mannheim/tesseract/wiki) or Chocolatey (`choco install tesseract`), selecting additional script and language packs during setup. Even if `tesseract.exe` is not added to `PATH`, Loctran probes three standard Windows install locations automatically:

- `C:\Program Files\Tesseract-OCR\tesseract.exe`
- `C:\Program Files (x86)\Tesseract-OCR\tesseract.exe`
- `%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe`

## Install Ollama and Default Models

Download Ollama from [ollama.com/download](https://ollama.com/download) or install it through your system package manager (`brew install --cask ollama` on macOS, or the official Linux install script). Once the `ollama` daemon is running on `127.0.0.1:11434`, pull the default vision OCR and translation models.

```bash
ollama pull glm-ocr
ollama pull translategemma:4b
```

The `glm-ocr` checkpoint occupies roughly 2.2 GB on disk, and `translategemma:4b` occupies roughly 3.3 GB. Machines with 16 GB or more of system RAM can also pull `translategemma:12b` for higher translation accuracy on dense technical prose.

## Verify Setup with `loctran doctor`

Run `loctran doctor` (or the standalone `loctran-doctor` console script) to check Python version, Tesseract binary availability and installed language count, Ollama socket reachability, and model pull status.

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

The command exits with code `0` when every dependency is present and code `1` with platform-specific remediation commands when any component is missing.

## First-Run Configuration and Setup Wizard

On first invocation, Loctran creates `~/.loctran/config.toml` (or `$LOCTRAN_HOME/config.toml` when `LOCTRAN_HOME` is set) populated with default model tags, server port `8000`, and a batch size of 5 segments. When the Web UI opens and detects that Tesseract, Ollama, or a configured model is missing, it displays an in-browser setup checklist that can pull missing Ollama models directly or display the exact package-manager command required for your operating system.
