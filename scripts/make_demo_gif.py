#!/usr/bin/env python3
"""Generate an animated GIF demo of the Loctran translation pipeline.

The script:
  1. Creates a French single-page PDF about the Loctran app  →  demo/loctran_demo_fr.pdf
  2. Starts a local Loctran server
  3. Drives a Chromium browser through the full translation workflow,
     simulating natural human interaction (smooth cursor, typing delays)
  4. Assembles all captured frames into an animated GIF  →  demo/loctran_demo.gif

Usage:
    python scripts/make_demo_gif.py [--host 127.0.0.1] [--port 8000] [--gif PATH]
    python scripts/make_demo_gif.py --no-server   # if server is already running

Requirements (dev extras):
    pip install -e ".[dev]"
    python -m playwright install chromium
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
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

# ── Paths ─────────────────────────────────────────────────────────────────────

DEMO_DIR = Path(__file__).parent.parent / "demo"
PDF_NAME = "loctran_demo_fr.pdf"

# ── French PDF content (about the app, not a generic text) ───────────────────

_FRENCH_CONTENT = """\
Loctran - Traducteur de PDF Local et Prive

Loctran est un logiciel libre de traduction de documents PDF qui fonctionne
entierement en local, sans connexion internet ni cle API. Il exploite Ollama
pour acceder a des modeles de langage open source, garantissant ainsi une
confidentialite totale de vos documents sensibles.

Fonctionnalites principales :

1. Confidentialite totale
   Vos fichiers ne quittent jamais votre machine. Loctran communique
   uniquement avec Ollama en local sur localhost:11434. Aucune telemetrie,
   aucune analyse, aucun nuage.

2. OCR avance double passe
   Tesseract effectue une double passe OCR (image normale + image inversee)
   pour detecter le texte clair sur fond sombre ou a faible contraste.
   Les modeles de vision comme glm-ocr offrent une precision superieure.

3. Interface web intuitive
   Un tableau de bord web avec suivi en temps reel permet de televerser un
   PDF, de choisir la langue cible et le modele, puis de suivre chaque etape
   du traitement grace a une barre de progression interactive.

4. Sortie HTML superposee
   Le resultat est un fichier HTML ou les traductions sont positionnees
   exactement a l'emplacement du texte original dans le document, preservant
   ainsi la mise en page d'origine.

5. Compression PDF integree
   Loctran inclut egalement un outil de compression PDF permettant de
   reduire la taille des fichiers sans dependances proprietaires.

Installation rapide :
    pip install loctran
    ollama pull glm-ocr
    ollama pull translategemma:4b
    loctran

Ce document illustre les capacites de Loctran en matiere de traduction.
Il sera traduit vers l'anglais, demontrant le pipeline complet du logiciel.
"""

# ── SVG cursor overlay injected into the page ────────────────────────────────

_CURSOR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 22 22">'
    '<path d="M3 0 L3 18 L7 14 L11 22 L14 21 L10 13 L16 13 Z" '
    'fill="#111111" stroke="#ffffff" stroke-width="1.4" stroke-linejoin="round"/>'
    "</svg>"
)

_CURSOR_JS = f"""
(function() {{
    if (document.getElementById('_demo_cursor')) return;
    var el = document.createElement('div');
    el.id = '_demo_cursor';
    el.style.cssText = [
        'position:fixed', 'top:0', 'left:0',
        'pointer-events:none',
        'z-index:2147483647',
        'will-change:transform',
        'transform:translate(0px,0px)',
    ].join(';');
    el.innerHTML = `{_CURSOR_SVG}`;
    document.body.appendChild(el);
    window._moveCursor = function(x, y) {{
        el.style.transform = 'translate(' + x + 'px,' + y + 'px)';
    }};
}})();
"""

# ── PDF generation ────────────────────────────────────────────────────────────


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
        _pick(bold_candidates, 64),
        _pick(reg_candidates, 40),
        _pick(reg_candidates, 36),
        _pick(bold_candidates, 36),
    )


def generate_french_pdf(output_path: Path) -> None:
    """Write a French single-page PDF about Loctran to *output_path* using Pillow."""
    from PIL import Image, ImageDraw

    W, H = 2480, 3508  # A4 at ~300 DPI
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    title_font, subtitle_font, body_font, bold_font = _load_demo_fonts()

    y = 180
    draw.text((W // 2, y), "Loctran", fill="black", font=title_font, anchor="mt")
    y += 90
    draw.text(
        (W // 2, y),
        "Traducteur de PDF Local et Prive",
        fill="gray",
        font=subtitle_font,
        anchor="mt",
    )
    y += 120

    for para in _FRENCH_CONTENT.strip().split("\n\n"):
        lines = para.strip().split("\n")
        first = lines[0].strip()
        if first.startswith("Loctran -"):
            continue
        is_header = first.endswith(":") or first[0].isdigit()
        for idx, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue
            font = bold_font if (is_header and idx == 0) else body_font
            draw.text((200, y), stripped, fill="black", font=font)
            y += 50 if (is_header and idx == 0) else 48
            if y > H - 200:
                break
        y += 26
        if y > H - 200:
            break

    img.save(str(output_path), "PDF", resolution=300.0)


# ── Server helpers ────────────────────────────────────────────────────────────


_DEMO_TRANSLATIONS: tuple[tuple[str, str], ...] = (
    ("Traducteur de PDF Local et Prive", "Private Local PDF Translator"),
    ("Loctran", "Loctran"),
    (
        "Fonctionnalites principales :",
        "Key Features:",
    ),
    ("1. Confidentialite totale", "1. Total Privacy"),
    ("2. OCR avance double passe", "2. Advanced Dual-Pass OCR"),
    ("3. Interface web intuitive", "3. Intuitive Web Interface"),
    ("4. Sortie HTML superposee", "4. Spatial HTML Overlay Output"),
    ("5. Compression PDF integree", "5. Built-In PDF Compression"),
    ("Installation rapide :", "Quick Installation:"),
)


def _mock_demo_translate(source: str) -> str:
    cleaned = re.sub(r"\s+", " ", source).strip()
    lower = cleaned.lower()
    for fr, en in _DEMO_TRANSLATIONS:
        if lower == fr.lower():
            return en
    if "traducteur de pdf local" in lower and len(cleaned) < 48:
        return "Private Local PDF Translator"
    if "fonctionnalit" in lower and "principale" in lower:
        return "Key Features:"
    if "confidentialit" in lower and len(cleaned) < 40:
        return "1. Total Privacy"
    if "double passe" in lower and len(cleaned) < 42:
        return "2. Advanced Dual-Pass OCR"
    if "interface web intuitive" in lower and len(cleaned) < 42:
        return "3. Intuitive Web Interface"
    if "sortie html" in lower and len(cleaned) < 42:
        return "4. Spatial HTML Overlay Output"
    if "compression pdf" in lower and len(cleaned) < 42:
        return "5. Built-In PDF Compression"
    if "installation rapide" in lower and len(cleaned) < 36:
        return "Quick Installation:"
    if "logiciel libre de traduction" in lower:
        return (
            "Loctran is a free open-source PDF document translator that runs "
            "entirely locally without an internet connection or API key. It uses "
            "Ollama to run open-weight language models, guaranteeing complete "
            "privacy for your sensitive documents."
        )
    if "quittent jamais votre machine" in lower:
        return (
            "Your files never leave your machine. Loctran communicates exclusively "
            "with local Ollama on localhost:11434. Zero telemetry, zero analytics, "
            "zero cloud."
        )
    if "double passe ocr" in lower:
        return (
            "Tesseract runs a dual-pass OCR scan (standard + inverted image) to "
            "detect light text on dark or low-contrast backgrounds. Vision models "
            "such as glm-ocr deliver superior accuracy."
        )
    if "tableau de bord web" in lower:
        return (
            "A real-time web instrument lets you load a PDF, select source and "
            "target languages and local models, and monitor every stage of the "
            "pipeline with an interactive progress bar."
        )
    if "fichier html ou les traductions" in lower:
        return (
            "The output is a side-by-side HTML report where translations are placed "
            "at the exact coordinates of the original text, preserving the document "
            "layout."
        )
    if "outil de compression pdf" in lower:
        return (
            "Loctran also includes a deterministic PDF compression tool to reduce "
            "file sizes without proprietary dependencies."
        )
    if "pip install loctran" in lower:
        return cleaned
    if "illustre les capacites" in lower:
        return (
            "This document demonstrates Loctran's translation capabilities. It is "
            "translated into English, showcasing the full local pipeline."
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
                    try:
                        import pytesseract  # type: ignore
                        from PIL import Image

                        ref = str(imgs[0])
                        im = (
                            Image.open(ref)
                            if len(ref) < 512 and os.path.exists(ref)
                            else Image.open(io.BytesIO(base64.b64decode(ref)))
                        )
                        txt = pytesseract.image_to_string(
                            im, lang="fra", config="--psm 6"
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

            time.sleep(0.35)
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


def _live_ollama_has_models() -> bool:
    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:11434/api/tags", timeout=1.2
        ) as r:
            if r.status != 200:
                return False
            payload = json.loads(r.read().decode("utf-8", errors="replace"))
        names = [
            str(m.get("model") or m.get("name") or "").lower()
            for m in payload.get("models", [])
        ]
        return any("translategemma" in n for n in names) and any(
            "glm-ocr" in n for n in names
        )
    except Exception:
        return False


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
    import urllib.error
    import urllib.request

    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=1.0) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise TimeoutError(f"Server not ready at {base_url} after {timeout:.0f}s")


def _stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


# ── Interaction helpers ───────────────────────────────────────────────────────


def _ease(t: float) -> float:
    """Smooth-step easing (cubic)."""
    return t * t * (3.0 - 2.0 * t)


def _inject_cursor(page) -> None:
    try:
        page.evaluate(_CURSOR_JS)
    except Exception:
        pass


def _ensure_cursor(page) -> None:
    try:
        if not page.evaluate("!!document.getElementById('_demo_cursor')"):
            _inject_cursor(page)
    except Exception:
        pass


def _snap(page, x: float, y: float) -> None:
    try:
        page.evaluate(f"window._moveCursor && window._moveCursor({x:.1f},{y:.1f})")
    except Exception:
        pass


def _cap(page, frames: list, dur: int = 110) -> None:
    """Capture one screenshot frame (png bytes + display duration in ms)."""
    try:
        frames.append((page.screenshot(type="png"), max(dur, 20)))
    except Exception:
        pass


def move_to(
    page,
    frames: list,
    x: float,
    y: float,
    cx: float,
    cy: float,
    steps: int = 28,
    total_ms: int = 500,
) -> tuple[float, float]:
    """Glide the cursor from (cx,cy) to (x,y) with ease-in-out, capturing frames."""
    _ensure_cursor(page)
    step_ms = max(total_ms // steps, 8)
    for i in range(steps + 1):
        t = _ease(i / steps)
        mx = cx + (x - cx) * t
        my = cy + (y - cy) * t
        _snap(page, mx, my)
        page.mouse.move(mx, my)
        # Capture every other step to balance smoothness vs file size
        if i % 2 == 0:
            _cap(page, frames, step_ms * 2)
        else:
            page.wait_for_timeout(step_ms)
    return x, y


def _scroll_into_view(page, locator) -> None:
    """Scroll the element into the viewport so bounding_box returns visible coords."""
    locator.scroll_into_view_if_needed()
    page.wait_for_timeout(150)


def _bbox_centre(bbox: dict) -> tuple[float, float]:
    return bbox["x"] + bbox["width"] / 2, bbox["y"] + bbox["height"] / 2


# ── GIF assembly ──────────────────────────────────────────────────────────────


GIF_WIDTH = 960
GIF_HEIGHT = 720


def build_gif(
    frames: list[tuple[bytes, int]],
    output_path: Path,
    width: int = GIF_WIDTH,
    height: int = GIF_HEIGHT,
) -> None:
    """Assemble (png_bytes, duration_ms) pairs into an animated GIF at exact size."""
    from PIL import Image
    import io

    pil_frames: list[Image.Image] = []
    durations: list[int] = []

    for png_bytes, dur in frames:
        img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        # Scale to fill width, then crop/pad height to hit exactly width×height
        scale = width / img.width
        scaled_h = int(img.height * scale)
        img = img.resize((width, scaled_h), Image.Resampling.LANCZOS)
        if scaled_h >= height:
            # Crop vertically centred
            top = (scaled_h - height) // 2
            img = img.crop((0, top, width, top + height))
        else:
            # Pad with white below
            canvas = Image.new("RGB", (width, height), (255, 255, 255))
            canvas.paste(img, (0, 0))
            img = canvas
        # Quantize with FASTOCTREE (256 colours, no dithering) so crisp UI
        # surfaces stay clean and small green live-indicator LEDs keep their hue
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


# ── Demo workflow ─────────────────────────────────────────────────────────────


def run_demo(
    base_url: str,
    pdf_path: Path,
    output_gif: Path,
    save_dir: Path | None = None,
) -> None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError(
            "Playwright is required:\n"
            "  pip install playwright\n"
            "  python -m playwright install chromium"
        )

    frames: list[tuple[bytes, int]] = []
    target_save_dir = save_dir or (Path(tempfile.gettempdir()) / "loctran_demo_out")
    target_save_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        context = browser.new_context(
            viewport={"width": 1000, "height": 750},
            device_scale_factor=2,
            color_scheme="light",
        )
        page = context.new_page()

        # Intercept the native folder-picker endpoint (can't drive native dialogs)
        def _route(route):
            if "/choose_folder" in route.request.url:
                route.fulfill(
                    status=200,
                    headers={"Content-Type": "application/json"},
                    body=json.dumps({"path": str(target_save_dir)}).encode(),
                )
            else:
                route.continue_()

        page.route("**/*", _route)

        try:
            # ── Step 1: Landing page ──────────────────────────────────────
            print("  Step 1 · Landing page")
            page.goto(base_url, wait_until="networkidle")
            _inject_cursor(page)
            cx, cy = 580.0, 380.0
            _snap(page, cx, cy)

            # Hold on the landing page for a moment
            for _ in range(10):
                _cap(page, frames, 130)
                page.wait_for_timeout(130)

            # ── Step 2: Click Translator card ─────────────────────────────
            print("  Step 2 · Navigate to Translator")
            translator_card = page.locator(".feature-card:has-text('Translator')").first
            bb = translator_card.bounding_box()
            tx, ty = _bbox_centre(bb)
            cx, cy = move_to(page, frames, tx, ty, cx, cy, steps=32, total_ms=650)
            page.wait_for_timeout(200)
            _cap(page, frames, 350)  # brief hover before click
            page.mouse.click(tx, ty)
            _cap(page, frames, 200)
            page.wait_for_selector("#upload-section", state="visible")
            _ensure_cursor(page)
            for _ in range(5):
                _cap(page, frames, 140)
                page.wait_for_timeout(140)

            # ── Step 3: Upload the French PDF ─────────────────────────────
            print("  Step 3 · Upload PDF")
            # Move cursor toward the drop zone
            try:
                dz = page.locator("#drop-zone").first
                dz_bb = dz.bounding_box()
                if dz_bb:
                    cx, cy = move_to(
                        page,
                        frames,
                        dz_bb["x"] + dz_bb["width"] / 2,
                        dz_bb["y"] + dz_bb["height"] / 2,
                        cx,
                        cy,
                        steps=36,
                        total_ms=720,
                    )
            except Exception:
                pass
            _cap(page, frames, 450)  # hover on drop zone
            page.wait_for_timeout(200)

            # Trigger the hidden file input
            page.locator("#file-input").set_input_files(str(pdf_path))
            page.wait_for_timeout(700)
            for _ in range(7):
                _cap(page, frames, 130)
                page.wait_for_timeout(130)

            # ── Step 4: Configure source language & translation model ─────
            print("  Step 4 · Configure source language & translation model")
            page.wait_for_timeout(400)
            try:
                page.locator("#source-lang-select").select_option("fr")
                page.locator("#lang-select").select_option("English")
            except Exception:
                pass

            trans_sel = page.locator("#translate-model")
            trans_sel.wait_for(state="visible", timeout=8000)
            _scroll_into_view(page, trans_sel)
            ts_bb = trans_sel.bounding_box()
            if ts_bb:
                cx, cy = move_to(
                    page,
                    frames,
                    ts_bb["x"] + ts_bb["width"] / 2,
                    ts_bb["y"] + ts_bb["height"] / 2,
                    cx,
                    cy,
                    steps=28,
                    total_ms=560,
                )
            page.wait_for_timeout(200)

            opts = page.locator("#translate-model option")
            found_trans = False
            for i in range(opts.count()):
                txt = opts.nth(i).text_content() or ""
                if "translategemma" in txt.lower():
                    page.locator("#translate-model").select_option(txt)
                    found_trans = True
                    break
            if not found_trans:
                page.locator("#translate-model").select_option(index=0)
            page.wait_for_timeout(300)
            _cap(page, frames, 500)

            # ── Step 5: Enable AI OCR ─────────────────────────────────────
            print("  Step 5 · Enable AI OCR")
            ai_chk = page.locator("#ai-ocr-checkbox")
            _scroll_into_view(page, ai_chk)
            ai_bb = ai_chk.bounding_box()
            if ai_bb:
                cx, cy = move_to(
                    page,
                    frames,
                    ai_bb["x"] + ai_bb["width"] / 2,
                    ai_bb["y"] + ai_bb["height"] / 2,
                    cx,
                    cy,
                    steps=25,
                    total_ms=500,
                )
            page.wait_for_timeout(180)
            if not ai_chk.is_checked():
                page.mouse.click(
                    ai_bb["x"] + ai_bb["width"] / 2,
                    ai_bb["y"] + ai_bb["height"] / 2,
                )
                page.wait_for_timeout(300)
            _cap(page, frames, 400)

            # ── Step 6: Configure OCR / vision model ──────────────────────
            print("  Step 6 · Configure OCR model")
            try:
                vis_sel = page.locator("#vision-model")
                vis_sel.wait_for(state="visible", timeout=5000)
                _scroll_into_view(page, vis_sel)
                vs_bb = vis_sel.bounding_box()
                if vs_bb:
                    cx, cy = move_to(
                        page,
                        frames,
                        vs_bb["x"] + vs_bb["width"] / 2,
                        vs_bb["y"] + vs_bb["height"] / 2,
                        cx,
                        cy,
                        steps=25,
                        total_ms=500,
                    )
                page.wait_for_timeout(200)
                vopts = page.locator("#vision-model option")
                found_ocr = False
                for i in range(vopts.count()):
                    txt = vopts.nth(i).text_content() or ""
                    if "glm-ocr" in txt.lower():
                        page.locator("#vision-model").select_option(txt)
                        found_ocr = True
                        break
                if not found_ocr:
                    page.locator("#vision-model").select_option(index=0)
                page.wait_for_timeout(300)
            except Exception:
                pass

            for _ in range(7):
                _cap(page, frames, 130)
                page.wait_for_timeout(130)

            # ── Step 7: Start translation ─────────────────────────────────
            print("  Step 7 · Start translation")
            start_btn = page.locator("#start-btn")
            _scroll_into_view(page, start_btn)
            sb_bb = start_btn.bounding_box()
            if sb_bb:
                cx, cy = move_to(
                    page,
                    frames,
                    sb_bb["x"] + sb_bb["width"] / 2,
                    sb_bb["y"] + sb_bb["height"] / 2,
                    cx,
                    cy,
                    steps=30,
                    total_ms=600,
                )
            page.wait_for_timeout(300)
            _cap(page, frames, 500)  # hover on the Start button
            page.mouse.click(
                sb_bb["x"] + sb_bb["width"] / 2,
                sb_bb["y"] + sb_bb["height"] / 2,
            )
            page.wait_for_timeout(1500)
            for _ in range(4):
                _cap(page, frames, 200)
                page.wait_for_timeout(200)

            # Wait for the progress bar to appear
            page.wait_for_selector(
                "#progress-section.active", state="visible", timeout=20000
            )
            for _ in range(4):
                _cap(page, frames, 250)
                page.wait_for_timeout(250)

            # ── Step 8: Poll while translating (fast-forward in GIF) ──────
            print("  Step 8 · Translating… (polling — frames will be sped up in GIF)")
            deadline = time.time() + 300  # 5-minute safety cap
            while time.time() < deadline:
                # Short frame duration → fast playback in the assembled GIF
                _cap(page, frames, 40)
                try:
                    complete = page.locator("#result-section.active").count() > 0
                    if complete:
                        break
                except Exception:
                    pass
                page.wait_for_timeout(2000)
            else:
                print("  ! Translation timed out after 5 minutes", file=sys.stderr)

            print("  Step 8 · Translation complete")
            page.wait_for_timeout(500)
            for _ in range(7):
                _cap(page, frames, 150)
                page.wait_for_timeout(150)

            # ── Step 9: Open result ───────────────────────────────────────
            print("  Step 9 · Open result")
            result_link = page.locator("#result-link")
            _scroll_into_view(page, result_link)
            rl_bb = result_link.bounding_box()
            if rl_bb:
                cx, cy = move_to(
                    page,
                    frames,
                    rl_bb["x"] + rl_bb["width"] / 2,
                    rl_bb["y"] + rl_bb["height"] / 2,
                    cx,
                    cy,
                    steps=30,
                    total_ms=600,
                )
            page.wait_for_timeout(300)
            _cap(page, frames, 550)  # hover on result link

            href = page.get_attribute("#result-link", "href") or ""
            if href and href != "#":
                page.goto(urljoin(base_url, href), wait_until="networkidle")
            result_page = page
            result_page.wait_for_timeout(600)

            _inject_cursor(result_page)
            _snap(result_page, 580, 380)

            # Hold on the result page
            for _ in range(9):
                _cap(result_page, frames, 150)
                result_page.wait_for_timeout(150)

            # Scroll through the translated document naturally
            for scroll_y in [0, 200, 400, 600, 800, 1000, 800, 500, 200, 0]:
                result_page.evaluate(f"window.scrollTo(0, {scroll_y})")
                _cap(result_page, frames, 200)
                result_page.wait_for_timeout(200)

            # Final hold on the completed result
            for _ in range(12):
                _cap(result_page, frames, 160)
                result_page.wait_for_timeout(160)

        finally:
            context.close()
            browser.close()

    total = len(frames)
    print(f"  → {total} frames captured")
    if total == 0:
        raise RuntimeError("No frames were captured — cannot build GIF")

    output_gif.parent.mkdir(parents=True, exist_ok=True)
    print(f"  Building GIF → {output_gif} …")
    build_gif(frames, output_gif)
    size_mb = output_gif.stat().st_size / 1_048_576
    print(f"✓ GIF saved: {output_gif}  ({size_mb:.1f} MB)")


# ── CLI ───────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Generate an animated GIF demo of the Loctran translation pipeline.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Output files are written to demo/ in the project root.",
    )
    p.add_argument(
        "--host", default="127.0.0.1", help="Server host (default: 127.0.0.1)"
    )
    p.add_argument("--port", default=8000, type=int, help="Server port (default: 8000)")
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

    # ── Generate the French PDF ───────────────────────────────────────────────
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    pdf_path = DEMO_DIR / PDF_NAME
    print("Generating French PDF about Loctran …")
    generate_french_pdf(pdf_path)
    print(f"✓ PDF: {pdf_path}")

    mock_ollama: ThreadingHTTPServer | None = None
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if (
        not args.no_server
        and not env.get("OLLAMA_HOST")
        and not _live_ollama_has_models()
    ):
        mock_ollama = ThreadingHTTPServer(("127.0.0.1", 0), _DemoMockOllamaHandler)
        mock_port = mock_ollama.server_address[1]
        threading.Thread(target=mock_ollama.serve_forever, daemon=True).start()
        env["OLLAMA_HOST"] = f"http://127.0.0.1:{mock_port}"
        print(f"Started in-process mock Ollama server at {env['OLLAMA_HOST']}")

    with tempfile.TemporaryDirectory(prefix="loctran_demo_gif_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        env.setdefault("LOCTRAN_HOME", str(tmp_root / "home"))
        save_dir = tmp_root / "outputs"

        # ── Start server (unless --no-server) ────────────────────────────────
        server_proc = None
        if not args.no_server:
            print(f"Starting Loctran server on {base_url} …")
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
                print("✓ Server ready")
            except TimeoutError as exc:
                print(f"✗ {exc}", file=sys.stderr)
                if server_proc.stdout:
                    out = server_proc.stdout.read1(4000).decode(errors="replace")  # type: ignore[attr-defined]
                    if out:
                        print(f"Server log:\n{out}", file=sys.stderr)
                _stop_server(server_proc)
                if mock_ollama is not None:
                    mock_ollama.shutdown()
                    mock_ollama.server_close()
                return 1

        # ── Run the demo ──────────────────────────────────────────────────────
        try:
            run_demo(base_url, pdf_path, gif_path, save_dir=save_dir)
            return 0
        except Exception as exc:
            print(f"✗ Demo failed: {exc}", file=sys.stderr)
            import traceback

            traceback.print_exc()
            return 1
        finally:
            if server_proc is not None:
                print("Stopping server …")
                _stop_server(server_proc)
            if mock_ollama is not None:
                mock_ollama.shutdown()
                mock_ollama.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
