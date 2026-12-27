from __future__ import annotations

import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from loctran.model_policy import normalize_model_tag

# ---------------------------------------------------------------------------
# Low-level probe functions
# ---------------------------------------------------------------------------


def _find_tesseract_binary() -> str | None:
    """Locate the Tesseract executable on PATH or common OS install paths."""
    path = shutil.which("tesseract")
    if path:
        return path
    if sys.platform == "win32":
        candidates = (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            str(
                Path.home()
                / "AppData"
                / "Local"
                / "Programs"
                / "Tesseract-OCR"
                / "tesseract.exe"
            ),
        )
    else:
        candidates = ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract")
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None


def _find_ollama_binary() -> str | None:
    """Locate the Ollama executable on PATH or common OS install paths."""
    path = shutil.which("ollama")
    if path:
        return path
    candidates: tuple[str, ...] = ()
    if sys.platform == "darwin":
        candidates = (
            "/opt/homebrew/bin/ollama",
            "/usr/local/bin/ollama",
            "/Applications/Ollama.app/Contents/Resources/ollama",
        )
    elif sys.platform.startswith("linux"):
        candidates = ("/usr/local/bin/ollama", "/usr/bin/ollama")
    elif sys.platform == "win32":
        candidates = (
            str(
                Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"
            ),
        )
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None


def list_tesseract_langs() -> list[str]:
    """Return installed Tesseract language codes, or [] if unavailable."""
    path = _find_tesseract_binary()
    if not path:
        return []
    try:
        lang_out = subprocess.check_output(
            [path, "--list-langs"], stderr=subprocess.STDOUT, text=True
        )
        return [
            ln.strip()
            for ln in lang_out.splitlines()
            if ln.strip() and not ln.startswith("List")
        ]
    except Exception:
        return []


def _check_tesseract() -> tuple[bool, str]:
    """Return (ok, detail_string)."""
    path = _find_tesseract_binary()
    if not path:
        return (
            False,
            "Tesseract is not installed or not on PATH. Install it with: brew install tesseract tesseract-lang",
        )
    try:
        out = subprocess.check_output(
            [path, "--version"], stderr=subprocess.STDOUT, text=True
        )
        version = out.splitlines()[0].split()[-1] if out else "unknown"
        lang_out = subprocess.check_output(
            [path, "--list-langs"], stderr=subprocess.STDOUT, text=True
        )
        langs = [
            ln.strip()
            for ln in lang_out.splitlines()
            if ln.strip() and not ln.startswith("List")
        ]
        lang_str = " ".join(langs[:4])
        if len(langs) > 4:
            lang_str += f" +{len(langs) - 4}"
        return True, f"{version}  (langs: {lang_str})"
    except Exception:
        return True, "installed"


def _resolve_ollama_endpoint() -> tuple[str, int]:
    """Resolve (host, port) from OLLAMA_HOST or default to 127.0.0.1:11434."""
    raw = os.getenv("OLLAMA_HOST", "").strip()
    if not raw:
        return ("127.0.0.1", 11434)
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlparse(raw)
    host = parsed.hostname or "127.0.0.1"
    default_port = 443 if parsed.scheme == "https" else 11434
    try:
        port = parsed.port or default_port
    except ValueError:
        port = default_port
    return (host, port)


def _check_ollama() -> tuple[bool, str]:
    """Return (running, detail_string)."""
    host, port = _resolve_ollama_endpoint()
    try:
        with socket.create_connection((host, port), timeout=1.0):
            pass
    except OSError:
        target_hint = (
            f" ({host}:{port})" if (host, port) != ("127.0.0.1", 11434) else ""
        )
        return False, f"Ollama is not running{target_hint}. Start it with: ollama serve"
    try:
        ollama_bin = _find_ollama_binary() or "ollama"
        out = subprocess.check_output(
            [ollama_bin, "--version"], stderr=subprocess.DEVNULL, text=True
        )
        version = out.strip().split()[-1]
        return True, f"{version}  (running)"
    except Exception:
        if (host, port) != ("127.0.0.1", 11434):
            return True, f"running ({host}:{port})"
        return True, "running"


def _check_model(model_name: str) -> tuple[bool, str]:
    """Return (pulled, detail_string)."""
    try:
        import ollama  # type: ignore

        models_resp = ollama.list()
        models = (
            models_resp.get("models", [])
            if isinstance(models_resp, dict)
            else getattr(models_resp, "models", [])
        )
        target = normalize_model_tag(model_name)
        for m in models:
            if isinstance(m, dict):
                name = m.get("model", "") or m.get("name", "")
            else:
                name = getattr(m, "model", "") or getattr(m, "name", "")
            if not name:
                continue
            if normalize_model_tag(name) == target:
                size_bytes = (
                    m.get("size", 0) if isinstance(m, dict) else getattr(m, "size", 0)
                )
                size_gb = size_bytes / (1024**3)
                return True, f"pulled ({size_gb:.1f} GB)"
        return False, f"Model is not pulled. Run: ollama pull {model_name}"
    except Exception:
        return False, "Ollama is not reachable. Start it with: ollama serve"


def _os_install_hints() -> list[str]:
    system = platform.system().lower()
    if system == "darwin":
        return [
            "Install Tesseract: brew install tesseract tesseract-lang",
            "Install Ollama: brew install --cask ollama or download from https://ollama.com/download",
        ]
    if system == "linux":
        return [
            "Install Tesseract (Debian/Ubuntu): sudo apt-get install -y tesseract-ocr tesseract-ocr-all",
            "Install Ollama: curl -fsSL https://ollama.com/install.sh | sh",
        ]
    if system == "windows":
        return [
            "Install Tesseract and add it to PATH (e.g. via UB Mannheim installer)",
            "Install Ollama from https://ollama.com/download and start the Ollama service",
        ]
    return [
        "Install Tesseract and ensure 'tesseract' is available in PATH",
        "Install Ollama and ensure it is listening on localhost:11434",
    ]


# ---------------------------------------------------------------------------
# Doctor entry point
# ---------------------------------------------------------------------------


def run_doctor() -> int:
    import click

    from loctran import __version__
    from loctran.config import load_settings

    settings = load_settings()
    required_models = [settings.ocr_model, settings.translation_model]

    rule = click.style("─" * 56, dim=True)
    click.echo(f"\n{click.style('loctran-doctor', bold=True)} v{__version__}")
    click.echo(rule)

    def _emit_row(ok: bool, component: str, detail: str, warn: bool = False) -> None:
        sym = (
            click.style("✓", fg="green", bold=True)
            if ok
            else click.style("✗", fg="yellow" if warn else "red", bold=True)
        )
        label = click.style(f"{component:<20}", fg="cyan")
        click.echo(f"  {sym}  {label} {detail}")

    all_ok = True
    py = sys.version_info
    _emit_row(True, "Python", f"{py.major}.{py.minor}.{py.micro}")

    tess_ok, tess_ver = _check_tesseract()
    _emit_row(tess_ok, "Tesseract", tess_ver or "NOT FOUND")
    if not tess_ok:
        all_ok = False

    ollama_ok, ollama_ver = _check_ollama()
    _emit_row(ollama_ok, "Ollama", ollama_ver)
    if not ollama_ok:
        all_ok = False

    for model in required_models:
        m_ok, m_info = _check_model(model)
        _emit_row(m_ok, model, m_info, warn=True)
        if not m_ok:
            all_ok = False

    click.echo(rule)

    if all_ok:
        click.secho("All required dependencies satisfied.\n", fg="green")
        return 0

    click.secho("Some dependencies are missing.", fg="red")
    click.echo("\nSuggested fixes:")
    for hint in _os_install_hints():
        click.echo(f"  • {hint}")
    click.echo()
    return 1


if __name__ == "__main__":
    raise SystemExit(run_doctor())
