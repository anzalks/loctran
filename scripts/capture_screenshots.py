#!/usr/bin/env python3
# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Capture end-to-end Loctran translation workflow screenshots for documentation."""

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

CYCLE_SOURCES = [
    "app_home.png",
    "pdf_uploaded.png",
    "translation_configured.png",
    "translation_in_progress.png",
    "translation_complete.png",
]

CYCLE_LABELS = [
    "1. Home",
    "2. PDF Loaded",
    "3. Configured",
    "4. In Progress",
    "5. Complete",
]

# French text for sample PDF content
FRENCH_TEXT = """Paris, la Capitale

Paris est la capitale de la France et la plus grande ville du pays.
Fondée il y a plus de 2000 ans sur les rives de la Seine, Paris s'est
développée en devenant un centre majeur de politique, d'art et de
culture. La ville est célèbre pour ses monuments emblématiques comme
la Tour Eiffel, la Cathédrale Notre-Dame et le Musée du Louvre.

Chaque année, des millions de visiteurs viennent découvrir la beauté
de Paris et son riche patrimoine historique. La vie quotidienne à Paris
offre un mélange unique de tradition et de modernité, où les cafés
historiques côtoient les restaurants contemporains et les boutiques
branchées.
"""

_FR_EN_PHRASES: tuple[tuple[str, str], ...] = (
    ("Paris, la Capitale", "Paris, the Capital"),
    (
        "Paris est la capitale de la France et la plus grande ville du pays.",
        "Paris is the capital of France and the largest city in the country.",
    ),
    (
        "Fondée il y a plus de 2000 ans sur les rives de la Seine",
        "Founded over 2,000 years ago on the banks of the Seine",
    ),
    (
        "Fondee il y a plus de 2000 ans sur les rives de la Seine",
        "Founded over 2,000 years ago on the banks of the Seine",
    ),
    (
        "Paris s'est développée en devenant un centre majeur de politique, d'art et de culture.",
        "Paris grew into a major center of politics, art, and culture.",
    ),
    (
        "développée en devenant un centre majeur de politique, d'art et de",
        "grew into a major center of politics, art, and",
    ),
    (
        "La ville est célèbre pour ses monuments emblématiques comme",
        "The city is renowned for iconic landmarks such as",
    ),
    (
        "la Tour Eiffel, la Cathédrale Notre-Dame et le Musée du Louvre.",
        "the Eiffel Tower, Notre-Dame Cathedral, and the Louvre Museum.",
    ),
    (
        "Chaque année, des millions de visiteurs viennent découvrir la beauté",
        "Every year, millions of visitors come to discover the beauty",
    ),
    (
        "de Paris et son riche patrimoine historique.",
        "of Paris and its rich historical heritage.",
    ),
    (
        "La vie quotidienne à Paris",
        "Daily life in Paris",
    ),
    (
        "offre un mélange unique de tradition et de modernité, où les cafés",
        "offers a distinct blend of tradition and modernity, where historic cafes",
    ),
    (
        "historiques côtoient les restaurants contemporains et les boutiques branchées.",
        "stand alongside contemporary restaurants and vibrant boutiques.",
    ),
    (
        "historiques côtoient les restaurants contemporains et les boutiques",
        "stand alongside contemporary restaurants and vibrant boutiques",
    ),
    ("branchées.", "and local shops."),
    ("culture.", "culture."),
)


def _mock_translate_french_to_english(source: str) -> str:
    """Deterministic French-to-English translation for the sample Paris document."""
    cleaned = re.sub(r"\s+", " ", source).strip()
    if not cleaned:
        return "Translated text."

    lower = cleaned.lower()
    if "paris" in lower and "capitale" in lower and len(cleaned) < 32:
        return "Paris, the Capital"
    if "plus grande ville" in lower and "monuments" in lower:
        return (
            "Paris is the capital of France and the largest city in the country. "
            "Founded over 2,000 years ago on the banks of the Seine, Paris grew into "
            "a major center of politics, art, and culture. The city is renowned for "
            "its iconic landmarks such as the Eiffel Tower, Notre-Dame Cathedral, "
            "and the Louvre Museum."
        )
    if "millions de visiteurs" in lower or "patrimoine historique" in lower:
        return (
            "Every year, millions of visitors come to discover the beauty of Paris "
            "and its rich historical heritage. Daily life in Paris offers a distinct "
            "blend of tradition and modernity, where historic cafes stand alongside "
            "contemporary restaurants and vibrant boutiques."
        )

    out = cleaned
    for fr, en in _FR_EN_PHRASES:
        out = re.sub(re.escape(fr), en, out, flags=re.IGNORECASE)
    return out


def _ocr_base64_crop(img_ref: str) -> str:
    """Run local Tesseract on a base64 or path crop for mock glm-ocr responses."""
    try:
        import pytesseract  # type: ignore
        from PIL import Image

        if len(img_ref) < 512 and os.path.exists(img_ref):
            img = Image.open(img_ref)
        else:
            raw = base64.b64decode(img_ref)
            img = Image.open(io.BytesIO(raw))
        for cfg in ("--psm 6", "--psm 7"):
            try:
                txt = pytesseract.image_to_string(img, lang="fra", config=cfg).strip()
            except Exception:
                txt = pytesseract.image_to_string(img, config=cfg).strip()
            if txt:
                return txt
        return "Paris, la Capitale"
    except Exception:
        return "Paris, la Capitale"


class _MockOllamaHandler(BaseHTTPRequestHandler):
    """Lightweight in-process mock Ollama server when live Ollama is unavailable."""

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
            model = str(body.get("model", "")).lower()
            messages = body.get("messages", []) or []

            # Vision OCR call
            for msg in messages:
                imgs = msg.get("images") if isinstance(msg, dict) else None
                if imgs:
                    ocr_text = _ocr_base64_crop(str(imgs[0]))
                    self._send_json(
                        {
                            "model": body.get("model", "glm-ocr:latest"),
                            "created_at": "2026-05-01T00:00:00Z",
                            "message": {"role": "assistant", "content": ocr_text},
                            "done": True,
                        }
                    )
                    return

            # Translation LLM call — add brief delay so progress bar is captured mid-run
            time.sleep(0.55)
            user_content = ""
            for msg in reversed(messages):
                if isinstance(msg, dict) and msg.get("role") == "user":
                    user_content = str(msg.get("content", ""))
                    break

            if (
                "translategemma" in model
                or "Reply with ONLY the translation" in user_content
            ):
                parts = user_content.split(":\n", 1)
                src_text = parts[1] if len(parts) == 2 else user_content
                reply = _mock_translate_french_to_english(src_text)
            else:
                # JSON batch array fallback
                arr_match = re.search(r"\[[\s\S]*\]", user_content)
                reply_items = []
                if arr_match:
                    try:
                        items = json.loads(arr_match.group(0))
                        for it in items:
                            orig = str(it.get("original", ""))
                            reply_items.append(
                                {
                                    "id": it.get("id", 0),
                                    "original": orig,
                                    "translation": _mock_translate_french_to_english(
                                        orig
                                    ),
                                }
                            )
                    except Exception:
                        pass
                reply = json.dumps(reply_items) if reply_items else "Translated text."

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
    """Return True only if 127.0.0.1:11434 is running with translategemma & glm-ocr."""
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
        has_trans = any("translategemma" in n for n in names)
        has_ocr = any("glm-ocr" in n for n in names)
        return has_trans and has_ocr
    except Exception:
        return False


def _start_mock_ollama() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockOllamaHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def _find_free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _load_unicode_fonts() -> tuple[Any, Any]:
    """Load Unicode-capable bold and regular TrueType fonts across macOS/Linux/Windows."""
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
    title_font = None
    body_font = None
    for path in bold_candidates:
        try:
            title_font = ImageFont.truetype(path, 56)
            break
        except OSError:
            continue
    for path in reg_candidates:
        try:
            body_font = ImageFont.truetype(path, 38)
            break
        except OSError:
            continue
    if title_font is None:
        title_font = ImageFont.load_default(56)
    if body_font is None:
        body_font = ImageFont.load_default(38)
    return title_font, body_font


def generate_french_pdf(output_path: Path) -> None:
    """Generate a French PDF using Pillow (renders text to image, saves as PDF)."""
    from PIL import Image, ImageDraw

    width, height = 2480, 3508  # A4 at ~300 DPI
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    title_font, body_font = _load_unicode_fonts()

    y = 200
    draw.text((200, y), "Paris, la Capitale", fill="black", font=title_font)
    y += 100

    for line in FRENCH_TEXT.split("\n"):
        stripped = line.strip()
        if stripped and stripped != "Paris, la Capitale":
            draw.text((200, y), stripped, fill="black", font=body_font)
            y += 52
        elif not stripped:
            y += 30
        if y > height - 200:
            break

    img.save(str(output_path), "PDF", resolution=300.0)


def wait_for_health(base_url: str, timeout_seconds: float = 30.0) -> None:
    """Poll health endpoint until server is ready."""
    health_url = f"{base_url}/health"
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.25)
    raise TimeoutError(f"Timed out waiting for health endpoint: {health_url}")


def stop_server(proc: subprocess.Popen[bytes]) -> None:
    """Send SIGTERM to server and wait for clean exit."""
    if proc.poll() is not None:
        return

    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=10)
        return
    except subprocess.TimeoutExpired:
        proc.terminate()

    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _frame_ui_card(
    png_path: Path, target_w: int = 1520, target_h: int = 1140, pad: int = 64
) -> None:
    """Tightly frame the rendered UI window onto a uniform ambient canvas."""
    from PIL import Image, ImageChops

    with Image.open(png_path) as raw_im:
        im = raw_im.convert("RGB")
    bg_color = im.getpixel((4, 4))
    bg = Image.new("RGB", im.size, bg_color)
    diff = (
        ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 3 else 0)
    )
    bbox = diff.getbbox()
    if bbox is None:
        return
    x0 = max(0, bbox[0] - 24)
    y0 = max(0, bbox[1] - 24)
    x1 = min(im.width, bbox[2] + 24)
    y1 = min(im.height, bbox[3] + 24)
    crop = im.crop((x0, y0, x1, y1))

    avail_w = target_w - 2 * pad
    avail_h = target_h - 2 * pad
    scale = min(avail_w / crop.width, avail_h / crop.height, 1.08)
    new_w = max(1, round(crop.width * scale))
    new_h = max(1, round(crop.height * scale))
    if (new_w, new_h) != crop.size:
        crop = crop.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGB", (target_w, target_h), bg_color)
    ox = (target_w - new_w) // 2
    oy = (target_h - new_h) // 2
    canvas.paste(crop, (ox, oy))
    canvas.save(png_path, "PNG", optimize=True)


def _launch_chromium(playwright_obj: Any) -> Any:
    """Launch Playwright Chromium, falling back to local Chrome channel if needed."""
    try:
        return playwright_obj.chromium.launch(headless=True)
    except Exception:
        return playwright_obj.chromium.launch(headless=True, channel="chrome")


def capture_workflow(
    base_url: str, output_dir: Path, pdf_path: Path, save_dir: Path
) -> None:
    """Run the end-to-end translation workflow and capture the 6 core screenshots."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required. Install with: pip install '.[dev]' and "
            "run: python -m playwright install chromium"
        ) from exc

    output_dir.mkdir(parents=True, exist_ok=True)
    save_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        context = browser.new_context(
            viewport={"width": 1280, "height": 840},
            device_scale_factor=2,
            color_scheme="light",
        )
        page = context.new_page()

        try:

            def handle_route(route: Any) -> None:
                if "/choose_folder" in route.request.url:
                    response_body = json.dumps({"path": str(save_dir)}).encode("utf-8")
                    route.fulfill(
                        status=200,
                        headers={"Content-Type": "application/json"},
                        body=response_body,
                    )
                else:
                    route.continue_()

            page.route("**/*", handle_route)

            # Navigate to app
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_timeout(500)

            # Screenshot 1: App home
            page.screenshot(path=str(output_dir / "app_home.png"), full_page=False)
            print("Captured app_home.png")

            # Click Translator
            page.get_by_text("Translator", exact=True).click()
            page.wait_for_selector("#upload-section", state="visible")
            page.wait_for_timeout(400)

            # Upload PDF via file input
            file_input = page.locator("#file-input")
            file_input.set_input_files(str(pdf_path))
            page.wait_for_timeout(500)

            # Screenshot 2: PDF loaded
            page.screenshot(path=str(output_dir / "pdf_uploaded.png"), full_page=False)
            print("Captured pdf_uploaded.png")

            # Configure source language (French -> English) and models
            page.locator("#source-lang-select").select_option("fr")
            page.locator("#lang-select").select_option("English")

            translate_model_sel = page.locator("#translate-model")
            translate_model_sel.wait_for(state="visible", timeout=5000)
            options = page.locator("#translate-model option")
            found_translate = False
            for i in range(options.count()):
                text = (options.nth(i).text_content() or "").strip()
                if "translategemma" in text.lower():
                    translate_model_sel.select_option(text)
                    found_translate = True
                    break
            if not found_translate and options.count() > 0:
                translate_model_sel.select_option(index=0)

            ai_ocr_checkbox = page.locator("#ai-ocr-checkbox")
            if not ai_ocr_checkbox.is_checked():
                ai_ocr_checkbox.click()
                page.wait_for_timeout(250)

            vision_model_sel = page.locator("#vision-model")
            vision_model_sel.wait_for(state="visible", timeout=5000)
            v_options = page.locator("#vision-model option")
            found_vision = False
            for i in range(v_options.count()):
                text = (v_options.nth(i).text_content() or "").strip()
                if "glm-ocr" in text.lower():
                    vision_model_sel.select_option(text)
                    found_vision = True
                    break
            if not found_vision and v_options.count() > 0:
                vision_model_sel.select_option(index=0)

            page.wait_for_timeout(350)

            # Screenshot 3: Translation configured
            page.screenshot(
                path=str(output_dir / "translation_configured.png"), full_page=False
            )
            print("Captured translation_configured.png")

            # Start translation
            page.locator("#start-btn").click()

            # Wait for active 4-stage progress card and non-zero mid-pipeline progress
            page.wait_for_selector(
                "#progress-section.active", state="visible", timeout=15000
            )
            captured_progress = False
            poll_deadline = time.time() + 15.0
            while time.time() < poll_deadline:
                if not page.locator("#progress-section.active").is_visible():
                    break
                pct_txt = (
                    page.locator("#progress-percent").text_content() or "0%"
                ).strip()
                try:
                    pct_val = int(pct_txt.rstrip("%"))
                except ValueError:
                    pct_val = 0
                if 35 <= pct_val < 100:
                    page.wait_for_timeout(180)
                    if page.locator("#progress-section.active").is_visible():
                        page.screenshot(
                            path=str(output_dir / "translation_in_progress.png"),
                            full_page=False,
                        )
                        print(f"Captured translation_in_progress.png ({pct_val}%)")
                        captured_progress = True
                    break
                page.wait_for_timeout(120)

            if (
                not captured_progress
                and page.locator("#progress-section.active").is_visible()
            ):
                page.screenshot(
                    path=str(output_dir / "translation_in_progress.png"),
                    full_page=False,
                )
                print("Captured translation_in_progress.png")

            # Wait for completion card (#result-section.active)
            page.wait_for_selector(
                "#result-section.active", state="visible", timeout=300000
            )
            page.wait_for_timeout(350)

            # Screenshot 5: Completed Web UI card
            page.screenshot(
                path=str(output_dir / "translation_complete.png"), full_page=False
            )
            print("Captured translation_complete.png")

            # Screenshot 6: Generated side-by-side HTML overlay report (result.png)
            try:
                with page.context.expect_page(timeout=10000) as new_page_info:
                    page.click("#result-link")
                report_page = new_page_info.value
                report_page.wait_for_load_state("networkidle")
            except Exception:
                href = page.get_attribute("#result-link", "href")
                if not href:
                    raise RuntimeError("Result link is missing; cannot capture report")
                report_url = urljoin(base_url, href)
                page.goto(report_url, wait_until="networkidle")
                report_page = page

            report_page.set_viewport_size({"width": 1080, "height": 810})
            report_page.wait_for_timeout(800)
            report_page.screenshot(path=str(output_dir / "result.png"), full_page=False)
            print("Captured result.png")

            for ui_name in CYCLE_SOURCES:
                ui_shot = output_dir / ui_name
                if ui_shot.is_file():
                    _frame_ui_card(ui_shot)

        finally:
            context.close()
            browser.close()


EXTENDED_SHOTS = (
    "setup_wizard.png",
    "model_downloader.png",
    "multifile_merge.png",
    "converter_merge.png",
)


def generate_survey_png(output_path: Path) -> None:
    """Generate a synthetic flat-colour floor-plan diagram PNG (no real data)."""
    from PIL import Image, ImageDraw

    _title_font, body_font = _load_unicode_fonts()
    img = Image.new("RGB", (1600, 1200), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((120, 160, 1480, 1080), outline="#3F3552", width=8)
    draw.line((700, 160, 700, 1080), fill="#3F3552", width=6)
    draw.line((120, 620, 700, 620), fill="#3F3552", width=6)
    draw.rectangle((820, 300, 1360, 560), fill="#E4DFEC", outline="#6B5A8E", width=4)
    draw.text((160, 70), "Plan du rez-de-chaussee", fill="#241E30", font=body_font)
    draw.text((180, 360), "Accueil", fill="#241E30", font=body_font)
    draw.text((180, 820), "Archives", fill="#241E30", font=body_font)
    draw.text((860, 400), "Salle de lecture", fill="#241E30", font=body_font)
    img.save(str(output_path), "PNG", optimize=True)


def _route_json(route: Any, payload: dict[str, Any]) -> None:
    route.fulfill(
        status=200,
        headers={"Content-Type": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
    )


def capture_extended_views(base_url: str, output_dir: Path, fixtures_dir: Path) -> None:
    """Capture setup, model-download, and multi-file merge screenshots."""
    from playwright.sync_api import sync_playwright

    fixtures_dir.mkdir(parents=True, exist_ok=True)
    guide_1 = fixtures_dir / "paris_guide_01.pdf"
    guide_2 = fixtures_dir / "paris_guide_02.pdf"
    survey_1 = fixtures_dir / "site_survey_01.pdf"
    survey_2 = fixtures_dir / "site_survey_02.png"
    for pdf in (guide_1, guide_2, survey_1):
        generate_french_pdf(pdf)
    generate_survey_png(survey_2)

    with sync_playwright() as p:
        browser = _launch_chromium(p)
        context = browser.new_context(
            viewport={"width": 1280, "height": 840},
            device_scale_factor=2,
            color_scheme="light",
        )
        page = context.new_page()

        def handle_route(route: Any) -> None:
            url = route.request.url
            # Deterministic mid-download state for the model downloader screenshot
            if "/api/pull-model" in url:
                _route_json(route, {"status": "pulling"})
                return
            if "/api/pull-status/" in url:
                _route_json(
                    route,
                    {
                        "status": "pulling",
                        "percent": 36,
                        "completed": 2_916_000_000,
                        "total": 8_100_000_000,
                        "detail": "Downloading translategemma:12b \u2014 2.9 GB / 8.1 GB (36%)",
                    },
                )
                return
            route.continue_()

        pull_route_pattern = re.compile(r".*/api/pull-(?:model|status/.+)$")
        page.route(pull_route_pattern, handle_route)

        try:
            page.goto(base_url, wait_until="networkidle")
            page.wait_for_timeout(400)

            # 7. System Setup modal opened from the Home page toolbar
            page.locator("#toolbar-setup-btn").click()
            page.wait_for_selector("#setup-wizard", state="visible", timeout=3000)
            page.wait_for_function(
                "() => !(document.getElementById('sd-tesseract').textContent || '')"
                ".includes('Checking')",
                timeout=10000,
            )
            page.wait_for_timeout(300)
            page.screenshot(path=str(output_dir / "setup_wizard.png"), full_page=True)
            print("Captured setup_wizard.png")

            # 8. Model downloader reached via the Setup shortcut
            page.locator("#setup-open-models-btn").click()
            page.wait_for_selector(
                "#model-manager-panel", state="visible", timeout=5000
            )
            page.wait_for_selector(".model-preset-row", timeout=5000)
            page.wait_for_timeout(400)
            dl_btn = page.locator(
                '.model-download-btn[data-model="translategemma:12b"]'
            )
            if dl_btn.count() == 0:
                dl_btn = page.locator(".model-download-btn").first
            dl_btn.click()
            page.wait_for_selector(
                "#model-pull-progress", state="visible", timeout=5000
            )
            page.wait_for_function(
                "() => (document.getElementById('model-pull-text').textContent || '')"
                ".includes('%')",
                timeout=5000,
            )
            page.locator("#custom-model-input").evaluate("el => el.blur()")
            page.wait_for_timeout(350)
            page.screenshot(
                path=str(output_dir / "model_downloader.png"), full_page=True
            )
            print("Captured model_downloader.png")

            # 9. Translator multi-file queue with one-click merge + Output Name
            page.unroute(pull_route_pattern)
            page.goto(base_url, wait_until="networkidle")
            page.get_by_text("Translator", exact=True).click()
            page.wait_for_selector("#upload-section", state="visible")
            page.locator("#translate-model").wait_for(state="visible", timeout=5000)
            page.locator("#file-input").set_input_files([str(guide_1), str(guide_2)])
            page.wait_for_selector("#file-queue", state="visible", timeout=5000)
            page.locator("#source-lang-select").select_option("fr")
            page.locator("#lang-select").select_option("English")
            page.locator("#merge-files-checkbox").check()
            page.wait_for_timeout(450)
            page.screenshot(
                path=str(output_dir / "multifile_merge.png"), full_page=True
            )
            print("Captured multifile_merge.png")

            # 10. Converter mixed PDF + image merge into one PDF
            page.locator(".segmented-btn:has-text('Converter')").click()
            page.wait_for_selector("#converter-controls", state="visible", timeout=5000)
            page.locator("#file-input").set_input_files([str(survey_1), str(survey_2)])
            page.wait_for_selector("#file-queue", state="visible", timeout=5000)
            page.locator("#size-input").fill("2")
            page.locator("#size-unit").select_option("MB")
            page.locator("#merge-files-checkbox").check()
            page.locator("#size-input").evaluate("el => el.blur()")
            page.wait_for_timeout(450)
            page.screenshot(
                path=str(output_dir / "converter_merge.png"), full_page=True
            )
            print("Captured converter_merge.png")

            for shot_name in EXTENDED_SHOTS:
                shot = output_dir / shot_name
                if shot.is_file():
                    _frame_ui_card(shot)
        finally:
            context.close()
            browser.close()


def compose_cycle_image(output_dir: Path) -> None:
    """Compose a 5-panel translation cycle image from existing screenshots."""
    from PIL import Image, ImageDraw, ImageFont

    source_paths = [output_dir / name for name in CYCLE_SOURCES]
    for source in source_paths:
        if not source.exists():
            raise FileNotFoundError(f"Missing source screenshot: {source}")

    padding = 24
    gap = 12
    label_height = 24
    label_margin_top = 8
    bg_color = "#ffffff"
    text_color = "#333333"
    font_size = 13

    images = [Image.open(path).convert("RGB") for path in source_paths]
    try:
        target_height = min(img.height for img in images)
        scaled_images = []
        for img in images:
            scaled_width = round(img.width * (target_height / img.height))
            scaled_images.append(
                img.resize((scaled_width, target_height), Image.Resampling.LANCZOS)
            )

        content_width = sum(img.width for img in scaled_images) + gap * (
            len(scaled_images) - 1
        )
        canvas_width = content_width + (2 * padding)
        canvas_height = (2 * padding) + target_height + label_margin_top + label_height

        canvas = Image.new("RGB", (canvas_width, canvas_height), color=bg_color)
        draw = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.truetype("DejaVuSans.ttf", font_size)
        except OSError:
            font = ImageFont.load_default()

        x = padding
        y_image = padding
        y_label = y_image + target_height + label_margin_top
        for idx, img in enumerate(scaled_images):
            canvas.paste(img, (x, y_image))
            label = CYCLE_LABELS[idx]
            label_bbox = draw.textbbox((0, 0), label, font=font)
            label_width = label_bbox[2] - label_bbox[0]
            label_x = x + (img.width - label_width) // 2
            draw.text((label_x, y_label), label, fill=text_color, font=font)
            x += img.width + gap

        composite_path = output_dir / "translation_cycle.png"
        canvas.save(composite_path)
        print(f"Captured {composite_path.name}")
    finally:
        for img in images:
            img.close()


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Capture end-to-end Loctran translation workflow screenshots."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Server host")
    parser.add_argument("--port", default=8766, type=int, help="Preferred server port")
    parser.add_argument(
        "--output-dir",
        default="docs/screenshots",
        type=Path,
        help="Directory to write screenshots",
    )
    parser.add_argument(
        "--compose-cycle",
        action="store_true",
        help="Also generate composite translation_cycle.png",
    )
    return parser.parse_args()


def main() -> int:
    """Main entry point."""
    args = parse_args()
    port = _find_free_port(args.port)
    base_url = f"http://{args.host}:{port}"
    args.output_dir.mkdir(parents=True, exist_ok=True)

    mock_ollama: ThreadingHTTPServer | None = None
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    if not env.get("OLLAMA_HOST") and not _live_ollama_has_models():
        mock_ollama, mock_url = _start_mock_ollama()
        env["OLLAMA_HOST"] = mock_url
        print(f"Started in-process mock Ollama server at {mock_url}")

    with tempfile.TemporaryDirectory(prefix="loctran_shots_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        env.setdefault("LOCTRAN_HOME", str(tmp_root / "home"))
        pdf_path = tmp_root / "paris_sample_fr.pdf"
        save_dir = tmp_root / "outputs"

        print("Generating French sample PDF...")
        generate_french_pdf(pdf_path)

        print(f"Starting Loctran server on {base_url}...")
        server_cmd = [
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
        ]
        server_proc = subprocess.Popen(
            server_cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

        try:
            wait_for_health(base_url)
            print("Server healthy; capturing workflow screenshots...")
            capture_workflow(base_url, args.output_dir, pdf_path, save_dir)
            capture_extended_views(base_url, args.output_dir, tmp_root / "fixtures")
            if args.compose_cycle:
                compose_cycle_image(args.output_dir)
            print(f"All 10 screenshots saved to {args.output_dir}")
            return 0
        except Exception as exc:
            print(f"Screenshot capture failed: {exc}", file=sys.stderr)
            if server_proc.stdout is not None:
                output = server_proc.stdout.read1(3000).decode(errors="replace")  # type: ignore[attr-defined]
                if output:
                    print(f"Server output:\n{output}", file=sys.stderr)
            return 1
        finally:
            stop_server(server_proc)
            if mock_ollama is not None:
                mock_ollama.shutdown()
                mock_ollama.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
