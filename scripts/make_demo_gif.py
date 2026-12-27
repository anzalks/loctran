#!/usr/bin/env python3
# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Generate an animated 960x720 Retina-downsampled GIF demo of Loctran.

The script:
  1. Generates two synthetic French PDF pages in an isolated temp directory
     (loctran_guide_01.pdf and loctran_guide_02.pdf — zero PII)
  2. Starts a local Loctran server with an isolated temporary LOCTRAN_HOME
     and deterministic in-process mock Ollama server
  3. Drives a 2x Retina 1200x900 (4:3) Chromium viewport through the full
     modern workflow:
       Landing -> Multi-File Queue (+ Add files) -> One-Click Merge Toggle
       & Custom Output Name -> Live 4-Stage Pipeline -> Merged 2-Slide
       Side-by-Side Spatial Layout Report
  4. Downsamples 2400x1800 frames to 960x720 with Lanczos resampling,
     coalesces static holds, quantizes with undithered 256-color FASTOCTREE,
     and saves demo/loctran_demo.gif (< 1.5 MB).

Usage:
    python scripts/make_demo_gif.py [--host 127.0.0.1] [--port 8799] [--gif PATH]
    python scripts/make_demo_gif.py --no-server
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

DEMO_DIR = Path(__file__).resolve().parent.parent / "demo"
GIF_WIDTH = 960
GIF_HEIGHT = 720
VIEWPORT_WIDTH = 1200
VIEWPORT_HEIGHT = 900

# ── Synthetic 2-page French handbook series (100% synthetic, zero PII) ────────

_PAGE_1_SECTIONS: tuple[tuple[str, str], ...] = (
    (
        "",
        "Loctran traduit et compresse vos documents PDF et images directement sur "
        "votre machine, sans connexion internet ni clé API externe. Vos fichiers "
        "sensibles restent strictement confidentiels grâce aux modèles locaux Ollama "
        "exécutés intégralement sur votre matériel.",
    ),
    (
        "1. Confidentialité Totale en Boucle Locale",
        "Le serveur web écoute exclusivement sur 127.0.0.1 et communique uniquement "
        "avec le moteur Ollama local. Aucune télémétrie, police distante ni requête "
        "réseau externe n'est émise pendant l'extraction ou la traduction.",
    ),
    (
        "2. Reconnaissance Optique Double Passe",
        "Tesseract combine l'analyse vectorielle PDFium et une passe hOCR adaptative "
        "pour capturer chaque paragraphe avec précision, même sur des pages sombres, "
        "bilingues ou comportant des en-têtes illustrés.",
    ),
    (
        "3. Superposition Spatiale Haute Fidélité",
        "Chaque bloc traduit est positionné aux coordonnées exactes du texte source "
        "en échantillonnant la couleur du fond afin de préserver la hiérarchie "
        "visuelle, les marges et la typographie d'origine.",
    ),
)

_PAGE_2_SECTIONS: tuple[tuple[str, str], ...] = (
    (
        "4. File d'Attente et Fusion en Un Clic",
        "Ajoutez jusqu'à cinquante documents PDF ou images dans la file d'attente, "
        "réordonnez-les librement, puis traduisez-les séparément ou fusionnez-les "
        "en un seul rapport HTML continu.",
    ),
    (
        "5. Nom de Sortie sans Écrasement",
        "Loctran détecte automatiquement les séries numérotées et propose un nom de "
        "sortie adapté avec aperçu de l'extension. Les fichiers existants sur le "
        "disque ne sont jamais écrasés.",
    ),
    (
        "6. Compression PDF à Budget Garanti",
        "Le convertisseur ajuste la qualité par recherche binaire pour respecter votre "
        "plafond en kilo-octets ou méga-octets tout en traitant chaque page avec une "
        "empreinte mémoire constante.",
    ),
    (
        "7. Assistant Système et Catalogue de Modèles",
        "Ouvrez le panneau Setup ou Get Models depuis la barre d'outils pour vérifier "
        "Tesseract, installer les packs de langues et télécharger les modèles locaux "
        "avec suivi en direct en méga-octets et en pourcentage.",
    ),
)

# ── DOM-API SVG cursor overlay (zero innerHTML) ───────────────────────────────

_CURSOR_JS = """
(function() {
    if (document.getElementById('_demo_cursor')) return;
    var ns = 'http://www.w3.org/2000/svg';
    var el = document.createElement('div');
    el.id = '_demo_cursor';
    el.style.cssText = [
        'position:fixed', 'top:0', 'left:0',
        'pointer-events:none',
        'z-index:2147483647',
        'will-change:transform',
        'transform:translate(0px,0px)'
    ].join(';');
    var svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('width', '22');
    svg.setAttribute('height', '22');
    svg.setAttribute('viewBox', '0 0 22 22');
    var path = document.createElementNS(ns, 'path');
    path.setAttribute('d', 'M3 0 L3 18 L7 14 L11 22 L14 21 L10 13 L16 13 Z');
    path.setAttribute('fill', '#14111A');
    path.setAttribute('stroke', '#FFFFFF');
    path.setAttribute('stroke-width', '1.4');
    path.setAttribute('stroke-linejoin', 'round');
    svg.appendChild(path);
    el.appendChild(svg);
    document.body.appendChild(el);
    window._moveCursor = function(x, y) {
        el.style.transform = 'translate(' + x + 'px,' + y + 'px)';
    };
})();
"""


def _load_demo_fonts() -> tuple[Any, Any, Any, Any]:
    """Load Unicode-capable TrueType fonts across macOS, Linux, and Windows."""
    from PIL import ImageFont

    bold_candidates = (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
        "DejaVuSans-Bold.ttf",
    )
    reg_candidates = (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
        "DejaVuSans.ttf",
    )

    def _pick(paths: tuple[str, ...], size: int) -> Any:
        for p in paths:
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
        return ImageFont.load_default(size)

    return (
        _pick(bold_candidates, 80),
        _pick(reg_candidates, 46),
        _pick(bold_candidates, 50),
        _pick(reg_candidates, 44),
    )


def _wrap_demo_lines(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for word in words[1:]:
        candidate = f"{cur} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            cur = candidate
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


def _render_handbook_pdf(
    output_path: Path,
    title: str,
    subtitle: str,
    sections: tuple[tuple[str, str], ...],
) -> None:
    """Render a clean A4 300-DPI French document page with balanced vertical density."""
    from PIL import Image, ImageDraw

    width, height = 2480, 3508
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    title_font, subtitle_font, heading_font, body_font = _load_demo_fonts()

    margin_x = 195
    max_text_w = width - (2 * margin_x)
    y = 200
    draw.text((margin_x, y), title, fill="#14111A", font=title_font)
    y += 108
    draw.text((margin_x, y), subtitle, fill="#585266", font=subtitle_font)
    y += 84
    draw.line((margin_x, y, width - margin_x, y), fill="#DDD7E8", width=4)
    y += 96

    for heading, body in sections:
        if heading:
            draw.text((margin_x, y), heading, fill="#14111A", font=heading_font)
            y += 84
        for line in _wrap_demo_lines(draw, body, body_font, max_text_w):
            draw.text((margin_x, y), line, fill="#221E2B", font=body_font)
            y += 70
        y += 130

    img.save(str(output_path), "PDF", resolution=300.0)


def generate_french_pdf(output_path: Path) -> None:
    """Generate a single-page synthetic French PDF about Loctran."""
    _render_handbook_pdf(
        output_path,
        "Loctran",
        "Atelier Local de Traduction et Compression PDF",
        _PAGE_1_SECTIONS,
    )


def generate_demo_pdf_pair(directory: Path) -> tuple[Path, Path]:
    """Generate a 2-file numbered French PDF series inside *directory*."""
    directory.mkdir(parents=True, exist_ok=True)
    pdf_1 = directory / "loctran_guide_01.pdf"
    pdf_2 = directory / "loctran_guide_02.pdf"
    _render_handbook_pdf(
        pdf_1,
        "Loctran",
        "Atelier Local de Traduction et Compression PDF",
        _PAGE_1_SECTIONS,
    )
    _render_handbook_pdf(
        pdf_2,
        "Traitement par Lots et Fusion",
        "Flux Documentaire Multi-Fichiers et Nommage Intelligent",
        _PAGE_2_SECTIONS,
    )
    return pdf_1, pdf_2


# ── Deterministic French -> English mock translation ─────────────────────────


def _fold_ascii(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", plain).strip().lower()


def _mock_demo_translate(source: str) -> str:
    cleaned = re.sub(r"\s+", " ", source).strip()
    if not cleaned:
        return "Translated text."
    folded = _fold_ascii(cleaned)

    if folded == "loctran":
        return "Loctran"
    if "atelier local de traduction" in folded and len(folded) < 72:
        return "Private Local PDF Translation & Compression Studio"
    if "traitement par lots et fusion" in folded and len(folded) < 56:
        return "Multi-File Queue & One-Click Merge"
    if "flux documentaire multi-fichiers" in folded and len(folded) < 80:
        return "Ordered Batch Workflows, Smart Naming & Byte Budgets"

    if "confidentialite totale" in folded and len(folded) < 60:
        return "1. Total Loopback Privacy on Your Device"
    if "reconnaissance optique double passe" in folded and len(folded) < 60:
        return "2. Dual-Pass Optical Character Recognition"
    if "superposition spatiale haute fidelite" in folded and len(folded) < 60:
        return "3. High-Fidelity Spatial Layout Overlay"
    if "file d'attente et fusion" in folded and len(folded) < 60:
        return "4. Ordered Multi-File Queue & One-Click Merge"
    if "nom de sortie sans ecrasement" in folded and len(folded) < 60:
        return "5. Smart Output Naming Without Overwrites"
    if "compression pdf a budget garanti" in folded and len(folded) < 60:
        return "6. Byte-Budget PDF Compression & Conversion"
    if "assistant systeme et catalogue" in folded and len(folded) < 70:
        return "7. System Setup Wizard & Streaming Model Catalog"

    if "traduit et compresse vos documents" in folded or "cle api externe" in folded:
        return (
            "Loctran translates and compresses your PDF documents and images directly on "
            "your machine, with no internet connection or external API key. Sensitive files "
            "remain strictly private on-device powered by local Ollama models running on "
            "your own hardware."
        )
    if "ecoute exclusivement sur 127.0.0.1" in folded or "requete reseau" in folded:
        return (
            "The web workspace listens exclusively on 127.0.0.1 and communicates solely "
            "with your local Ollama daemon. Zero telemetry, remote web fonts, or external "
            "network calls ever occur during extraction or translation."
        )
    if "analyse vectorielle pdfium" in folded or "passe hocr adaptative" in folded:
        return (
            "Tesseract combines native PDFium text coordinates with adaptive hOCR scanning "
            "to capture every paragraph accurately, even across dark backgrounds, bilingual "
            "pages, and illustrated letterheads."
        )
    if (
        "coordonnees exactes du texte source" in folded
        or "echantillonnant la couleur" in folded
    ):
        return (
            "Each translated block is placed at the exact coordinates of the source text "
            "while sampling local background color to preserve visual hierarchy, margins, "
            "and original document typography."
        )
    if "cinquante documents pdf" in folded or "rapport html continu" in folded:
        return (
            "Queue up to fifty PDF documents or scanned images, reorder them freely, and "
            "either translate each file separately or merge them in order into one "
            "continuous spatial HTML report."
        )
    if "series numerotees" in folded or "jamais ecrases" in folded:
        return (
            "Loctran automatically detects numbered document series and suggests a clean "
            "output stem with live extension preview. Existing files on disk are never "
            "overwritten."
        )
    if "recherche binaire" in folded or "empreinte memoire constante" in folded:
        return (
            "The converter binary-searches quality under your target kilobyte or megabyte "
            "ceiling while streaming one page at a time in bounded constant memory."
        )
    if "panneau setup" in folded or "packs de langues" in folded:
        return (
            "Open Setup or Get Models from the toolbar to verify Tesseract, install OCR "
            "language packs, and download local models with live megabyte and percentage "
            "streaming progress."
        )
    return cleaned


class _DemoMockOllamaHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.end_headers()

    def do_GET(self) -> None:
        if self.path.startswith("/api/tags"):
            self._send_json(
                {
                    "models": [
                        {
                            "name": "translategemma:4b",
                            "model": "translategemma:4b",
                            "modified_at": "2026-05-01T00:00:00Z",
                            "size": 3_300_000_000,
                            "digest": "sha256:111111111111",
                            "details": {
                                "family": "gemma",
                                "parameter_size": "4B",
                                "quantization_level": "Q4_K_M",
                            },
                        },
                        {
                            "name": "glm-ocr:latest",
                            "model": "glm-ocr:latest",
                            "modified_at": "2026-05-01T00:00:00Z",
                            "size": 2_200_000_000,
                            "digest": "sha256:222222222222",
                            "details": {
                                "family": "glm",
                                "parameter_size": "2B",
                                "quantization_level": "Q4_K_M",
                            },
                        },
                    ]
                }
            )
            return
        if self.path.startswith("/api/version"):
            self._send_json({"version": "0.5.7"})
            return
        raw = b"Ollama is running"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or "0")
        body_raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(body_raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            body = {}

        if self.path.startswith("/api/show"):
            self._send_json(
                {
                    "modelfile": "# mock vision & translation model",
                    "parameters": "",
                    "template": "",
                    "details": {"family": "gemma"},
                }
            )
            return
        if self.path.startswith("/api/pull"):
            self._send_json({"status": "success"})
            return
        if self.path.startswith("/api/chat"):
            messages = body.get("messages", []) or []
            for msg in messages:
                imgs = msg.get("images") if isinstance(msg, dict) else None
                if imgs:
                    txt = ""
                    try:
                        import pytesseract  # type: ignore
                        from PIL import Image

                        ref = str(imgs[0])
                        im = (
                            Image.open(ref)
                            if len(ref) < 512 and os.path.exists(ref)
                            else Image.open(io.BytesIO(base64.b64decode(ref)))
                        )
                        try:
                            txt = pytesseract.image_to_string(
                                im, lang="fra", config="--psm 6"
                            ).strip()
                        except Exception:
                            txt = pytesseract.image_to_string(
                                im, config="--psm 6"
                            ).strip()
                    except Exception:
                        txt = ""
                    self._send_json(
                        {
                            "model": body.get("model", "glm-ocr:latest"),
                            "created_at": "2026-05-01T00:00:00Z",
                            "message": {
                                "role": "assistant",
                                "content": txt or "Loctran",
                            },
                            "done": True,
                        }
                    )
                    return

            time.sleep(0.24)
            user_content = ""
            for msg in reversed(messages):
                if isinstance(msg, dict) and msg.get("role") == "user":
                    user_content = str(msg.get("content", ""))
                    break
            parts = user_content.split(":\n", 1)
            src_text = parts[1] if len(parts) == 2 else user_content
            reply = _mock_demo_translate(src_text)
            self._send_json(
                {
                    "model": body.get("model", "translategemma:4b"),
                    "created_at": "2026-05-01T00:00:00Z",
                    "message": {"role": "assistant", "content": reply},
                    "done": True,
                }
            )
            return
        self._send_json({"status": "ok"})


def _find_free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _launch_chromium(playwright_obj: Any) -> Any:
    try:
        return playwright_obj.chromium.launch(headless=True)
    except Exception:
        return playwright_obj.chromium.launch(headless=True, channel="chrome")


def _wait_health(base_url: str, timeout: float = 30.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=1.0) as r:
                if r.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(0.25)
    raise TimeoutError(f"Server not ready at {base_url} after {timeout:.0f}s")


def _stop_server(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


# ── Cursor & capture helpers ─────────────────────────────────────────────────


def _ease(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _inject_cursor(page: Any) -> None:
    try:
        page.evaluate(_CURSOR_JS)
    except Exception:
        pass


def _ensure_cursor(page: Any) -> None:
    try:
        if not page.evaluate("!!document.getElementById('_demo_cursor')"):
            _inject_cursor(page)
    except Exception:
        pass


def _snap(page: Any, x: float, y: float) -> None:
    try:
        page.evaluate(f"window._moveCursor && window._moveCursor({x:.1f},{y:.1f})")
    except Exception:
        pass


def _cap(page: Any, frames: list[tuple[bytes, int]], dur: int = 110) -> None:
    """Capture a single PNG frame and display duration (ms)."""
    try:
        frames.append((page.screenshot(type="png"), max(dur, 20)))
    except Exception:
        pass


def move_to(
    page: Any,
    frames: list[tuple[bytes, int]],
    x: float,
    y: float,
    cx: float,
    cy: float,
    steps: int = 12,
    total_ms: int = 440,
) -> tuple[float, float]:
    """Glide the cursor from (cx, cy) to (x, y) with cubic ease-in-out."""
    _ensure_cursor(page)
    step_ms = max(total_ms // max(steps, 1), 20)
    for i in range(1, steps + 1):
        t = _ease(i / steps)
        mx = cx + (x - cx) * t
        my = cy + (y - cy) * t
        _snap(page, mx, my)
        page.mouse.move(mx, my)
        if i % 2 == 0 or i == steps:
            _cap(page, frames, step_ms * 2)
        else:
            page.wait_for_timeout(step_ms)
    return x, y


def _bbox_centre(bbox: dict[str, float]) -> tuple[float, float]:
    return bbox["x"] + bbox["width"] / 2.0, bbox["y"] + bbox["height"] / 2.0


# ── GIF assembly (Retina 2400x1800 -> 960x720 + deduplicated holds) ──────────


def build_gif(
    frames: list[tuple[bytes, int]],
    output_path: Path,
    width: int = GIF_WIDTH,
    height: int = GIF_HEIGHT,
) -> None:
    """Downsample Retina PNG frames to 960x720 and assemble an optimized GIF."""
    from PIL import Image

    pil_frames: list[Image.Image] = []
    durations: list[int] = []
    prev_rgb_bytes: bytes | None = None

    for png_bytes, dur in frames:
        with Image.open(io.BytesIO(png_bytes)) as raw:
            img = raw.convert("RGB")
        scale = width / img.width
        scaled_h = round(img.height * scale)
        img = img.resize((width, scaled_h), Image.Resampling.LANCZOS)
        if scaled_h > height:
            top = (scaled_h - height) // 2
            img = img.crop((0, top, width, top + height))
        elif scaled_h < height:
            bg = img.getpixel((4, 4))
            canvas = Image.new("RGB", (width, height), bg)
            canvas.paste(img, (0, (height - scaled_h) // 2))
            img = canvas

        rgb_bytes = img.tobytes()
        if prev_rgb_bytes is not None and rgb_bytes == prev_rgb_bytes:
            durations[-1] += max(dur, 20)
            continue
        prev_rgb_bytes = rgb_bytes

        # Undithered 256-color FASTOCTREE preserves clean macOS surfaces,
        # sharp Retina text edges, and 7px green live LED dots.
        img_p = img.quantize(
            colors=256,
            method=Image.Quantize.FASTOCTREE,
            dither=Image.Dither.NONE,
        )
        pil_frames.append(img_p)
        durations.append(max(dur, 20))

    if not pil_frames:
        raise ValueError("No frames to assemble into GIF")

    pil_frames[0].save(
        str(output_path),
        format="GIF",
        save_all=True,
        append_images=pil_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )


# ── End-to-end demo recording ────────────────────────────────────────────────


def run_demo(
    base_url: str,
    pdf_paths: tuple[Path, Path],
    output_gif: Path,
    save_dir: Path | None = None,
) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required:\n"
            "  pip install playwright\n"
            "  python -m playwright install chromium"
        ) from exc

    pdf_1, pdf_2 = pdf_paths
    frames: list[tuple[bytes, int]] = []
    target_save_dir = save_dir or (Path(tempfile.gettempdir()) / "loctran_demo_out")
    target_save_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        context = browser.new_context(
            viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
            device_scale_factor=2,
            color_scheme="light",
        )
        page = context.new_page()

        def _route(route: Any) -> None:
            if "/choose_folder" in route.request.url:
                route.fulfill(
                    status=200,
                    headers={"Content-Type": "application/json"},
                    body=json.dumps({"path": str(target_save_dir)}).encode("utf-8"),
                )
            else:
                route.continue_()

        page.route("**/*", _route)

        try:
            # ── Step 1: Landing page (green live LED ready) ───────────────
            print("  Step 1 · Landing page")
            page.goto(base_url, wait_until="networkidle")
            try:
                page.wait_for_selector('#engine-led[data-led="ready"]', timeout=5000)
            except Exception:
                page.wait_for_timeout(400)
            _inject_cursor(page)
            cx, cy = 620.0, 430.0
            _snap(page, cx, cy)
            _cap(page, frames, 1150)

            # ── Step 2: Open Translator ───────────────────────────────────
            print("  Step 2 · Navigate to Translator")
            translator_card = page.locator(".feature-card:has-text('Translator')").first
            bb = translator_card.bounding_box()
            assert bb is not None
            tx, ty = _bbox_centre(bb)
            cx, cy = move_to(page, frames, tx, ty, cx, cy, steps=12, total_ms=440)
            _cap(page, frames, 280)
            page.mouse.click(tx, ty)
            page.wait_for_selector("#upload-section", state="visible")
            page.locator("#translate-model").wait_for(state="visible", timeout=5000)
            page.wait_for_timeout(400)
            _ensure_cursor(page)
            _cap(page, frames, 500)

            # ── Step 3: Queue File 1, then click + Add files for File 2 ──
            print("  Step 3 · Queue 2-file numbered series")
            dz_bb = page.locator("#drop-zone").first.bounding_box()
            if dz_bb:
                dx, dy = _bbox_centre(dz_bb)
                cx, cy = move_to(page, frames, dx, dy, cx, cy, steps=10, total_ms=380)
                _cap(page, frames, 260)

            page.locator("#file-input").set_input_files(str(pdf_1))
            page.wait_for_selector("#file-summary", state="visible", timeout=5000)
            page.wait_for_timeout(300)
            _cap(page, frames, 750)

            add_btn = page.locator("#add-more-files-btn")
            add_bb = add_btn.bounding_box()
            if add_bb:
                ax, ay = _bbox_centre(add_bb)
                cx, cy = move_to(page, frames, ax, ay, cx, cy, steps=12, total_ms=420)
                _cap(page, frames, 280)

            page.locator("#file-input").set_input_files(str(pdf_2))
            page.wait_for_selector("#file-queue", state="visible", timeout=5000)
            page.wait_for_timeout(250)
            _cap(page, frames, 950)

            # ── Step 4: Select French source, toggle Merge & Output Name ──
            print("  Step 4 · Toggle One-Click Merge & custom Output Name")
            src_sel = page.locator("#source-lang-select")
            src_bb = src_sel.bounding_box()
            if src_bb:
                sx, sy = _bbox_centre(src_bb)
                cx, cy = move_to(page, frames, sx, sy, cx, cy, steps=10, total_ms=360)
            src_sel.select_option("fr")
            page.locator("#lang-select").select_option("English")

            opts = page.locator("#translate-model option")
            for i in range(opts.count()):
                txt = (opts.nth(i).text_content() or "").strip()
                if "translategemma" in txt.lower():
                    page.locator("#translate-model").select_option(txt)
                    break
            page.wait_for_timeout(150)
            _cap(page, frames, 420)

            merge_chk = page.locator("#merge-files-checkbox")
            merge_bb = merge_chk.bounding_box()
            if merge_bb:
                mx, my = _bbox_centre(merge_bb)
                cx, cy = move_to(page, frames, mx, my, cx, cy, steps=12, total_ms=420)
                _cap(page, frames, 260)
                page.mouse.click(mx, my)
            else:
                merge_chk.check()
            page.wait_for_timeout(200)
            _cap(page, frames, 850)

            out_inp = page.locator("#output-name-input")
            out_inp.scroll_into_view_if_needed()
            out_bb = out_inp.bounding_box()
            if out_bb:
                ox, oy = (
                    out_bb["x"] + min(110.0, out_bb["width"] / 2),
                    _bbox_centre(out_bb)[1],
                )
                cx, cy = move_to(page, frames, ox, oy, cx, cy, steps=10, total_ms=360)
                page.mouse.click(ox, oy)
            else:
                out_inp.focus()

            for partial in ("loct", "loctran_", "loctran_hand", "loctran_handbook"):
                out_inp.fill(partial)
                _cap(page, frames, 130)
            _cap(page, frames, 800)

            # ── Step 5: Click Merge & Translate 2 Files ───────────────────
            print("  Step 5 · Start merged translation")
            start_btn = page.locator("#start-btn")
            start_btn.scroll_into_view_if_needed()
            sb_bb = start_btn.bounding_box()
            assert sb_bb is not None
            bx, by = _bbox_centre(sb_bb)
            cx, cy = move_to(page, frames, bx, by, cx, cy, steps=10, total_ms=360)
            _cap(page, frames, 360)
            page.mouse.click(bx, by)

            # ── Step 6: Capture live 4-stage pipeline progress ────────────
            print("  Step 6 · Capturing 4-stage pipeline progress")
            page.wait_for_selector(
                "#progress-section.active", state="visible", timeout=15000
            )
            last_sig = ""
            deadline = time.time() + 180.0
            while time.time() < deadline:
                if page.locator("#result-section.active").is_visible():
                    break
                if page.locator("#progress-section.active").is_visible():
                    pct = (
                        page.locator("#progress-percent").text_content() or ""
                    ).strip()
                    st = (page.locator("#status-text").text_content() or "").strip()
                    sig = f"{pct}|{st}"
                    if sig != last_sig:
                        _cap(page, frames, 280)
                        last_sig = sig
                page.wait_for_timeout(140)

            page.wait_for_selector(
                "#result-section.active", state="visible", timeout=30000
            )
            page.wait_for_timeout(250)
            _cap(page, frames, 1150)

            # ── Step 7: Open merged 2-slide spatial layout report ─────────
            print("  Step 7 · Open merged side-by-side HTML report")
            result_link = page.locator("#result-link")
            rl_bb = result_link.bounding_box()
            if rl_bb:
                rx, ry = _bbox_centre(rl_bb)
                cx, cy = move_to(page, frames, rx, ry, cx, cy, steps=12, total_ms=420)
                _cap(page, frames, 340)

            href = page.get_attribute("#result-link", "href") or ""
            if href and href != "#":
                page.goto(urljoin(base_url, href), wait_until="networkidle")
            page.wait_for_timeout(650)

            # Slide 1 hold (unobstructed side-by-side spatial layout)
            _cap(page, frames, 1450)

            # Smooth scroll to Slide 2 in the merged report
            slide2_top = int(
                page.evaluate(
                    """() => {
                        const rows = document.querySelectorAll('.slide-row, .page-pair, section');
                        if (rows.length >= 2) {
                            const r = rows[1].getBoundingClientRect();
                            return Math.max(0, Math.round(window.scrollY + r.top - 24));
                        }
                        return Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
                    }"""
                )
                or 760
            )
            scroll_steps = 5
            for s in range(1, scroll_steps + 1):
                y_pos = round(slide2_top * _ease(s / scroll_steps))
                page.evaluate(f"window.scrollTo(0, {y_pos})")
                page.wait_for_timeout(40)
                if s < scroll_steps:
                    _cap(page, frames, 110)
            _cap(page, frames, 1600)

        finally:
            context.close()
            browser.close()

    total = len(frames)
    print(f"  -> {total} raw frames captured")
    if total == 0:
        raise RuntimeError("No frames were captured — cannot build GIF")

    output_gif.parent.mkdir(parents=True, exist_ok=True)
    print(f"  Building 960x720 GIF -> {output_gif} ...")
    build_gif(frames, output_gif)
    size_mb = output_gif.stat().st_size / 1_048_576
    print(f"Saved GIF: {output_gif} ({size_mb:.2f} MB)")


# ── CLI ───────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Generate an animated 960x720 GIF demo of Loctran.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--host", default="127.0.0.1", help="Server host (default: 127.0.0.1)"
    )
    p.add_argument(
        "--port", default=8799, type=int, help="Preferred server port (default: 8799)"
    )
    p.add_argument(
        "--gif",
        default=None,
        type=Path,
        metavar="PATH",
        help="Output GIF path (default: demo/loctran_demo.gif)",
    )
    p.add_argument(
        "--no-server",
        action="store_true",
        help="Skip starting the Loctran server (use when it is already running)",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    port = args.port if args.no_server else _find_free_port(args.port)
    base_url = f"http://{args.host}:{port}"
    gif_path: Path = args.gif or (DEMO_DIR / "loctran_demo.gif")

    mock_ollama: ThreadingHTTPServer | None = None
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if not args.no_server and not env.get("OLLAMA_HOST"):
        mock_ollama = ThreadingHTTPServer(("127.0.0.1", 0), _DemoMockOllamaHandler)
        mock_port = mock_ollama.server_address[1]
        threading.Thread(target=mock_ollama.serve_forever, daemon=True).start()
        env["OLLAMA_HOST"] = f"http://127.0.0.1:{mock_port}"
        print(f"Started in-process mock Ollama server at {env['OLLAMA_HOST']}")

    with tempfile.TemporaryDirectory(prefix="loctran_demo_gif_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        env.setdefault("LOCTRAN_HOME", str(tmp_root / "home"))
        save_dir = tmp_root / "outputs"
        pdf_paths = generate_demo_pdf_pair(tmp_root / "inputs")
        print(
            f"Generated synthetic French PDF series: {pdf_paths[0].name}, {pdf_paths[1].name}"
        )

        server_proc: subprocess.Popen[bytes] | None = None
        if not args.no_server:
            print(f"Starting Loctran server on {base_url} ...")
            server_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "loctran.cli",
                    "serve",
                    "--no-browser",
                    "--no-desktop",
                    "--host",
                    args.host,
                    "--port",
                    str(port),
                ],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            try:
                _wait_health(base_url)
                print("Server ready")
            except TimeoutError as exc:
                print(f"Server startup failed: {exc}", file=sys.stderr)
                if server_proc.stdout:
                    out = server_proc.stdout.read1(4000).decode(errors="replace")  # type: ignore[attr-defined]
                    if out:
                        print(f"Server log:\n{out}", file=sys.stderr)
                _stop_server(server_proc)
                if mock_ollama is not None:
                    mock_ollama.shutdown()
                    mock_ollama.server_close()
                return 1

        try:
            run_demo(base_url, pdf_paths, gif_path, save_dir=save_dir)
            return 0
        except Exception as exc:
            print(f"Demo capture failed: {exc}", file=sys.stderr)
            import traceback

            traceback.print_exc()
            return 1
        finally:
            if server_proc is not None:
                print("Stopping server ...")
                _stop_server(server_proc)
            if mock_ollama is not None:
                mock_ollama.shutdown()
                mock_ollama.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
