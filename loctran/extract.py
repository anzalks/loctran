from __future__ import annotations

import argparse
import bisect
import concurrent.futures
import html
import json
import logging
import math
import os
import re
import shutil
import tempfile
import traceback
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from loctran.exceptions import DependencyError, ExtractionError

try:
    from langdetect import DetectorFactory, LangDetectException, detect_langs  # type: ignore

    DetectorFactory.seed = 0  # F1.16: deterministic language detection
except ImportError:

    class LangDetectError(Exception):
        pass

    LangDetectException = LangDetectError  # type: ignore

    def detect_langs(_text: str) -> list[Any]:
        raise LangDetectException(
            "langdetect is not installed. Install with: pip install loctran"
        )


logger = logging.getLogger("loctran.extract")

# Suppress pdfplumber warnings
logging.getLogger("pdfminer").setLevel(logging.ERROR)


# --- SYSTEM PATHS ---  (F1.21: added Windows paths)
POSSIBLE_TESSERACT_PATHS = [
    "/opt/homebrew/bin/tesseract",
    "/usr/local/bin/tesseract",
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
]

# F1.12: shared Ollama request timeout (seconds)
_OLLAMA_TIMEOUT = int(os.getenv("LOCTRAN_OLLAMA_TIMEOUT", "120"))

# F1.2: ISO 639-1/BCP-47 & display-name → Tesseract language code mapping
TESSERACT_LANG_MAP: dict[str, str] = {
    "ja": "jpn",
    "zh": "chi_sim",
    "zh-cn": "chi_sim",
    "zh-hans": "chi_sim",
    "zh-tw": "chi_tra",
    "zh-hant": "chi_tra",
    "ko": "kor",
    "ar": "ara",
    "hi": "hin",
    "bn": "ben",
    "ta": "tam",
    "te": "tel",
    "ml": "mal",
    "kn": "kan",
    "gu": "guj",
    "pa": "pan",
    "or": "ori",
    "si": "sin",
    "my": "mya",
    "km": "khm",
    "lo": "lao",
    "ka": "kat",
    "hy": "hye",
    "am": "amh",
    "mr": "mar",
    "ne": "nep",
    "ur": "urd",
    "he": "heb",
    "iw": "heb",
    "el": "ell",
    "ru": "rus",
    "fr": "fra",
    "de": "deu",
    "es": "spa",
    "it": "ita",
    "pt": "por",
    "nl": "nld",
    "pl": "pol",
    "tr": "tur",
    "vi": "vie",
    "th": "tha",
    "uk": "ukr",
    "cs": "ces",
    "sv": "swe",
    "da": "dan",
    "fi": "fin",
    "nb": "nor",
    "no": "nor",
    "id": "ind",
    "fa": "fas",
    "en": "eng",
}

_DISPLAY_LANG_TO_TESSERACT: dict[str, str] = {
    "arabic": "ara",
    "amharic": "amh",
    "armenian": "hye",
    "bengali": "ben",
    "burmese": "mya",
    "chinese": "chi_sim",
    "chinese (simplified)": "chi_sim",
    "simplified chinese": "chi_sim",
    "chinese (traditional)": "chi_tra",
    "traditional chinese": "chi_tra",
    "czech": "ces",
    "danish": "dan",
    "dutch": "nld",
    "english": "eng",
    "finnish": "fin",
    "french": "fra",
    "georgian": "kat",
    "german": "deu",
    "greek": "ell",
    "gujarati": "guj",
    "hebrew": "heb",
    "hindi": "hin",
    "indonesian": "ind",
    "italian": "ita",
    "japanese": "jpn",
    "kannada": "kan",
    "khmer": "khm",
    "korean": "kor",
    "lao": "lao",
    "malayalam": "mal",
    "marathi": "mar",
    "nepali": "nep",
    "norwegian": "nor",
    "odia": "ori",
    "oriya": "ori",
    "persian": "fas",
    "polish": "pol",
    "portuguese": "por",
    "punjabi": "pan",
    "russian": "rus",
    "sinhala": "sin",
    "sinhalese": "sin",
    "spanish": "spa",
    "swedish": "swe",
    "tamil": "tam",
    "telugu": "tel",
    "thai": "tha",
    "turkish": "tur",
    "ukrainian": "ukr",
    "urdu": "urd",
    "vietnamese": "vie",
}

_OSD_SCRIPT_TO_TESSERACT: dict[str, str] = {
    "Devanagari": "hin",
    "Arabic": "ara",
    "Han": "chi_sim",
    "Japanese": "jpn",
    "Hangul": "kor",
    "Cyrillic": "rus",
    "Bengali": "ben",
    "Tamil": "tam",
    "Telugu": "tel",
    "Malayalam": "mal",
    "Kannada": "kan",
    "Gujarati": "guj",
    "Gurmukhi": "pan",
    "Oriya": "ori",
    "Sinhala": "sin",
    "Myanmar": "mya",
    "Khmer": "khm",
    "Lao": "lao",
    "Georgian": "kat",
    "Armenian": "hye",
    "Ethiopic": "amh",
    "Thai": "tha",
    "Hebrew": "heb",
    "Greek": "ell",
}

_KNOWN_TESSERACT_CODES: frozenset[str] = frozenset(TESSERACT_LANG_MAP.values())


def _missing_dependency_error(module_name: str, extra_name: str) -> DependencyError:
    install_hint = (
        "pip install loctran"
        if extra_name in ("ocr",)
        else f"pip install loctran[{extra_name}]"
    )
    return DependencyError(
        f"Missing optional dependency '{module_name}'. Install with: {install_hint}"
    )


def _get_pytesseract() -> Any:
    try:
        import pytesseract  # type: ignore
    except ImportError as exc:
        raise _missing_dependency_error("pytesseract", "ocr") from exc
    return pytesseract


def _get_pdfplumber() -> Any:
    try:
        import pdfplumber  # type: ignore
    except ImportError as exc:
        raise _missing_dependency_error("pdfplumber", "ocr") from exc
    return pdfplumber


def _get_pdfium() -> Any:
    try:
        import pypdfium2 as pdfium  # type: ignore
    except ImportError as exc:
        raise _missing_dependency_error("pypdfium2", "ocr") from exc
    return pdfium


def _get_ollama() -> Any:
    try:
        import ollama  # type: ignore
    except ImportError as exc:
        raise DependencyError(
            "Missing optional dependency 'ollama'. Install with: pip install loctran"
        ) from exc
    return ollama


def _get_cv2() -> Any:
    # F1.19: corrected package name and extra reference (now used by F1.3)
    try:
        import cv2  # type: ignore
    except ImportError as exc:
        raise _missing_dependency_error("opencv-python-headless", "preprocess") from exc
    return cv2


def _get_pillow_image() -> Any:
    try:
        from PIL import Image  # type: ignore
    except ImportError as exc:
        raise DependencyError(
            "Missing optional dependency 'Pillow'. Install with: pip install loctran"
        ) from exc
    return Image


_OLLAMA_CLIENTS: dict[tuple[str, int], Any] = {}


def _get_ollama_client(timeout: int | None = None) -> Any:
    """Return a cached ollama.Client with an explicit request timeout (F1.12/F3.1)."""
    ollama = _get_ollama()
    t = timeout if timeout is not None else _OLLAMA_TIMEOUT
    key = (os.getenv("OLLAMA_HOST", ""), t)
    cached = _OLLAMA_CLIENTS.get(key)
    if isinstance(cached, tuple) and len(cached) == 2 and cached[0] is ollama:
        return cached[1]
    client = ollama.Client(timeout=t)
    _OLLAMA_CLIENTS[key] = (ollama, client)
    return client


def _configure_tesseract_path() -> Any:
    pytesseract = _get_pytesseract()
    tess_path = shutil.which("tesseract")
    if tess_path:
        pytesseract.pytesseract.tesseract_cmd = tess_path
    else:
        for path in POSSIBLE_TESSERACT_PATHS:
            if os.path.exists(path):
                pytesseract.pytesseract.tesseract_cmd = path
                break
    return pytesseract


def check_dependencies() -> bool:
    missing = []
    pytesseract = _configure_tesseract_path()
    if not shutil.which("tesseract") and not os.path.exists(
        pytesseract.pytesseract.tesseract_cmd
    ):
        missing.append("tesseract (brew install tesseract tesseract-lang)")
    if missing:
        logger.error("CRITICAL: Missing system dependencies:")
        for tool in missing:
            logger.error("   - %s", tool)
        return False
    return True


def _get_tesseract_langs() -> set[str]:
    """Return the set of language packs installed for the configured Tesseract binary."""
    try:
        pytesseract = _configure_tesseract_path()
        langs = pytesseract.get_languages(config="")
        return set(langs)
    except Exception:
        return {"eng"}


def _iso_to_tesseract_lang(iso_code: str) -> str | None:
    """Map an ISO 639-1 code, display language name, Tesseract code, or '+'-joined combo."""
    raw = iso_code.strip().lower()
    if not raw:
        return None
    if "+" in raw:
        parts = [p.strip() for p in raw.split("+") if p.strip()]
        if not parts:
            return None
        mapped_parts: list[str] = []
        for part in parts:
            mp = _iso_to_tesseract_lang(part)
            if mp is None:
                return None
            if mp not in mapped_parts:
                mapped_parts.append(mp)
        return "+".join(mapped_parts)
    if raw in _DISPLAY_LANG_TO_TESSERACT:
        return _DISPLAY_LANG_TO_TESSERACT[raw]
    if raw in _KNOWN_TESSERACT_CODES:
        return raw
    normalized = raw.replace("_", "-")
    if normalized in TESSERACT_LANG_MAP:
        return TESSERACT_LANG_MAP[normalized]
    # Try prefix match (e.g. "zh" → chi_sim)
    prefix = normalized.split("-")[0]
    return TESSERACT_LANG_MAP.get(prefix)


def _with_english_bilingual(mapped: str, installed: set[str]) -> str:
    """Combine a non-English Tesseract pack with +eng when eng is installed."""
    if mapped != "eng" and "eng" in installed and "+" not in mapped:
        return f"{mapped}+eng"
    return mapped


def _get_pdfium_page_size(page: Any) -> tuple[float, float]:
    """Return (width, height) in PDF points from a pypdfium2 PdfPage or mock."""
    get_size = getattr(page, "get_size", None)
    if callable(get_size):
        sz = get_size()
        if (
            isinstance(sz, tuple)
            and len(sz) == 2
            and isinstance(sz[0], (int, float))
            and isinstance(sz[1], (int, float))
        ):
            return float(sz[0]), float(sz[1])
    get_w = getattr(page, "get_width", None)
    get_h = getattr(page, "get_height", None)
    if callable(get_w) and callable(get_h):
        pw, ph = get_w(), get_h()
        if isinstance(pw, (int, float)) and isinstance(ph, (int, float)):
            return float(pw), float(ph)
    return float(getattr(page, "width", 612.0)), float(getattr(page, "height", 792.0))


def _get_char_font_size(textpage: Any, idx: int) -> float:
    """Resolve character font size in PDF points from a PdfTextPage or mock."""
    fn = getattr(textpage, "get_font_size", None)
    if callable(fn):
        try:
            val = fn(idx)
            if isinstance(val, (int, float)) and val > 0:
                return float(val)
        except Exception:
            pass
    get_textobj = getattr(textpage, "get_textobj", None)
    if callable(get_textobj):
        try:
            tobj = get_textobj(idx)
            if tobj is not None and hasattr(tobj, "get_font_size"):
                raw_fs = tobj.get_font_size()
                if isinstance(raw_fs, (int, float)) and raw_fs > 0:
                    fs = float(raw_fs)
                    get_mat = getattr(tobj, "get_matrix", None)
                    if callable(get_mat):
                        mat = get_mat()
                        mc = getattr(mat, "c", None)
                        md = getattr(mat, "d", None)
                        if isinstance(mc, (int, float)) and isinstance(
                            md, (int, float)
                        ):
                            mscale = math.hypot(float(mc), float(md))
                            if mscale > 0:
                                fs *= mscale
                    return fs
        except Exception:
            pass
    try:
        pdfium = _get_pdfium()
        raw = getattr(pdfium, "raw", None)
        if raw is not None and hasattr(raw, "FPDFText_GetFontSize"):
            val = raw.FPDFText_GetFontSize(textpage, idx)
            if isinstance(val, (int, float)) and val > 0:
                return float(val)
    except Exception:
        pass
    return 0.0


def _extract_digital_words_pdfium(
    page: Any, pdf_w: float, pdf_h: float
) -> tuple[
    str,
    list[dict[str, Any]],
    list[tuple[float, float, float, float, float]],
]:
    """Extract full text, word dicts, and per-char boxes using native pypdfium2."""
    textpage = page.get_textpage()
    try:
        full_text = textpage.get_text_range() or ""
        raw_count = textpage.count_chars()
        n_chars = (
            int(raw_count) if isinstance(raw_count, (int, float)) else len(full_text)
        )
        if n_chars <= 0 and full_text:
            n_chars = len(full_text)

        direct_index = len(full_text) == n_chars
        page_chars: list[tuple[float, float, float, float, float]] = []
        words: list[dict[str, Any]] = []
        cur_chars: list[tuple[str, float, float, float, float, float, float]] = []

        def _flush_word() -> None:
            if not cur_chars:
                return
            w_text = "".join(c[0] for c in cur_chars)
            w_x0 = min(c[1] for c in cur_chars)
            w_x1 = max(c[2] for c in cur_chars)
            w_top = min(c[3] for c in cur_chars)
            w_bottom = max(c[4] for c in cur_chars)
            sizes = sorted(c[6] for c in cur_chars if c[6] > 0)
            word_entry: dict[str, Any] = {
                "text": w_text,
                "x0": w_x0,
                "x1": w_x1,
                "top": w_top,
                "bottom": w_bottom,
                "height": w_bottom - w_top,
            }
            if sizes:
                word_entry["size"] = sizes[len(sizes) // 2]
            words.append(word_entry)
            cur_chars.clear()

        for idx in range(n_chars):
            if direct_index:
                ch = full_text[idx]
            else:
                try:
                    ch = textpage.get_text_range(idx, 1)
                except TypeError:
                    ch = full_text[idx] if idx < len(full_text) else ""

            if not ch or ch.isspace() or ch in ("\x00", "\ufffe", "\uffff"):
                _flush_word()
                continue

            try:
                cbox = textpage.get_charbox(idx, loose=True)
            except TypeError:
                cbox = textpage.get_charbox(idx)
            left, bottom_pdf, right, top_pdf = cbox
            x0 = min(float(left), float(right))
            x1 = max(float(left), float(right))
            top = float(pdf_h) - max(float(bottom_pdf), float(top_pdf))
            bottom = float(pdf_h) - min(float(bottom_pdf), float(top_pdf))
            char_h = bottom - top
            if x1 <= x0 and char_h <= 0:
                continue

            fsize = _get_char_font_size(textpage, idx)
            if fsize > 0:
                page_chars.append((x0, x1, top, bottom, float(fsize)))

            if cur_chars:
                prev = cur_chars[-1]
                ref_h = max(char_h, prev[5], 1.0)
                h_gap = x0 - prev[2]
                prev_cy = (prev[3] + prev[4]) / 2.0
                cur_cy = (top + bottom) / 2.0
                v_jump = abs(cur_cy - prev_cy)
                if (
                    h_gap > max(ref_h * 0.35, 2.0)
                    or h_gap < -max(ref_h * 0.5, 2.0)
                    or v_jump > ref_h * 0.5
                ):
                    _flush_word()

            cur_chars.append((ch, x0, x1, top, bottom, char_h, fsize))

        _flush_word()
        page_chars.sort(key=lambda c: c[2])
        return full_text, words, page_chars
    finally:
        close_fn = getattr(textpage, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass


_ASCII_GLYPH_COLLISION_SYMS: frozenset[str] = frozenset("&*+[]<>\\=^~")


def _is_pua_char(ch: str) -> bool:
    cp = ord(ch)
    return (0xE000 <= cp <= 0xF8FF) or (0xF0000 <= cp <= 0x10FFFD)


def _is_non_latin_script_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        (0x0370 <= cp <= 0x0DFF)
        or (0x0E00 <= cp <= 0x0EFF)
        or (0x1000 <= cp <= 0x10FF)
        or (0x1200 <= cp <= 0x137F)
        or (0x1780 <= cp <= 0x17FF)
    )


def _is_indic_dep_vowel_or_virama(ch: str) -> bool:
    """Return True if ch is an Indic dependent vowel sign (matra) or virama."""
    cp = ord(ch)
    if not (0x0900 <= cp <= 0x0D7F):
        return False
    if unicodedata.category(ch) not in ("Mn", "Mc"):
        return False
    off = cp & 0x7F
    # Exclude post-vowel modifiers (candrabindu/anusvara/visarga/tippi/addak),
    # nukta (0x3C), and Vedic/South-Indic length/accent modifiers (0x51..0x57).
    if off in (0x00, 0x01, 0x02, 0x03, 0x3C, 0x70, 0x71) or (0x51 <= off <= 0x57):
        return False
    return True


def _is_valid_indic_matra_base(prev: str, mark_cp: int) -> bool:
    """Return True if `prev` can legally precede an Indic matra or virama `mark_cp`."""
    p_cp = ord(prev)
    if not (0x0900 <= p_cp <= 0x0D7F):
        return False
    # Must belong to the same 0x80-aligned Indic script block
    if (p_cp & ~0x7F) != (mark_cp & ~0x7F):
        return False
    # Base consonant / independent vowel (`Lo`/`Lm`) or nukta (`0x3C`)
    if unicodedata.category(prev).startswith("L"):
        return True
    if (p_cp & 0x7F) == 0x3C:
        return True
    return False


def _score_corrupted_tokens(tokens: list[str]) -> tuple[int, int]:
    """Return (invalid_indic_marks, ascii_collision_tokens) across tokens."""
    invalid_indic = 0
    collision_tokens = 0
    for tok in tokens:
        if not tok:
            continue
        # Signal B: visual-order / orphaned Indic matras or viramas
        for idx, ch in enumerate(tok):
            if _is_indic_dep_vowel_or_virama(ch):
                if idx == 0 or not _is_valid_indic_matra_base(tok[idx - 1], ord(ch)):
                    invalid_indic += 1

        # Signal C: intra-word non-Latin + ASCII glyph-mapping collision
        if any(_is_non_latin_script_char(c) for c in tok):
            has_collision = False
            if any(c in _ASCII_GLYPH_COLLISION_SYMS for c in tok):
                has_collision = True
            if not has_collision:
                for sub in re.split(r"[-/]", tok):
                    if any(_is_non_latin_script_char(c) for c in sub) and any(
                        ("A" <= c <= "Z") or ("a" <= c <= "z") for c in sub
                    ):
                        has_collision = True
                        break
            if not has_collision:
                n_len = len(tok)
                if tok[0] == ")" and any(_is_non_latin_script_char(c) for c in tok[1:]):
                    has_collision = True
                else:
                    for idx in range(1, n_len - 1):
                        if tok[idx] in "0123456789()":
                            if any(
                                _is_non_latin_script_char(c) for c in tok[:idx]
                            ) and any(
                                _is_non_latin_script_char(c) for c in tok[idx + 1 :]
                            ):
                                has_collision = True
                                break
            if has_collision:
                collision_tokens += 1

    return invalid_indic, collision_tokens


def _has_corrupted_digital_encoding(
    text: str, words: "list[dict[str, Any]] | None" = None
) -> bool:
    """Detect broken PDF ToUnicode / legacy Indic CMap encodings requiring OCR fallback."""
    norm_text = unicodedata.normalize("NFC", text) if text else ""
    word_tokens = [
        unicodedata.normalize("NFC", str(w["text"]))
        for w in (words or [])
        if w.get("text")
    ]
    text_tokens = norm_text.split() if norm_text else []

    for candidate_str in (norm_text, " ".join(word_tokens)):
        if not candidate_str:
            continue
        # Signal A: replacement char, raw CID token, or control / PUA corruption
        if "\ufffd" in candidate_str or "(cid:" in candidate_str.lower():
            return True
        ctrl_count = sum(
            1
            for ch in candidate_str
            if (ord(ch) < 32 and ch not in "\t\n\r\f") or (0x7F <= ord(ch) <= 0x9F)
        )
        if ctrl_count >= 2:
            return True

    for tok_list in (text_tokens, word_tokens):
        if not tok_list:
            continue
        # PUA inside a multi-char word is unmapped ligature corruption; ignore
        # a single standalone Wingdings bullet (\uf0b7) on clean slides.
        if any(len(t) >= 2 and any(_is_pua_char(c) for c in t) for t in tok_list):
            return True
        non_bullet_pua = sum(
            1 for t in tok_list for c in t if _is_pua_char(c) and t != "\uf0b7"
        )
        if non_bullet_pua >= 2:
            return True

    inv_t, col_t = _score_corrupted_tokens(text_tokens)
    inv_w, col_w = _score_corrupted_tokens(word_tokens)
    if max(inv_t, inv_w) >= 2:
        return True
    if max(col_t, col_w) >= 2:
        return True
    return False


def _page_has_uncovered_raster_images(
    page: Any,
    pdf_w: float,
    pdf_h: float,
    words: "list[dict[str, Any]]",
    digital_coverage: float,
) -> bool:
    """Return True if *page* has embedded images, form XObjects, or outlined glyphs lacking digital text."""
    page_area = pdf_w * pdf_h
    if page_area <= 0:
        return False
    get_objects = getattr(page, "get_objects", None)
    if not callable(get_objects):
        return False
    try:
        pdfium = _get_pdfium()
        raw_mod = getattr(pdfium, "raw", None)
        img_obj_type = int(getattr(raw_mod, "FPDF_PAGEOBJ_IMAGE", 3))
        path_obj_type = int(getattr(raw_mod, "FPDF_PAGEOBJ_PATH", 2))
        form_obj_type = int(getattr(raw_mod, "FPDF_PAGEOBJ_FORM", 5))
        try:
            objs = list(get_objects(max_depth=4))
        except TypeError:
            objs = list(get_objects())
    except Exception:
        return False

    uncovered_glyph_paths = 0
    for obj in objs:
        obj_type = getattr(obj, "type", None)
        cls_name = obj.__class__.__name__
        is_image_or_form = cls_name in ("PdfImage", "PdfFormObject") or (
            isinstance(obj_type, int) and obj_type in (img_obj_type, form_obj_type)
        )
        is_path = cls_name == "PdfPathObject" or (
            isinstance(obj_type, int) and obj_type == path_obj_type
        )
        if not (is_image_or_form or is_path):
            continue
        bounds_fn = getattr(obj, "get_bounds", None) or getattr(obj, "get_pos", None)
        if not callable(bounds_fn):
            continue
        try:
            pos = bounds_fn()
            if not (isinstance(pos, tuple) and len(pos) == 4):
                continue
            left, bottom_pdf, right, top_pdf = pos
            if not all(
                isinstance(v, (int, float)) for v in (left, bottom_pdf, right, top_pdf)
            ):
                continue
        except Exception:
            continue

        ix0 = max(0.0, min(float(left), float(right)))
        ix1 = min(float(pdf_w), max(float(left), float(right)))
        iy0 = max(0.0, float(pdf_h) - max(float(bottom_pdf), float(top_pdf)))
        iy1 = min(float(pdf_h), float(pdf_h) - min(float(bottom_pdf), float(top_pdf)))
        iw = ix1 - ix0
        ih = iy1 - iy0

        if is_path:
            # Detect vector-outlined text (curves/paths in glyph proportions)
            if 1.5 <= iw <= 42.0 and 2.5 <= ih <= 42.0 and 0.08 <= (iw / ih) <= 6.0:
                cx = (ix0 + ix1) * 0.5
                cy = (iy0 + iy1) * 0.5
                inside_word = any(
                    (float(w["x0"]) - 4.0) <= cx <= (float(w["x1"]) + 4.0)
                    and (float(w["top"]) - 4.0) <= cy <= (float(w["bottom"]) + 4.0)
                    for w in words
                )
                if not inside_word:
                    uncovered_glyph_paths += 1
                    if uncovered_glyph_paths >= 20:
                        return True
            continue

        # Ignore tiny decorative icons / bullets (< 0.5" x 0.25")
        if iw < 36.0 or ih < 18.0:
            continue
        img_area = iw * ih
        img_share = img_area / page_area
        if img_share < 0.012:
            continue
        # Full-page scanned background (OCRmyPDF / Acrobat searchable PDF):
        # only supplement with OCR when existing digital text is very sparse (<6%).
        if img_share >= 0.85:
            if digital_coverage < 0.06:
                return True
            continue
        # Embedded diagram, figure, letterhead banner, screenshot, or stamp:
        # check how much digital word area already lies inside this rectangle.
        covered_word_area = 0.0
        for w in words:
            ox0 = max(ix0, float(w["x0"]))
            ox1 = min(ix1, float(w["x1"]))
            oy0 = max(iy0, float(w["top"]))
            oy1 = min(iy1, float(w["bottom"]))
            if ox1 > ox0 and oy1 > oy0:
                covered_word_area += (ox1 - ox0) * (oy1 - oy0)
        if (covered_word_area / img_area) < 0.15:
            return True
    return False


def _flat_pixels(im: Any) -> Any:
    """Return flat pixel sequence using Pillow 13+ get_flattened_data when present."""
    fn = getattr(im, "get_flattened_data", None)
    return fn() if fn is not None else im.getdata()


def _image_has_uncovered_visual_text(
    pil_img: Any, digital_segments: "list[dict[str, Any]]"
) -> bool:
    """Detect high-frequency horizontal character edges outside *digital_segments*."""
    try:
        if not (hasattr(pil_img, "convert") and hasattr(pil_img, "size")):
            return False
        iw, ih = pil_img.size
        if not (
            isinstance(iw, int) and isinstance(ih, int) and iw >= 200 and ih >= 200
        ):
            return False
        tw, th = 200, 280
        gray = pil_img.convert("L").resize((tw, th))
        vals = sorted(_flat_pixels(gray))
        if not vals:
            return False
        bg_val = int(vals[len(vals) // 2])
        from PIL import ImageDraw

        draw = ImageDraw.Draw(gray)
        sx = tw / float(iw)
        sy = th / float(ih)
        for seg in digital_segments:
            bb = seg.get("bbox")
            if not bb or len(bb) < 4:
                continue
            bx0 = max(0, int(float(bb[0]) * sx) - 3)
            by0 = max(0, int(float(bb[1]) * sy) - 3)
            bx1 = min(tw, int((float(bb[0]) + float(bb[2])) * sx) + 3)
            by1 = min(th, int((float(bb[1]) + float(bb[3])) * sy) + 3)
            if bx1 > bx0 and by1 > by0:
                draw.rectangle((bx0, by0, bx1, by1), fill=bg_val)

        px = list(_flat_pixels(gray))
        text_like_rows = 0
        # Skip 3% outer page margin to ignore page frame edges
        x_start = int(tw * 0.04)
        x_stop = int(tw * 0.96) - 1
        y_start = int(th * 0.03)
        y_stop = int(th * 0.97)
        for ry in range(y_start, y_stop):
            row_off = ry * tw
            transitions = 0
            for rx in range(x_start, x_stop):
                if abs(px[row_off + rx + 1] - px[row_off + rx]) > 28:
                    transitions += 1
            if transitions >= 12:
                text_like_rows += 1
                if text_like_rows >= 4:
                    return True
        return False
    except Exception:
        return False


def _probe_pdf_digital_pages(
    pdf_path: "str | Path",
) -> tuple[
    list[int] | None,
    dict[
        int,
        tuple[
            float,
            float,
            str,
            list[dict[str, Any]],
            list[tuple[float, float, float, float, float]],
            bool,
        ],
    ],
]:
    """Probe digital text coverage per page to pick scale=2 (digital) vs scale=4 (OCR)."""
    try:
        pdfium = _get_pdfium()
        pdf = pdfium.PdfDocument(str(pdf_path))
        n_pages = len(pdf)
        if n_pages <= 0:
            return None, {}
        scales: list[int] = []
        pre_extracted: dict[
            int,
            tuple[
                float,
                float,
                str,
                list[dict[str, Any]],
                list[tuple[float, float, float, float, float]],
                bool,
            ],
        ] = {}
        for i in range(n_pages):
            page = pdf[i]
            pdf_w, pdf_h = _get_pdfium_page_size(page)
            text, words, page_chars = _extract_digital_words_pdfium(page, pdf_w, pdf_h)
            if _has_corrupted_digital_encoding(text, words):
                logger.debug(
                    "Page %d digital layer has corrupted ToUnicode/CMap encoding; using scale=4 OCR",
                    i + 1,
                )
                scales.append(4)
                continue
            page_area = pdf_w * pdf_h
            word_area = sum(
                max(0.0, w["x1"] - w["x0"]) * max(0.0, w["bottom"] - w["top"])
                for w in words
            )
            coverage = (word_area / page_area) if page_area > 0 else 0.0
            has_uncovered_images = _page_has_uncovered_raster_images(
                page, pdf_w, pdf_h, words, coverage
            )
            pre_extracted[i] = (
                pdf_w,
                pdf_h,
                text,
                words,
                page_chars,
                has_uncovered_images,
            )
            if len(text.strip()) > 50 and coverage >= 0.02 and not has_uncovered_images:
                scales.append(2)
            else:
                scales.append(4)
        close_doc = getattr(pdf, "close", None)
        if callable(close_doc):
            try:
                close_doc()
            except Exception:
                pass
        return scales, pre_extracted
    except Exception:
        return None, {}


MAX_EXTRACT_PAGE_PIXELS = 16_000_000


def rasterize_pdf(
    pdf_path: "str | Path",
    output_dir: Path,
    scale: int = 4,
    scales: "list[int] | None" = None,
) -> "list[str]":
    """Rasterize a PDF to JPEG images (one per page) with O(1) page memory.

    F1.1: defaults to scale=4 (~288 DPI) for OCR accuracy, while accepting
    per-page ``scales`` (e.g. scale=2 / 144 DPI for dense digital pages).
    F1.17: detects encrypted / zero-page / large PDFs early.
    """
    pdf: Any = None
    try:
        pdfium = _get_pdfium()
        try:
            pdf = pdfium.PdfDocument(str(pdf_path))
        except Exception as e:
            err_str = str(e).lower()
            if any(kw in err_str for kw in ("password", "encrypt", "unlock")):
                raise ExtractionError(
                    "PDF is password-protected; please provide a decrypted version"
                ) from e
            raise ExtractionError(f"Failed to open PDF: {e}") from e

        n_pages = len(pdf)
        if n_pages == 0:
            raise ExtractionError("PDF has no pages")
        if n_pages > 300:
            logger.warning(
                "PDF has %d pages; processing may be very slow or memory-intensive",
                n_pages,
            )

        image_paths: list[str] = []
        for i in range(n_pages):
            page = pdf[i]
            page_scale = (
                scales[i] if (scales is not None and i < len(scales)) else scale
            )
            effective_scale: int | float = page_scale
            try:
                pw, ph = page.get_size()
                if (
                    isinstance(pw, (int, float))
                    and isinstance(ph, (int, float))
                    and pw > 0
                    and ph > 0
                ):
                    est_pixels = (pw * page_scale) * (ph * page_scale)
                    if est_pixels > MAX_EXTRACT_PAGE_PIXELS:
                        max_s = math.sqrt(MAX_EXTRACT_PAGE_PIXELS / (pw * ph))
                        effective_scale = max(0.25, round(max_s, 4))
            except Exception:
                pass

            bitmap: Any = None
            pil_image: Any = None
            try:
                bitmap = page.render(scale=effective_scale)
                pil_image = bitmap.to_pil()
            finally:
                if bitmap is not None and hasattr(bitmap, "close"):
                    try:
                        bitmap.close()
                    except Exception:
                        pass

            try:
                if pil_image is not None and hasattr(pil_image, "size"):
                    try:
                        iw, ih = pil_image.size
                        if (
                            isinstance(iw, int)
                            and isinstance(ih, int)
                            and iw * ih > MAX_EXTRACT_PAGE_PIXELS
                        ):
                            pil_mod = _get_pillow_image()
                            ratio = math.sqrt(MAX_EXTRACT_PAGE_PIXELS / (iw * ih))
                            nw = max(1, int(iw * ratio))
                            nh = max(1, int(ih * ratio))
                            lanczos = getattr(
                                getattr(pil_mod, "Resampling", pil_mod), "LANCZOS", 1
                            )
                            resized = pil_image.resize((nw, nh), lanczos)
                            if hasattr(pil_image, "close"):
                                pil_image.close()
                            pil_image = resized
                    except Exception:
                        pass
                # JPEG for display / HTML overlay; save at high quality
                image_path = output_dir / f"slide_{i + 1}.jpg"
                pil_image.save(image_path, format="JPEG", quality=92, optimize=True)
                image_paths.append(str(image_path))
            finally:
                if pil_image is not None and hasattr(pil_image, "close"):
                    try:
                        pil_image.close()
                    except Exception:
                        pass
                close_page = getattr(page, "close", None)
                if callable(close_page):
                    try:
                        close_page()
                    except Exception:
                        pass
        return image_paths
    except ExtractionError:
        raise
    except Exception as e:
        raise ExtractionError(f"Failed to rasterize PDF: {e}") from e
    finally:
        if pdf is not None and hasattr(pdf, "close"):
            try:
                pdf.close()
            except Exception:
                pass


def _clean_ocr_response(text: str) -> str:
    """Strip instruction-echo lines and code fences from an AI OCR response.

    F1.13: only drops lines that START with an instruction prefix (not lines
    that merely contain those substrings mid-sentence).
    """
    lines = text.split("\n")
    cleaned = []
    _EXACT_PREFIXES = (
        "RULES:",
        "Output ONLY",
        "Do NOT hallucinate",
        "IGNORE table",
        "IGNORE garbage",
        "Maintain the original",
        "No introductory",
        "No markdown",
        "Extract the text",
    )
    for line in lines:
        stripped = line.strip()
        # Skip code fence markers
        if stripped.startswith("```"):
            continue
        # Skip lines that are exact instruction echoes
        if any(stripped.startswith(phrase) for phrase in _EXACT_PREFIXES):
            continue
        cleaned.append(line)
    result = "\n".join(cleaned).strip()
    return result.replace("`", "")


def ocr_with_ollama(image_path: str, model: str = "glm-ocr") -> "str | None":
    """Run AI-based OCR on an image using an Ollama vision model.

    F1.12: uses a Client with explicit timeout; num_predict raised to 2048.
    """
    try:
        client = _get_ollama_client()
        res = client.chat(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": "You are an OCR engine. Output only the text visible in the image. Nothing else.",
                },
                {
                    "role": "user",
                    "content": "Read the text in this image.",
                    "images": [image_path],
                },
            ],
            options={"temperature": 0, "num_predict": 2048, "num_ctx": 16384},
        )
        if "message" in res and "content" in res["message"]:
            content = res["message"]["content"].strip()
            content = _clean_ocr_response(content)
            if not content or re.match(r"^[|I1l!i\-_—\s]+$", content):
                return ""
            return content
        return None
    except Exception as e:
        logger.warning("AI OCR Failed for %s: %s", image_path, e)  # F1.14
        return None


_ADAPTIVE_LUT: list[int] = [255 if p <= 3 else 0 for p in range(256)]


def _is_dark_background_image(img: Any) -> bool:
    """Return True when the median pixel luminance of *img* indicates a dark surface."""
    try:
        if not (hasattr(img, "convert") and hasattr(img, "size")):
            return False
        iw, ih = img.size
        if not (isinstance(iw, int) and isinstance(ih, int) and iw > 0 and ih > 0):
            return False
        gray_small = img.convert("L").resize((min(64, iw), min(64, ih)))
        vals = sorted(_flat_pixels(gray_small))
        if not vals:
            return False
        return float(vals[len(vals) // 2]) < 110.0
    except Exception:
        return False


def _preprocess_image(img: Any) -> Any:
    """Apply local Gaussian adaptive thresholding using pure Pillow (F1.3).

    Automatically inverts dark-background images first so white/light ink on
    dark pages produces standard black-on-white binary ink for Tesseract.
    """
    try:
        from PIL import ImageChops, ImageFilter, ImageOps

        gray = img.convert("L")
        if _is_dark_background_image(gray):
            gray = ImageOps.invert(gray)
        blurred = gray.filter(ImageFilter.GaussianBlur(radius=12.0))
        diff = ImageChops.subtract(blurred, gray)
        return diff.point(_ADAPTIVE_LUT)
    except Exception:
        return img


_LIST_ITEM_START_RE = re.compile(r"^\s*(?:[-*•▪◦‣–—]|\(?\d{1,3}[.)]|[A-Za-z][.)])\s+")


def _classify_alpha_script(ch: str) -> str:
    cp = ord(ch)
    if (0x0041 <= cp <= 0x024F) or (0x1E00 <= cp <= 0x1EFF):
        return "latin"
    if (0x0900 <= cp <= 0x097F) or (0xA8E0 <= cp <= 0xA8FF):
        return "devanagari"
    if 0x0980 <= cp <= 0x09FF:
        return "bengali"
    if 0x0A00 <= cp <= 0x0A7F:
        return "gurmukhi"
    if 0x0A80 <= cp <= 0x0AFF:
        return "gujarati"
    if 0x0B00 <= cp <= 0x0B7F:
        return "oriya"
    if 0x0B80 <= cp <= 0x0BFF:
        return "tamil"
    if 0x0C00 <= cp <= 0x0C7F:
        return "telugu"
    if 0x0C80 <= cp <= 0x0CFF:
        return "kannada"
    if 0x0D00 <= cp <= 0x0D7F:
        return "malayalam"
    if (
        (0x0600 <= cp <= 0x06FF)
        or (0x0750 <= cp <= 0x077F)
        or (0x08A0 <= cp <= 0x08FF)
        or (0xFB50 <= cp <= 0xFDFF)
        or (0xFE70 <= cp <= 0xFEFF)
    ):
        return "arabic"
    if 0x0400 <= cp <= 0x052F:
        return "cyrillic"
    if (0x0370 <= cp <= 0x03FF) or (0x1F00 <= cp <= 0x1FFF):
        return "greek"
    if 0x0590 <= cp <= 0x05FF:
        return "hebrew"
    if 0x0E00 <= cp <= 0x0E7F:
        return "thai"
    if (0xAC00 <= cp <= 0xD7AF) or (0x1100 <= cp <= 0x11FF) or (0x3130 <= cp <= 0x318F):
        return "hangul"
    if (
        (0x3040 <= cp <= 0x30FF)
        or (0x3400 <= cp <= 0x9FFF)
        or (0xF900 <= cp <= 0xFAFF)
        or (0x20000 <= cp <= 0x2FA1F)
    ):
        return "cjk"
    return "other"


def _dominant_script_family(text: str) -> str | None:
    """Return the dominant Unicode script family when >= 2 letters and >= 65% share."""
    counts: dict[str, int] = {}
    total = 0
    for ch in text:
        if ch.isalpha():
            total += 1
            fam = _classify_alpha_script(ch)
            counts[fam] = counts.get(fam, 0) + 1
    if total < 2:
        return None
    best_fam, best_count = max(counts.items(), key=lambda kv: kv[1])
    if best_fam != "other" and (best_count / total) >= 0.65:
        return best_fam
    return None


def _merge_paragraph_segments(
    segments: "list[dict[str, Any]]",
) -> "list[dict[str, Any]]":
    """Merge adjacent same-style line segments into multi-line paragraph segments.

    Two segments are merged when they have similar font size, are vertically
    adjacent (gap < 0.9× word height), share consistent paragraph alignment,
    and do not cross heading, colon-label, or bullet/numbered list boundaries.
    """
    with_bbox = [s for s in segments if s.get("bbox")]
    without_bbox = [s for s in segments if not s.get("bbox")]
    if len(with_bbox) < 2:
        return segments

    with_bbox.sort(key=lambda s: (s["bbox"][1], s["bbox"][0]))

    def _can_merge(a: "dict[str, Any]", b: "dict[str, Any]") -> bool:
        ha = a.get("min_word_height") or a["bbox"][3]
        hb = b.get("min_word_height") or b["bbox"][3]
        if ha <= 0 or hb <= 0:
            return False
        if min(ha, hb) / max(ha, hb) < 0.7:
            return False
        fp_a, fp_b = a.get("font_px"), b.get("font_px")
        if fp_a and fp_b and fp_a > 0 and fp_b > 0:
            if min(fp_a, fp_b) / max(fp_a, fp_b) < 0.72:
                return False
        a_bottom = a["bbox"][1] + a["bbox"][3]
        gap = b["bbox"][1] - a_bottom
        avg_h = (ha + hb) / 2
        # 0.9x line height: merges wrapped lines (~0.2-0.5x gaps) but keeps
        # separate paragraphs (~1.5x gaps) apart
        if gap > avg_h * 0.9 or gap < -avg_h * 0.3:
            return False
        a_left, a_w = a["bbox"][0], a["bbox"][2]
        b_left, b_w = b["bbox"][0], b["bbox"][2]
        a_right = a_left + a_w
        b_right = b_left + b_w
        overlap = min(a_right, b_right) - max(a_left, b_left)
        min_w = min(a_w, b_w)
        if min_w <= 0 or overlap / min_w < 0.4:
            return False
        # Do not merge a standalone label/heading ending in ':' into body lines
        a_text = (a.get("text") or "").rstrip()
        b_text = b.get("text") or ""
        fam_a = _dominant_script_family(a_text)
        fam_b = _dominant_script_family(b_text)
        if fam_a is not None and fam_b is not None and fam_a != fam_b:
            return False
        if a_text.endswith(":"):
            return False
        # Do not merge a new bullet or numbered list item into the previous block
        if _LIST_ITEM_START_RE.match(b_text):
            return False
        a_cx = a_left + a_w / 2.0
        b_cx = b_left + b_w / 2.0
        max_w = max(a_w, b_w)
        is_centered = abs(a_cx - b_cx) <= avg_h * 1.5 and (min_w / max_w) >= 0.5
        is_left_aligned = abs(b_left - a_left) <= avg_h * 2.5
        if not (is_left_aligned or is_centered):
            return False
        # If upper block ended far left of lower line's right edge, it was an
        # explicit line break / short heading rather than a wrapped paragraph line
        if not is_centered and (b_right - a_right) > max(avg_h * 3.0, b_w * 0.18):
            return False
        return True

    def _do_merge(a: "dict[str, Any]", b: "dict[str, Any]") -> "dict[str, Any]":
        x0 = min(a["bbox"][0], b["bbox"][0])
        y0 = min(a["bbox"][1], b["bbox"][1])
        x1 = max(a["bbox"][0] + a["bbox"][2], b["bbox"][0] + b["bbox"][2])
        y1 = max(a["bbox"][1] + a["bbox"][3], b["bbox"][1] + b["bbox"][3])
        ha = a.get("min_word_height") or a["bbox"][3]
        hb = b.get("min_word_height") or b["bbox"][3]
        lc_a = int(a.get("line_count") or 1)
        lc_b = int(b.get("line_count") or 1)
        total_lines = lc_a + lc_b
        cw_a, cw_b = a.get("char_width"), b.get("char_width")
        merged: dict[str, Any] = {
            "text": a["text"] + " " + b["text"],
            "bbox": [x0, y0, x1 - x0, y1 - y0],
            "min_word_height": (ha * lc_a + hb * lc_b) / total_lines,
            "line_count": total_lines,
            "line_height_px": (y1 - y0) / total_lines,
            "method": a.get("method", b.get("method", "Tesseract")),
        }
        if cw_a and cw_b:
            merged["char_width"] = (cw_a * lc_a + cw_b * lc_b) / total_lines
        elif cw_a or cw_b:
            merged["char_width"] = cw_a or cw_b
        fp_a, fp_b = a.get("font_px"), b.get("font_px")
        if fp_a and fp_b:
            merged["font_px"] = (fp_a * lc_a + fp_b * lc_b) / total_lines
        elif fp_a or fp_b:
            merged["font_px"] = fp_a or fp_b
        if a.get("ai_ocr_fallback") or b.get("ai_ocr_fallback"):
            merged["ai_ocr_fallback"] = True
        return merged

    def _is_vertically_blocked(
        cand: "dict[str, Any]",
        seg: "dict[str, Any]",
        others: "list[dict[str, Any]]",
    ) -> bool:
        c_left = min(cand["bbox"][0], seg["bbox"][0])
        c_right = max(
            cand["bbox"][0] + cand["bbox"][2], seg["bbox"][0] + seg["bbox"][2]
        )
        c_bottom = cand["bbox"][1] + cand["bbox"][3]
        s_top = seg["bbox"][1]
        for other in others:
            ob = other["bbox"]
            o_left, o_right = ob[0], ob[0] + ob[2]
            if min(c_right, o_right) <= max(c_left, o_left):
                continue
            o_cy = ob[1] + ob[3] / 2.0
            if c_bottom - 2.0 <= o_cy <= s_top + 2.0:
                return True
        return False

    result = [with_bbox[0]]
    for seg in with_bbox[1:]:
        merged_idx: int | None = None
        for idx in range(len(result) - 1, -1, -1):
            cand = result[idx]
            if _can_merge(cand, seg) and not _is_vertically_blocked(
                cand, seg, result[idx + 1 :]
            ):
                merged_idx = idx
                break
        if merged_idx is not None:
            result[merged_idx] = _do_merge(result[merged_idx], seg)
        else:
            result.append(seg)
    return result + without_bbox


def _median_char_width(words: "list[dict[str, Any]]") -> float | None:
    """Return median per-character width in pixels from word bboxes."""
    cw = [w["width"] / len(w["text"]) for w in words if len(w.get("text", "")) > 0]
    if not cw:
        return None
    cw.sort()
    return cw[len(cw) // 2]


def process_individual_segment(
    word_list: "list[dict[str, Any]]",
    segments: "list[dict[str, Any]]",
    image_path: str,
    use_ai: bool,
    img_obj: Any,
    vision_model: str = "glm-ocr",
    measured_char_width: float | None = None,
) -> None:
    if not word_list:
        return
    valid_geom = [w for w in word_list if w["conf"] > 30] or word_list
    tops = sorted([w["top"] for w in valid_geom])
    heights = sorted([w["height"] for w in valid_geom])
    if not tops:
        return
    mid_idx = len(tops) // 2
    med_top = tops[mid_idx]
    med_height = heights[mid_idx]
    horiz_words = [
        w
        for w in word_list
        if w["width"] > 0 and (med_height <= 0 or w["height"] <= med_height * 3.0)
    ] or valid_geom
    min_x = min(w["left"] for w in horiz_words)
    max_x = max(w["left"] + w["width"] for w in horiz_words)
    real_min_y = min(w["top"] for w in valid_geom)
    real_max_y = max(w["top"] + w["height"] for w in valid_geom)
    real_h = real_max_y - real_min_y
    bbox = [min_x, real_min_y, max_x - min_x, real_h]
    if real_h > 2.5 * med_height:
        y1 = max(0, med_top - int(med_height * 0.2))
        bbox = [min_x, y1, max_x - min_x, int(med_height * 1.5)]
    full_text = " ".join(w["text"] for w in word_list)
    method = "Dual-Pass OCR"
    ai_ocr_fallback = False
    temp_crop_path: str | None = None
    if use_ai and bbox[2] > 20 and bbox[3] > 10:
        try:  # F1.15: try/finally guarantees temp file cleanup
            crop = img_obj.crop(
                (bbox[0], bbox[1], bbox[0] + bbox[2], bbox[1] + bbox[3])
            )
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp_file:
                temp_crop_path = tmp_file.name
            crop.save(temp_crop_path)
            ai_text = ocr_with_ollama(temp_crop_path, model=vision_model)
            if ai_text:
                full_text = ai_text
                method = "AI OCR (Segment)"
            else:
                ai_ocr_fallback = True
        except Exception as e:
            logger.debug("AI Segment failed: %s", e)
            ai_ocr_fallback = True
        finally:
            if temp_crop_path and os.path.exists(temp_crop_path):
                os.remove(temp_crop_path)
    # F1.11: use median word height instead of min to avoid outlier trap
    word_heights = [w["height"] for w in word_list if w["height"] > 0]
    if word_heights:
        sorted_h = sorted(word_heights)
        med_wh = sorted_h[len(sorted_h) // 2]
    else:
        med_wh = bbox[3]
    seg: dict[str, Any] = {
        "text": full_text,
        "bbox": bbox,
        "min_word_height": med_wh,
        "method": method,
    }
    if measured_char_width is not None:
        seg["char_width"] = measured_char_width
    if ai_ocr_fallback:
        seg["ai_ocr_fallback"] = True
    segments.append(seg)


def merge_words(
    word_list: "list[dict[str, Any]]",
    sx: float,
    sy: float,
    img_h: float,
    page_chars: "list[tuple[float, float, float, float, float]] | None" = None,
) -> "dict[str, Any]":
    tops = sorted([w["top"] for w in word_list])
    heights = sorted([w["height"] for w in word_list])
    mid = len(tops) // 2
    med_top = tops[mid]
    med_height = heights[mid]
    # F1.11: median height instead of heights[0] (min) to avoid outlier trap
    median_height = heights[mid]
    x0 = min(w["x0"] for w in word_list)
    x1 = max(w["x1"] for w in word_list)
    real_top = min(w["top"] for w in word_list)
    real_bottom = max(w["bottom"] for w in word_list)
    real_h = real_bottom - real_top
    final_top = real_top
    final_h = real_h
    if real_h > 2.5 * med_height:
        final_top = max(0, med_top - (med_height * 0.2))
        final_h = med_height * 1.5
    text = " ".join(w["text"] for w in word_list)
    cw = [
        (w["x1"] - w["x0"]) / len(w["text"])
        for w in word_list
        if len(w.get("text", "")) > 0
    ]
    cw.sort()
    med_char_w = (cw[len(cw) // 2] * sx) if cw else None

    seg: dict[str, Any] = {
        "text": text,
        "bbox": [x0 * sx, final_top * sy, (x1 - x0) * sx, final_h * sy],
        "min_word_height": median_height * sy,
        "method": "Digital",
    }
    if med_char_w is not None:
        seg["char_width"] = med_char_w

    if page_chars is not None:
        # Extract tops for bisect
        char_tops = [c[2] for c in page_chars]
        start_idx = bisect.bisect_left(char_tops, real_top)
        end_idx = bisect.bisect_right(char_tops, real_bottom)

        font_px_cands = []
        for c in page_chars[start_idx:end_idx]:
            cx = (c[0] + c[1]) / 2.0
            cy = (c[2] + c[3]) / 2.0
            if x0 <= cx <= x1 and real_top <= cy <= real_bottom:
                font_px_cands.append(c[4] * sy)

        if font_px_cands:
            font_px_cands.sort()
            med_font_px = font_px_cands[len(font_px_cands) // 2]
            if 4.0 <= med_font_px <= 0.5 * img_h:
                seg["font_px"] = med_font_px
    else:
        font_px_cands = [
            w["size"] * sy
            for w in word_list
            if w.get("size") is not None and w["size"] > 0
        ]
        if font_px_cands:
            font_px_cands.sort()
            med_font_px = font_px_cands[len(font_px_cands) // 2]
            if 4.0 <= med_font_px <= 0.5 * img_h:
                seg["font_px"] = med_font_px

    return seg


_HOCR_LINE_RE = re.compile(
    r"class=['\"]ocr_(?:line|header|caption|textfloat)['\"][^>]*?title=['\"](.*?)['\"]",
    re.IGNORECASE,
)
_HOCR_WORD_RE = re.compile(
    r"<span\b[^>]*?class=['\"]ocrx_word['\"][^>]*?title=['\"]([^'\"]*)['\"][^>]*>(.*?)</span>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _parse_hocr_words_and_lines(
    hocr_str: str,
) -> tuple[
    dict[str, list[Any]],
    list[tuple[tuple[int, int, int, int], float]],
]:
    """Parse both word bboxes/confidences and line x_size metrics from hOCR XML."""
    texts: list[str] = []
    lefts: list[int] = []
    tops: list[int] = []
    widths: list[int] = []
    heights: list[int] = []
    confs: list[int] = []

    for wmatch in _HOCR_WORD_RE.finditer(hocr_str):
        title_str, inner_html = wmatch.group(1), wmatch.group(2)
        bbox_m = re.search(r"bbox\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", title_str)
        if not bbox_m:
            continue
        raw_text = html.unescape(_HTML_TAG_RE.sub("", inner_html)).strip()
        if not raw_text:
            continue
        x0, y0, x1, y1 = map(int, bbox_m.groups())
        wconf_m = re.search(r"x_wconf\s+(-?\d+(?:\.\d+)?)", title_str)
        conf = int(float(wconf_m.group(1))) if wconf_m else 80
        texts.append(raw_text)
        lefts.append(x0)
        tops.append(y0)
        widths.append(max(0, x1 - x0))
        heights.append(max(0, y1 - y0))
        confs.append(conf)

    lines: list[tuple[tuple[int, int, int, int], float]] = []
    for match in _HOCR_LINE_RE.finditer(hocr_str):
        title_str = match.group(1)
        bbox_match = re.search(r"bbox\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)", title_str)
        x_size_match = re.search(r"x_size\s+([0-9.]+)", title_str)
        if bbox_match and x_size_match:
            try:
                lx0, ly0, lx1, ly1 = map(int, bbox_match.groups())
                x_size = float(x_size_match.group(1))
                if x_size > 0:
                    lines.append(((lx0, ly0, lx1, ly1), x_size))
            except ValueError:
                pass

    word_data: dict[str, list[Any]] = {
        "text": texts,
        "left": lefts,
        "top": tops,
        "width": widths,
        "height": heights,
        "conf": confs,
    }
    return word_data, lines


def _hocr_line_sizes(
    img: Any, lang: str | None = None
) -> list[tuple[tuple[int, int, int, int], float]]:
    """Return [(line_bbox, x_size_px), ...] parsed from Tesseract hOCR output."""
    import pytesseract

    try:
        if lang and lang != "eng":
            hocr_bytes = pytesseract.image_to_pdf_or_hocr(
                img, lang=lang, extension="hocr"
            )
        else:
            hocr_bytes = pytesseract.image_to_pdf_or_hocr(img, extension="hocr")
        if isinstance(hocr_bytes, str):
            hocr_str = hocr_bytes
        else:
            hocr_str = hocr_bytes.decode("utf-8", errors="ignore")
    except Exception:
        return []

    _, lines = _parse_hocr_words_and_lines(hocr_str)
    return lines


def _assign_hocr_sizes(
    segments: list[dict], hocr_lines: list[tuple[tuple[int, int, int, int], float]]
):
    for seg in segments:
        seg_bbox = seg.get("bbox")
        if not seg_bbox:
            continue
        sx0, sy0, sw, sh = seg_bbox
        sx1 = sx0 + sw
        scy = sy0 + sh / 2.0

        best_size = None
        max_overlap = -1.0
        for (hx0, hy0, hx1, hy1), x_size in hocr_lines:
            # Vertically contains the segment's bbox center-y
            if hy0 <= scy <= hy1:
                # Horizontal overlap
                overlap_x0 = max(sx0, hx0)
                overlap_x1 = min(sx1, hx1)
                overlap = overlap_x1 - overlap_x0
                if overlap > 0 and overlap > max_overlap:
                    max_overlap = overlap
                    best_size = x_size
        if best_size is not None:
            seg["font_px"] = best_size


def _extract_osd_info(
    pytesseract_mod: Any, target_img: Any, min_chars: int | None = None
) -> tuple[int, str]:
    """Run Tesseract OSD and return (rotate_degrees, script_name)."""
    if min_chars is not None:
        try:
            osd_res = pytesseract_mod.image_to_osd(
                target_img,
                config=f"-c min_characters_to_try={min_chars}",
                output_type=pytesseract_mod.Output.DICT,
            )
        except TypeError:
            try:
                osd_res = pytesseract_mod.image_to_osd(
                    target_img, output_type=pytesseract_mod.Output.DICT
                )
            except TypeError:
                osd_res = pytesseract_mod.image_to_osd(target_img)
    else:
        try:
            osd_res = pytesseract_mod.image_to_osd(
                target_img, output_type=pytesseract_mod.Output.DICT
            )
        except TypeError:
            osd_res = pytesseract_mod.image_to_osd(target_img)

    angle = 0
    script = ""
    if isinstance(osd_res, dict):
        raw_rot = osd_res.get("rotate", osd_res.get("Rotate", 0))
        if isinstance(raw_rot, (int, float)):
            angle = int(raw_rot)
        elif isinstance(raw_rot, str) and raw_rot.strip().lstrip("-").isdigit():
            angle = int(raw_rot.strip())
        raw_scr = osd_res.get("script") or osd_res.get("Script") or ""
        if isinstance(raw_scr, str):
            script = raw_scr.strip()
    elif isinstance(osd_res, str):
        m_rot = re.search(r"Rotate:\s*(-?\d+)", osd_res, re.IGNORECASE)
        if m_rot:
            angle = int(m_rot.group(1))
        m_scr = re.search(r"Script:\s*([A-Za-z_]+)", osd_res, re.IGNORECASE)
        if m_scr:
            script = m_scr.group(1).strip()
    return angle, script


def get_segments_hybrid(
    image_path: str,
    use_ai: bool = False,
    vision_model: str = "glm-ocr",
    source_lang: str = "auto",  # F1.2
    mask_bboxes: "list[list[float]] | None" = None,
) -> "list[dict[str, Any]]":
    """Extract text segments from an image using single-pass Tesseract hOCR.

    F1.2: honours ``source_lang`` (combining ``+eng`` for bilingual documents);
    in auto mode detects non-Latin scripts via OSD on low-confidence pages and
    Latin languages via ``langdetect``, re-running with the right pack.
    F1.3: applies pure-Pillow adaptive preprocessing on low-contrast scans; runs
    a PSM-11 sparse pass when the normal pass yields very few words.
    """
    segments: list[dict[str, Any]] = []
    pytesseract = _configure_tesseract_path()
    pil_image = _get_pillow_image()

    # Resolve Tesseract language code
    tess_lang = "eng"
    effective_source_lang = source_lang
    if source_lang != "auto":
        mapped = _iso_to_tesseract_lang(source_lang)
        if mapped:
            installed = _get_tesseract_langs()
            if "+" in mapped:
                valid_parts = [p for p in mapped.split("+") if p in installed]
                missing_parts = [p for p in mapped.split("+") if p not in installed]
                if missing_parts:
                    logger.warning(
                        "Tesseract language pack(s) '%s' not installed",
                        "+".join(missing_parts),
                    )
                if valid_parts:
                    tess_lang = "+".join(valid_parts)
                else:
                    logger.warning(
                        "Falling back to 'eng' because none of '%s' are installed",
                        mapped,
                    )
            elif mapped in installed:
                tess_lang = _with_english_bilingual(mapped, installed)
            else:
                logger.warning(
                    "Tesseract language pack '%s' not installed; falling back to 'eng'",
                    mapped,
                )
        else:
            logger.warning(
                "Unrecognised source language '%s'; falling back to auto-detect",
                source_lang,
            )
            effective_source_lang = "auto"

    def get_raw_data_and_lines(
        img_obj: Any, lang: str | None = None
    ) -> tuple[
        dict[str, Any],
        list[tuple[tuple[int, int, int, int], float]] | None,
    ]:
        active_lang = lang or tess_lang
        try:
            raw_hocr = pytesseract.image_to_pdf_or_hocr(
                img_obj, lang=active_lang, extension="hocr"
            )
            if isinstance(raw_hocr, bytes):
                hocr_str: str | None = raw_hocr.decode("utf-8", errors="ignore")
            elif isinstance(raw_hocr, str):
                hocr_str = raw_hocr
            else:
                hocr_str = None
            if hocr_str and (
                "ocr_page" in hocr_str
                or "ocrx_word" in hocr_str
                or "ocr_line" in hocr_str
            ):
                return _parse_hocr_words_and_lines(hocr_str)
        except Exception:
            pass
        return (
            pytesseract.image_to_data(
                img_obj, lang=active_lang, output_type=pytesseract.Output.DICT
            ),
            None,
        )

    def _count_words(d: dict[str, Any]) -> int:
        return sum(
            1
            for idx in range(len(d["text"]))
            if int(d["conf"][idx]) > 0 and d["text"][idx].strip()
        )

    try:
        img = pil_image.open(image_path)
        if mask_bboxes and hasattr(img, "copy") and hasattr(img, "size"):
            try:
                iw_m, ih_m = img.size
                if (
                    isinstance(iw_m, int)
                    and isinstance(ih_m, int)
                    and iw_m > 0
                    and ih_m > 0
                ):
                    from PIL import ImageDraw

                    img = img.copy()
                    rgb_probe = img.convert("RGB").resize(
                        (min(32, iw_m), min(32, ih_m))
                    )
                    p_samples = list(_flat_pixels(rgb_probe))
                    rs = sorted(p[0] for p in p_samples)
                    gs = sorted(p[1] for p in p_samples)
                    bs = sorted(p[2] for p in p_samples)
                    mid_i = len(p_samples) // 2
                    med_rgb = (rs[mid_i], gs[mid_i], bs[mid_i])
                    m_mode0 = getattr(img, "mode", "RGB")
                    if m_mode0 == "L":
                        mask_fill: Any = int(
                            (med_rgb[0] * 299 + med_rgb[1] * 587 + med_rgb[2] * 114)
                            / 1000
                        )
                    elif m_mode0 == "RGBA":
                        mask_fill = (med_rgb[0], med_rgb[1], med_rgb[2], 255)
                    else:
                        if m_mode0 != "RGB":
                            img = img.convert("RGB")
                        mask_fill = med_rgb
                    bdraw = ImageDraw.Draw(img)
                    for mb in mask_bboxes:
                        if len(mb) >= 4:
                            mx0 = max(0, int(float(mb[0])) - 4)
                            my0 = max(0, int(float(mb[1])) - 4)
                            mx1 = min(iw_m, int(float(mb[0]) + float(mb[2])) + 4)
                            my1 = min(ih_m, int(float(mb[1]) + float(mb[3])) + 4)
                            if mx1 > mx0 and my1 > my0:
                                bdraw.rectangle((mx0, my0, mx1, my1), fill=mask_fill)
            except Exception:
                pass

        def _mean_word_conf(d: dict[str, Any]) -> float:
            cs = [
                int(d["conf"][idx])
                for idx in range(len(d["text"]))
                if int(d["conf"][idx]) > 0 and d["text"][idx].strip()
            ]
            return (sum(cs) / len(cs)) if cs else 0.0

        use_preproc = False
        used_dark_invert = False
        base_ocr_img = img
        if _is_dark_background_image(img):
            try:
                from PIL import ImageOps

                inv_cand = ImageOps.invert(img.convert("RGB"))
                data_raw, lines_raw = get_raw_data_and_lines(img)
                data_inv, lines_inv = get_raw_data_and_lines(inv_cand)
                cnt_raw = _count_words(data_raw)
                cnt_inv = _count_words(data_inv)
                if cnt_inv > cnt_raw or (
                    cnt_inv == cnt_raw
                    and _mean_word_conf(data_inv) >= _mean_word_conf(data_raw)
                ):
                    base_ocr_img = inv_cand
                    used_dark_invert = True
                    img_proc = inv_cand
                    data_normal, cached_hocr_lines = data_inv, lines_inv
                else:
                    img_proc = img
                    data_normal, cached_hocr_lines = data_raw, lines_raw
            except Exception:
                img_proc = img
                data_normal, cached_hocr_lines = get_raw_data_and_lines(img)
        else:
            img_proc = img
            data_normal, cached_hocr_lines = get_raw_data_and_lines(img)

        normal_word_count = _count_words(data_normal)
        if normal_word_count < 10:
            proc = _preprocess_image(base_ocr_img)
            has_ink = True
            if hasattr(proc, "getextrema"):
                try:
                    extrema = proc.getextrema()
                    if extrema in ((255, 255), (0, 0)):
                        has_ink = False
                except Exception:
                    pass
            if proc is not base_ocr_img and has_ink:
                try:
                    data_proc, lines_proc = get_raw_data_and_lines(proc)
                    if _count_words(data_proc) > normal_word_count:
                        use_preproc = True
                        img_proc = proc
                        data_normal = data_proc
                        cached_hocr_lines = lines_proc
                        normal_word_count = _count_words(data_normal)
                except Exception:
                    pass

        osd_checked = False
        did_script_rerun = False

        # F1.20 + bilingual OSD: detect rotation and non-Latin script when few words found
        if normal_word_count < 10:
            try:
                osd_checked = True
                init_mean = _mean_word_conf(data_normal)
                angle, osd_script = _extract_osd_info(pytesseract, img_proc)
                if abs(angle) > 5:
                    rot_base = base_ocr_img.rotate(-angle, expand=True)
                    rot_proc = _preprocess_image(rot_base) if use_preproc else rot_base
                    rot_data, rot_lines = get_raw_data_and_lines(rot_proc)
                    rot_count = _count_words(rot_data)
                    rot_mean = _mean_word_conf(rot_data)
                    if (
                        normal_word_count == 0
                        or (rot_count > normal_word_count and rot_mean >= 50.0)
                        or rot_mean >= init_mean - 5.0
                    ):
                        logger.debug(
                            "Detected page rotation %d°; using rotated OCR", angle
                        )
                        img = img.rotate(-angle, expand=True)
                        base_ocr_img = rot_base
                        img_proc = rot_proc
                        data_normal, cached_hocr_lines = rot_data, rot_lines
                        normal_word_count = rot_count
                        init_mean = rot_mean
                if (
                    effective_source_lang == "auto"
                    and init_mean < 85.0
                    and osd_script in _OSD_SCRIPT_TO_TESSERACT
                ):
                    mapped_osd = _OSD_SCRIPT_TO_TESSERACT[osd_script]
                    installed = _get_tesseract_langs()
                    if mapped_osd in installed:
                        cand_tess_lang = _with_english_bilingual(mapped_osd, installed)
                        s_data, s_lines = get_raw_data_and_lines(
                            img_proc, lang=cand_tess_lang
                        )
                        s_mean = _mean_word_conf(s_data)
                        if s_mean > init_mean or s_mean >= 70.0:
                            tess_lang = cand_tess_lang
                            logger.debug(
                                "OSD detected script '%s' → re-running OCR with '%s'",
                                osd_script,
                                tess_lang,
                            )
                            data_normal, cached_hocr_lines = s_data, s_lines
                            normal_word_count = _count_words(data_normal)
                            did_script_rerun = True
            except Exception:
                pass

        # F1.3: PSM-11 sparse-text pass when normal pass yields very few words
        data_sparse: dict[str, Any] | None = None
        if normal_word_count < 5:
            try:
                data_sparse = pytesseract.image_to_data(
                    img_proc,
                    lang=tess_lang,
                    config="--psm 11",
                    output_type=pytesseract.Output.DICT,
                )
            except Exception:
                pass

        all_words: list[dict[str, Any]] = []

        def process_data(
            data_dict: dict[str, Any], source: str, min_conf: int = 0
        ) -> None:
            n = len(data_dict["text"])
            for idx in range(n):
                conf = int(data_dict["conf"][idx])
                if conf >= max(1, min_conf) and data_dict["text"][idx].strip():
                    all_words.append(
                        {
                            "text": data_dict["text"][idx],
                            "left": data_dict["left"][idx],
                            "top": data_dict["top"][idx],
                            "width": data_dict["width"][idx],
                            "height": data_dict["height"][idx],
                            "conf": conf,
                            "source": source,
                        }
                    )

        process_data(data_normal, "normal")

        if data_sparse:
            process_data(data_sparse, "normal")  # treat sparse as normal-source

        # Auto-detect non-Latin scripts via OSD when initial eng OCR has low confidence
        if effective_source_lang == "auto" and all_words and not did_script_rerun:
            mean_conf = sum(w["conf"] for w in all_words) / len(all_words)
            low_conf_ratio = sum(1 for w in all_words if w["conf"] < 60) / len(
                all_words
            )
            low_ws = [w for w in all_words if w["conf"] < 75]
            high_ws = [w for w in all_words if w["conf"] >= 80]
            if bool(low_ws) or mean_conf < 85.0 or low_conf_ratio > 0.15:
                crop_targets: list[Any] = []
                if low_ws and hasattr(img_proc, "crop") and hasattr(img_proc, "size"):
                    try:
                        iw, ih = img_proc.size
                        if (
                            isinstance(iw, int)
                            and isinstance(ih, int)
                            and iw > 40
                            and ih > 40
                        ):
                            lx0 = max(0, min(w["left"] for w in low_ws) - 24)
                            ly0 = max(0, min(w["top"] for w in low_ws) - 24)
                            lx1 = min(
                                iw, max(w["left"] + w["width"] for w in low_ws) + 24
                            )
                            ly1 = min(
                                ih, max(w["top"] + w["height"] for w in low_ws) + 24
                            )
                            # Mask out high-confidence Latin words on interleaved bilingual
                            # pages so vertical Hindi-English-Hindi layouts leave pure
                            # non-Latin glyphs for Tesseract OSD.
                            if high_ws and hasattr(img_proc, "copy"):
                                try:
                                    from PIL import ImageDraw

                                    masked = img_proc.copy()
                                    if getattr(masked, "mode", "") not in (
                                        "L",
                                        "RGB",
                                        "RGBA",
                                    ):
                                        masked = masked.convert("RGB")
                                    m_mode = getattr(masked, "mode", "RGB")
                                    bg_luma_est = (
                                        25 if _is_dark_background_image(masked) else 255
                                    )
                                    fill_val: Any = (
                                        bg_luma_est
                                        if m_mode == "L"
                                        else (
                                            (
                                                bg_luma_est,
                                                bg_luma_est,
                                                bg_luma_est,
                                                255,
                                            )
                                            if m_mode == "RGBA"
                                            else (
                                                bg_luma_est,
                                                bg_luma_est,
                                                bg_luma_est,
                                            )
                                        )
                                    )
                                    mdraw = ImageDraw.Draw(masked)
                                    for hw in high_ws:
                                        rx0 = int(max(0, hw["left"] - 6))
                                        ry0 = int(max(0, hw["top"] - 6))
                                        rx1 = int(min(iw, hw["left"] + hw["width"] + 6))
                                        ry1 = int(min(ih, hw["top"] + hw["height"] + 6))
                                        mdraw.rectangle(
                                            (rx0, ry0, rx1, ry1),
                                            fill=fill_val,
                                        )
                                    if lx1 - lx0 >= 40 and ly1 - ly0 >= 20:
                                        crop_targets.append(
                                            masked.crop((lx0, ly0, lx1, ly1))
                                        )
                                    crop_targets.append(masked)
                                except Exception:
                                    pass

                            candidate_boxes: list[tuple[int, int, int, int]] = []
                            if lx1 - lx0 >= 40 and ly1 - ly0 >= 20:
                                candidate_boxes.append((lx0, ly0, lx1, ly1))
                            top_low = [
                                w
                                for w in low_ws
                                if (w["top"] + w["height"] / 2) <= ih * 0.55
                            ]
                            bot_low = [
                                w
                                for w in low_ws
                                if (w["top"] + w["height"] / 2) >= ih * 0.45
                            ]
                            if top_low and len(top_low) < len(low_ws):
                                tx0 = max(0, min(w["left"] for w in top_low) - 24)
                                ty0 = max(0, min(w["top"] for w in top_low) - 24)
                                tx1 = min(
                                    iw,
                                    max(w["left"] + w["width"] for w in top_low) + 24,
                                )
                                ty1 = min(
                                    ih,
                                    max(w["top"] + w["height"] for w in top_low) + 24,
                                )
                                if tx1 - tx0 >= 40 and ty1 - ty0 >= 20:
                                    candidate_boxes.append((tx0, ty0, tx1, ty1))
                            if bot_low and len(bot_low) < len(low_ws):
                                bx0 = max(0, min(w["left"] for w in bot_low) - 24)
                                by0 = max(0, min(w["top"] for w in bot_low) - 24)
                                bx1 = min(
                                    iw,
                                    max(w["left"] + w["width"] for w in bot_low) + 24,
                                )
                                by1 = min(
                                    ih,
                                    max(w["top"] + w["height"] for w in bot_low) + 24,
                                )
                                if bx1 - bx0 >= 40 and by1 - by0 >= 20:
                                    candidate_boxes.append((bx0, by0, bx1, by1))
                            candidate_boxes.append((0, 0, iw, int(ih * 0.55)))
                            candidate_boxes.append((0, int(ih * 0.45), iw, ih))
                            for cbox in candidate_boxes:
                                try:
                                    crop_targets.append(img_proc.crop(cbox))
                                except Exception:
                                    continue
                    except Exception:
                        pass

                # On bilingual pages (both low_ws and high_ws present), full-page OSD
                # blends Latin + non-Latin histograms (voting "Latin" or "Cyrillic"),
                # so probe the isolated low-confidence crop(s) BEFORE full-page OSD.
                probe_targets: list[Any] = []
                if low_ws and high_ws and crop_targets:
                    probe_targets.extend(crop_targets)
                    if not osd_checked:
                        probe_targets.append(img_proc)
                else:
                    if not osd_checked:
                        probe_targets.append(img_proc)
                    probe_targets.extend(crop_targets)

                tried_scripts: set[str] = set()
                best_rerun: (
                    tuple[
                        float,
                        str,
                        dict[str, Any],
                        list[tuple[tuple[int, int, int, int], float]] | None,
                    ]
                    | None
                ) = None
                installed_langs: set[str] | None = None

                for target_im in probe_targets:
                    try:
                        _, cand_scr = _extract_osd_info(
                            pytesseract, target_im, min_chars=10
                        )
                    except Exception:
                        continue
                    if (
                        cand_scr not in _OSD_SCRIPT_TO_TESSERACT
                        or cand_scr in tried_scripts
                    ):
                        continue
                    tried_scripts.add(cand_scr)
                    mapped_osd = _OSD_SCRIPT_TO_TESSERACT[cand_scr]
                    if installed_langs is None:
                        installed_langs = _get_tesseract_langs()
                    if mapped_osd not in installed_langs:
                        continue
                    cand_lang = _with_english_bilingual(mapped_osd, installed_langs)
                    try:
                        data_rerun, lines_rerun = get_raw_data_and_lines(
                            img_proc, lang=cand_lang
                        )
                    except Exception:
                        continue
                    r_confs = [
                        int(data_rerun["conf"][k])
                        for k in range(len(data_rerun["text"]))
                        if int(data_rerun["conf"][k]) > 0
                        and data_rerun["text"][k].strip()
                    ]
                    r_mean = (sum(r_confs) / len(r_confs)) if r_confs else 0.0
                    if best_rerun is None or r_mean > best_rerun[0]:
                        best_rerun = (r_mean, cand_lang, data_rerun, lines_rerun)
                    if r_confs and r_mean >= 70.0:
                        break

                if best_rerun is not None and (
                    best_rerun[0] > mean_conf or best_rerun[0] >= 60.0
                ):
                    _, tess_lang, best_data, best_lines = best_rerun
                    logger.debug(
                        "OSD script rerun selected '%s' (conf %.1f -> %.1f)",
                        tess_lang,
                        mean_conf,
                        best_rerun[0],
                    )
                    cached_hocr_lines = best_lines
                    all_words = []
                    process_data(best_data, "normal")
                    normal_word_count = _count_words(best_data)
                    did_script_rerun = True

        # F1.2: auto-detect language from text sample and re-run if needed
        if effective_source_lang == "auto" and all_words and not did_script_rerun:
            sample_text = " ".join(w["text"] for w in all_words[:50])
            if len(sample_text) > 20:
                try:
                    detected_lang = detect_langs(sample_text)[0].lang
                    mapped = _iso_to_tesseract_lang(detected_lang)
                    if mapped and mapped != "eng":
                        installed = _get_tesseract_langs()
                        if mapped in installed:
                            tess_lang = _with_english_bilingual(mapped, installed)
                            logger.debug(
                                "Auto-detected lang '%s' → re-running OCR with '%s'",
                                detected_lang,
                                tess_lang,
                            )
                            data_rerun, lines_rerun = get_raw_data_and_lines(
                                img_proc, lang=tess_lang
                            )
                            cached_hocr_lines = lines_rerun
                            all_words = []
                            process_data(data_rerun, "normal")
                            normal_word_count = _count_words(data_rerun)
                        else:
                            logger.warning(
                                "Tesseract lang pack '%s' for detected lang '%s' not installed",
                                mapped,
                                detected_lang,
                            )
                except Exception:
                    pass

        # F1.8: skip inverted pass when normal pass already produced dense coverage
        # or when dark-background inversion was already promoted upfront.
        _DENSE_THRESHOLD = 30
        run_inverted = (not used_dark_invert) and (normal_word_count < _DENSE_THRESHOLD)
        if run_inverted:
            try:
                from PIL import ImageOps

                img_inverted = ImageOps.invert(img.convert("RGB"))
                img_inv_proc = (
                    _preprocess_image(img_inverted) if use_preproc else img_inverted
                )
                data_inverted, _ = get_raw_data_and_lines(img_inv_proc, lang=tess_lang)
                # F1.8: accept inverted-only words only with conf >= 60
                process_data(data_inverted, "inverted", min_conf=60)
            except Exception:
                pass

        all_words.sort(key=lambda w: (w["top"], w["left"]))

        # F1.6: deduplicate by bbox IoU (>0.5 of smaller box), O(n log n) with bucketing
        unique_words: list[dict[str, Any]] = []
        for w in all_words:
            is_dup = False
            w_top = w["top"]
            w_h = max(w["height"], 1)
            # Only scan back through words with similar top (early-exit bucket)
            for existing in reversed(unique_words):
                if w_top - existing["top"] > w_h * 2.0:
                    break
                # IoU check — no text-equality requirement (F1.6)
                x1o = max(w["left"], existing["left"])
                y1o = max(w["top"], existing["top"])
                x2o = min(w["left"] + w["width"], existing["left"] + existing["width"])
                y2o = min(w["top"] + w["height"], existing["top"] + existing["height"])
                if x1o < x2o and y1o < y2o:
                    oa = (x2o - x1o) * (y2o - y1o)
                    smaller = min(
                        w["width"] * w["height"],
                        existing["width"] * existing["height"],
                    )
                    if smaller > 0 and oa > 0.5 * smaller:
                        is_dup = True
                        if w["conf"] > existing["conf"]:
                            existing.update(w)
                        break
            if not is_dup:
                unique_words.append(w)

        # F1.8: filter words accepted from inverted pass — require conf >= 60
        filtered_unique: list[dict[str, Any]] = []
        for w in unique_words:
            if w.get("source") == "inverted" and w["conf"] < 60:
                continue
            if w["height"] > img.height * 0.5:
                continue
            filtered_unique.append(w)
        unique_words = filtered_unique

        unique_words.sort(key=lambda w: w["top"])
        seg_lines: list[list[dict[str, Any]]] = []
        for w in unique_words:
            added = False
            w_cy = w["top"] + w["height"] / 2
            for line in seg_lines:
                # Use median for both cy and height to avoid Tesseract outlier traps
                sorted_line_by_top = sorted(line, key=lambda lw: lw["top"])
                mid_lw = sorted_line_by_top[len(line) // 2]
                l_cy = mid_lw["top"] + mid_lw["height"] / 2

                sorted_line_by_h = sorted(line, key=lambda lw: lw["height"])
                l_h = sorted_line_by_h[len(line) // 2]["height"]

                if abs(w_cy - l_cy) < l_h * 0.5:
                    line.append(w)
                    line.sort(key=lambda lw: lw["left"])
                    added = True
                    break
            if not added:
                seg_lines.append([w])
        for line in seg_lines:
            line.sort(key=lambda w: w["left"])
            if not line:
                continue

            # F1.5: junk filter only applies when the line has other text
            _JUNK_CHARS = {"|", "I", "l", "1", "!", "i", "_", "-", "—"}
            line_has_other = any(w["text"].strip() not in _JUNK_CHARS for w in line)
            filtered = []
            for w in line:
                t = w["text"].strip()
                if t in _JUNK_CHARS and line_has_other:
                    ratio = w["height"] / w["width"] if w["width"] > 0 else 1
                    if t in {"|", "I", "l", "1", "!", "i"} and ratio > 3.0:
                        continue
                    if t in {"_", "-", "—"} and ratio < 0.3:
                        continue
                filtered.append(w)
            line = filtered
            if not line:
                continue
            char_widths = [
                w["width"] / len(w["text"]) for w in line if len(w["text"]) > 0
            ]
            med_cw = sorted(char_widths)[len(char_widths) // 2] if char_widths else 10
            line_hs = sorted(w["height"] for w in line if w["height"] > 0)
            med_lh = line_hs[len(line_hs) // 2] if line_hs else 12

            def _is_icon_like_chunk(
                chunk: list[dict[str, Any]], med_h_val: float
            ) -> bool:
                if not chunk:
                    return True
                vis_chars = sum(
                    1
                    for w in chunk
                    for ch in w["text"]
                    if ch.isalnum() or unicodedata.category(ch) in ("Mn", "Mc")
                )
                mean_c = sum(w["conf"] for w in chunk) / len(chunk)
                max_wh = max((w["height"] for w in chunk), default=0)
                return (
                    vis_chars <= 3
                    or mean_c < 60.0
                    or (med_h_val > 0 and max_wh > 1.6 * med_h_val)
                )

            line_min_top = min(w["top"] for w in line)
            line_max_bot = max(w["top"] + w["height"] for w in line)
            gap_thr = max(med_cw * 3.5, med_lh * 1.6)
            cur = [line[0]]
            for i in range(1, len(line)):
                prev_w = line[i - 1]
                next_w = line[i]
                prev_right = prev_w["left"] + prev_w["width"]
                next_left = next_w["left"]
                gap = next_left - prev_right
                should_split = gap > gap_thr
                if (
                    should_split
                    and gap <= med_lh * 14.0
                    and hasattr(img, "crop")
                    and hasattr(img, "size")
                ):
                    right_chunk = [next_w]
                    for j in range(i + 1, len(line)):
                        if (
                            line[j]["left"]
                            - (line[j - 1]["left"] + line[j - 1]["width"])
                            > gap_thr
                        ):
                            break
                        right_chunk.append(line[j])

                    if not _is_icon_like_chunk(cur, med_lh) and not _is_icon_like_chunk(
                        right_chunk, med_lh
                    ):
                        try:
                            iw_g, ih_g = img.size
                            gx0 = max(0, int(prev_right) + 1)
                            gx1 = min(int(iw_g), int(next_left) - 1)
                            gy0 = max(0, int(line_min_top - med_lh * 0.40))
                            gy1 = min(int(ih_g), int(line_max_bot + med_lh * 0.35))
                            if gx1 - gx0 >= 8 and gy1 - gy0 >= 6:
                                gap_rgb = img.crop((gx0, gy0, gx1, gy1)).convert("RGB")
                                gw_c, gh_c = gap_rgb.size
                                px_list = list(_flat_pixels(gap_rgb))
                                tot_px = len(px_list)
                                edge_lumas: list[float] = []
                                edge_chromas: list[int] = []
                                if gw_c > 0 and gh_c > 0 and tot_px == gw_c * gh_c:
                                    for ex in range(gw_c):
                                        for ey in (0, gh_c - 1):
                                            er, eg, eb = px_list[ey * gw_c + ex]
                                            edge_lumas.append(
                                                (er * 299 + eg * 587 + eb * 114)
                                                / 1000.0
                                            )
                                            edge_chromas.append(
                                                max(er, eg, eb) - min(er, eg, eb)
                                            )
                                if edge_lumas:
                                    edge_lumas.sort()
                                    edge_chromas.sort()
                                    bg_luma = edge_lumas[len(edge_lumas) // 2]
                                    bg_chroma = edge_chromas[len(edge_chromas) // 2]
                                else:
                                    bg_luma = 255.0
                                    bg_chroma = 0
                                ink_px = sum(
                                    1
                                    for r_v, g_v, b_v in px_list
                                    if abs(
                                        (r_v * 299 + g_v * 587 + b_v * 114) / 1000.0
                                        - bg_luma
                                    )
                                    > 45.0
                                    and abs(
                                        (max(r_v, g_v, b_v) - min(r_v, g_v, b_v))
                                        - bg_chroma
                                    )
                                    < 60
                                )
                                ink_ratio = (ink_px / tot_px) if tot_px > 0 else 0.0
                                if 0.02 < ink_ratio <= 0.35:
                                    should_split = False
                                    from PIL import ImageOps

                                    neighbor_txt = (
                                        " ".join(w["text"] for w in cur)
                                        + " "
                                        + " ".join(w["text"] for w in right_chunk)
                                    )
                                    neighbor_fam = _dominant_script_family(neighbor_txt)
                                    gap_for_ocr = (
                                        ImageOps.invert(gap_rgb)
                                        if bg_luma < 110.0
                                        else gap_rgb
                                    )
                                    padded_gap = ImageOps.expand(
                                        gap_for_ocr, border=16, fill=(255, 255, 255)
                                    )
                                    primary_lang = tess_lang.split("+")[0]
                                    ocr_attempts = [
                                        (tess_lang, "--psm 7"),
                                        (tess_lang, "--psm 8"),
                                    ]
                                    if primary_lang != tess_lang:
                                        ocr_attempts.append((primary_lang, "--psm 7"))

                                    for cand_l, psm_cfg in ocr_attempts:
                                        try:
                                            rec_txt = pytesseract.image_to_string(
                                                padded_gap,
                                                lang=cand_l,
                                                config=psm_cfg,
                                            )
                                        except Exception:
                                            continue
                                        if not isinstance(rec_txt, str):
                                            break
                                        cleaned_rec = " ".join(rec_txt.split()).strip(
                                            " '\"‘’“”|"
                                        )
                                        if not cleaned_rec:
                                            continue
                                        if neighbor_fam is not None:
                                            ok_script = any(
                                                ch.isalpha()
                                                and _classify_alpha_script(ch)
                                                == neighbor_fam
                                                for ch in cleaned_rec
                                            )
                                        else:
                                            ok_script = any(
                                                ch.isalnum() for ch in cleaned_rec
                                            )
                                        if ok_script:
                                            cur.append(
                                                {
                                                    "text": cleaned_rec,
                                                    "left": gx0,
                                                    "top": int(
                                                        min(
                                                            prev_w["top"],
                                                            next_w["top"],
                                                        )
                                                    ),
                                                    "width": max(1, gx1 - gx0),
                                                    "height": int(med_lh),
                                                    "conf": 75,
                                                    "source": "gap_recovery",
                                                }
                                            )
                                            break
                        except Exception:
                            pass

                if should_split:
                    seg_cw = _median_char_width(cur)
                    process_individual_segment(
                        cur,
                        segments,
                        image_path,
                        use_ai,
                        img,
                        vision_model,
                        measured_char_width=seg_cw,
                    )
                    cur = []
                cur.append(next_w)
            if cur:
                seg_cw = _median_char_width(cur)
                process_individual_segment(
                    cur,
                    segments,
                    image_path,
                    use_ai,
                    img,
                    vision_model,
                    measured_char_width=seg_cw,
                )
        # Phase 2: per-line size from Tesseract hOCR (reusing single-pass lines when available)
        try:
            hocr_lines = (
                cached_hocr_lines
                if cached_hocr_lines is not None
                else _hocr_line_sizes(img_proc, lang=tess_lang)
            )
            if hocr_lines:
                _assign_hocr_sizes(segments, hocr_lines)
        except Exception as e:
            logger.debug("hOCR font size extraction failed: %s", e)
    except Exception as e:
        logger.error(
            "Segment extraction failed for %s: %s\n%s",
            image_path,
            e,
            traceback.format_exc(),
        )
    return segments


def process_page(
    args: "tuple[Any, ...]",
) -> "dict[str, Any]":
    """Process one page image and return the extracted slide payload.

    Args:
        args: A tuple containing:
            - pdf_path_str: Path to the original PDF.
            - image_path: Path to the rasterized page image.
            - i: Page index.
            - use_ai_ocr: Whether to use AI for OCR.
            - force_ocr: Whether to force OCR over digital extraction.
            - vision_model: Name of the AI vision model to use.
            - source_lang: Source language hint (F1.2), default "auto".
            - pre_digital: Optional pre-extracted (pdf_w, pdf_h, text, words, page_chars).

    Returns:
        A dictionary containing the slide number, segments, full text, and image path.
    """
    pre_digital = args[7] if len(args) >= 8 else None
    if len(args) >= 7:
        (
            pdf_path_str,
            image_path,
            i,
            use_ai_ocr,
            force_ocr,
            vision_model,
            source_lang,
        ) = args[:7]
    else:
        pdf_path_str, image_path, i, use_ai_ocr, force_ocr, vision_model = args[:6]
        source_lang = "auto"

    item: dict[str, Any] = {
        "slide_num": i + 1,
        "segments": [],
        "full_text": "",
        "image_path": image_path,
        "lang": "unknown",
    }

    try:
        # 1. Native Digital Extraction (pypdfium2)
        # F1.9: condition is `not force_ocr` only (AI-OCR checkbox does not disable digital)
        got_digital = False
        digital_segments: list[dict[str, Any]] = []
        if not force_ocr:
            try:
                has_uncovered_images = False
                if pre_digital is not None:
                    if len(pre_digital) >= 6:
                        (
                            pdf_w,
                            pdf_h,
                            text,
                            words,
                            page_chars,
                            has_uncovered_images,
                        ) = pre_digital[:6]
                    else:
                        pdf_w, pdf_h, text, words, page_chars = pre_digital[:5]
                else:
                    pdfium = _get_pdfium()
                    pdf_doc = pdfium.PdfDocument(pdf_path_str)
                    try:
                        page = pdf_doc[i]
                        pdf_w, pdf_h = _get_pdfium_page_size(page)
                        text, words, page_chars = _extract_digital_words_pdfium(
                            page, pdf_w, pdf_h
                        )
                        page_area_probe = pdf_w * pdf_h
                        word_area_probe = sum(
                            max(0.0, w["x1"] - w["x0"])
                            * max(0.0, w["bottom"] - w["top"])
                            for w in words
                        )
                        cov_probe = (
                            (word_area_probe / page_area_probe)
                            if page_area_probe > 0
                            else 0.0
                        )
                        has_uncovered_images = _page_has_uncovered_raster_images(
                            page, pdf_w, pdf_h, words, cov_probe
                        )
                    finally:
                        close_doc = getattr(pdf_doc, "close", None)
                        if callable(close_doc):
                            try:
                                close_doc()
                            except Exception:
                                pass

                if (
                    text
                    and len(text.strip()) > 50
                    and _has_corrupted_digital_encoding(text, words)
                ):
                    logger.debug(
                        "Page %d: discarding corrupted digital text layer in favour of OCR",
                        i + 1,
                    )
                elif text and len(text.strip()) > 50:
                    pil_image = _get_pillow_image()
                    img = pil_image.open(image_path)
                    img_w, img_h = img.size

                    scale_x = img_w / pdf_w
                    scale_y = img_h / pdf_h

                    segments: list[dict[str, Any]] = []
                    words = list(words)
                    words.sort(key=lambda w: (w["top"], w["x0"]))

                    med_h = (
                        sorted([w["height"] for w in words])[len(words) // 2]
                        if words
                        else 12
                    )

                    lines: list[list[dict[str, Any]]] = []
                    for w in words:
                        w_h = max(
                            float(w.get("height") or (w["bottom"] - w["top"])), 1.0
                        )
                        w_cy = (w["top"] + w["bottom"]) / 2.0
                        added = False
                        for existing_line in lines:
                            sorted_by_top = sorted(
                                existing_line, key=lambda lw: lw["top"]
                            )
                            mid_lw = sorted_by_top[len(existing_line) // 2]
                            l_cy = (mid_lw["top"] + mid_lw["bottom"]) / 2.0
                            sorted_by_h = sorted(
                                existing_line,
                                key=lambda lw: (
                                    lw.get("height") or (lw["bottom"] - lw["top"])
                                ),
                            )
                            mid_h_w = sorted_by_h[len(existing_line) // 2]
                            l_h = max(
                                float(
                                    mid_h_w.get("height")
                                    or (mid_h_w["bottom"] - mid_h_w["top"])
                                ),
                                1.0,
                            )
                            if abs(w_cy - l_cy) <= max(l_h, w_h) * 0.5:
                                existing_line.append(w)
                                added = True
                                break
                        if not added:
                            lines.append([w])

                    for line in lines:
                        line.sort(key=lambda w: w["x0"])
                        if not line:
                            continue

                        # F1.10: per-word char width → take median of those ratios
                        char_widths = [
                            (w["x1"] - w["x0"]) / max(1, len(w["text"]))
                            for w in line
                            if len(w["text"]) > 0
                        ]
                        if char_widths:
                            med_char_w = sorted(char_widths)[len(char_widths) // 2]
                        else:
                            med_char_w = med_h * 0.5

                        line_hs = sorted(
                            (w.get("height") or (w["bottom"] - w["top"]))
                            for w in line
                            if (w.get("height") or (w["bottom"] - w["top"])) > 0
                        )
                        line_med_h = line_hs[len(line_hs) // 2] if line_hs else med_h
                        gap_threshold = max(med_char_w * 3.5, line_med_h * 1.6)

                        current_chunk = [line[0]]
                        for idx in range(1, len(line)):
                            gap = line[idx]["x0"] - line[idx - 1]["x1"]
                            if gap > gap_threshold:
                                segments.append(
                                    merge_words(
                                        current_chunk,
                                        scale_x,
                                        scale_y,
                                        img_h,
                                        page_chars,
                                    )
                                )
                                current_chunk = []
                            current_chunk.append(line[idx])
                        if current_chunk:
                            segments.append(
                                merge_words(
                                    current_chunk,
                                    scale_x,
                                    scale_y,
                                    img_h,
                                    page_chars,
                                )
                            )

                    if not has_uncovered_images and _image_has_uncovered_visual_text(
                        img, segments
                    ):
                        has_uncovered_images = True

                    if hasattr(img, "close"):
                        try:
                            img.close()
                        except Exception:
                            pass

                    # If visual/outlined letterhead was discovered on a scale=2 page,
                    # upgrade rasterization of this single page to scale=4 (288 DPI).
                    if (
                        has_uncovered_images
                        and pdf_w > 0
                        and img_w < pdf_w * 3.0
                        and os.path.isfile(pdf_path_str)
                    ):
                        try:
                            pdfium_up = _get_pdfium()
                            up_doc = pdfium_up.PdfDocument(pdf_path_str)
                            try:
                                up_bmp = up_doc[i].render(scale=4)
                                up_pil = up_bmp.to_pil()
                                new_w, new_h = up_pil.size
                                up_pil.save(image_path, format="JPEG", quality=90)
                                if hasattr(up_bmp, "close"):
                                    up_bmp.close()
                                if hasattr(up_pil, "close"):
                                    up_pil.close()
                                if new_w > img_w and img_w > 0 and img_h > 0:
                                    rx = new_w / float(img_w)
                                    ry = new_h / float(img_h)
                                    for dseg in segments:
                                        dbb = dseg.get("bbox")
                                        if dbb and len(dbb) >= 4:
                                            dseg["bbox"] = [
                                                dbb[0] * rx,
                                                dbb[1] * ry,
                                                dbb[2] * rx,
                                                dbb[3] * ry,
                                            ]
                                        if dseg.get("min_word_height"):
                                            dseg["min_word_height"] *= ry
                                        if dseg.get("char_width"):
                                            dseg["char_width"] *= rx
                                        if dseg.get("font_px"):
                                            dseg["font_px"] *= ry
                            finally:
                                if hasattr(up_doc, "close"):
                                    up_doc.close()
                        except Exception:
                            pass

                    # F1.7: check coverage; supplement with OCR when sparse or mixed
                    page_area = pdf_w * pdf_h
                    digital_word_area = sum(
                        (w["x1"] - w["x0"]) * (w["bottom"] - w["top"]) for w in words
                    )
                    digital_coverage = (
                        digital_word_area / page_area if page_area > 0 else 1.0
                    )

                    digital_segments = segments
                    item["full_text"] = text

                    if digital_coverage >= 0.02 and not has_uncovered_images:
                        item["segments"] = segments
                        got_digital = True
                    elif has_uncovered_images:
                        logger.debug(
                            "Page %d: supplementing %d digital segments with OCR for uncovered visual/image content",
                            i + 1,
                            len(segments),
                        )

            except Exception as e:
                logger.debug("Digital extraction failed on page %d: %s", i, e)

        if not got_digital:
            dig_masks = [list(db["bbox"]) for db in digital_segments if db.get("bbox")]
            if dig_masks:
                try:
                    ocr_segs = get_segments_hybrid(
                        image_path,
                        use_ai=use_ai_ocr,
                        vision_model=vision_model,
                        source_lang=source_lang,
                        mask_bboxes=dig_masks,
                    )
                except TypeError:
                    ocr_segs = get_segments_hybrid(
                        image_path,
                        use_ai=use_ai_ocr,
                        vision_model=vision_model,
                        source_lang=source_lang,
                    )
            else:
                ocr_segs = get_segments_hybrid(
                    image_path,
                    use_ai=use_ai_ocr,
                    vision_model=vision_model,
                    source_lang=source_lang,
                )

            # F1.7: merge OCR with sparse digital segments (non-overlapping only)
            if digital_segments:
                merged: list[dict[str, Any]] = list(digital_segments)
                for seg in ocr_segs:
                    if not seg.get("bbox"):
                        merged.append(seg)
                        continue
                    overlaps = any(
                        _bbox_iou_exceeds(seg["bbox"], db["bbox"], 0.3)
                        for db in digital_segments
                        if db.get("bbox")
                    )
                    if not overlaps:
                        merged.append(seg)
                item["segments"] = merged
            else:
                item["segments"] = ocr_segs

            item["full_text"] = "\n".join(s["text"] for s in item["segments"])

        # F1.4: full-page AI OCR fallback when page has zero segments
        if use_ai_ocr and not item["segments"]:
            logger.debug(
                "Page %d: zero segments; attempting full-page AI OCR fallback", i
            )
            try:
                ai_text = ocr_with_ollama(image_path, model=vision_model)
                if ai_text:
                    pil_image = _get_pillow_image()
                    _ai_img = pil_image.open(image_path)
                    _ai_w, _ai_h = _ai_img.size
                    item["segments"] = [
                        {
                            "text": ai_text,
                            "bbox": (0, 0, _ai_w, _ai_h),
                            "min_word_height": None,
                            "method": "AI OCR (Page)",
                        }
                    ]
                    item["full_text"] = ai_text
            except Exception as e:
                logger.warning("Full-page AI OCR fallback failed page %d: %s", i, e)

        if item["segments"]:
            item["segments"] = _merge_paragraph_segments(item["segments"])
            item["full_text"] = "\n".join(
                s["text"] for s in item["segments"] if s.get("text")
            )

    except Exception as e:
        item["full_text"] = f"Error: {e}"

    return item


def _bbox_iou_exceeds(a: "list[float]", b: "list[float]", threshold: float) -> bool:
    """Return True when the IoU of two [x,y,w,h] bboxes exceeds threshold."""
    x1o = max(a[0], b[0])
    y1o = max(a[1], b[1])
    x2o = min(a[0] + a[2], b[0] + b[2])
    y2o = min(a[1] + a[3], b[1] + b[3])
    if x1o >= x2o or y1o >= y2o:
        return False
    oa = (x2o - x1o) * (y2o - y1o)
    smaller = min(a[2] * a[3], b[2] * b[3])
    return smaller > 0 and oa > threshold * smaller


def _safe_stem(stem: str) -> str:
    """Sanitize a filename stem to [A-Za-z0-9._-] (F1.18)."""
    return re.sub(r"[^A-Za-z0-9._\-]", "_", stem)


def _process_text_file(
    txt_path: Path, doc_dir: Path, progress_callback: Any | None = None
) -> "Path | None":
    """Extract paragraphs from a .txt file into input_data.json.

    Args:
        txt_path: Path to the input .txt file.
        doc_dir: Target directory for the extracted output.
        progress_callback: Optional callback for progress reporting.

    Returns:
        The doc_dir Path on success, or None on failure.
    """
    if progress_callback:
        progress_callback(f"Reading text file {txt_path.name}...", 10)

    try:
        with open(txt_path, encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        if progress_callback:
            progress_callback(f"Failed to read file: {e}", 0)
        return None

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", content) if p.strip()]
    if not paragraphs:
        paragraphs = [line.strip() for line in content.splitlines() if line.strip()]

    if len(paragraphs) == 1 and "\n" in paragraphs[0]:
        lines = [line.strip() for line in paragraphs[0].splitlines() if line.strip()]
        paragraphs = [" ".join(lines[i : i + 10]) for i in range(0, len(lines), 10)]

    if not paragraphs:
        if progress_callback:
            progress_callback("No text content found.", 0)
        return None

    detected_lang = "unknown"
    try:
        sample = " ".join(paragraphs[:5])[:1000]
        detected_lang = detect_langs(sample)[0].lang
    except Exception:
        pass

    data = []
    for i, para in enumerate(paragraphs):
        data.append(
            {
                "slide_num": i + 1,
                "segments": [{"text": para, "bbox": None, "method": "Text"}],
                "full_text": para,
                "image_path": None,
                "lang": detected_lang,
            }
        )

    json_path = doc_dir / "input_data.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    if progress_callback:
        progress_callback(f"Extracted {len(data)} paragraphs.", 100)
    return doc_dir


def _resolve_non_colliding_doc_dir(
    output_dir: Path, raw_stem: str, fallback: str = "document"
) -> Path:
    """Resolve ``output_dir / <safe_stem>`` with sequential ``_2``, ``_3`` suffixes."""
    base_stem = _safe_stem(raw_stem) or fallback
    doc_dir = output_dir / base_stem
    k = 2
    while doc_dir.exists() and (not doc_dir.is_dir() or any(doc_dir.iterdir())):
        doc_dir = output_dir / f"{base_stem}_{k}"
        k += 1
    return doc_dir


def _prepare_single_slide_image(src_path: Path, target_path: Path) -> None:
    """Copy a single-image input, normalizing EXIF orientation and pixel ceiling."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        shutil.copy(src_path, target_path)
        return

    needs_transform = False
    try:
        with Image.open(src_path) as probe_img:
            w, h = probe_img.size
            exif = probe_img.getexif()
            orientation = exif.get(0x0112) if exif else None
            needs_transform = (
                orientation not in (None, 1) or (w * h) > MAX_EXTRACT_PAGE_PIXELS
            )
    except Exception:
        shutil.copy(src_path, target_path)
        return

    if not needs_transform:
        shutil.copy(src_path, target_path)
        return

    img: Any = None
    transposed: Any = None
    final_img: Any = None
    try:
        img = Image.open(src_path)
        transposed = ImageOps.exif_transpose(img)
        if transposed is not img:
            img.close()
            img = None
        work = transposed
        tw, th = work.size
        if tw * th > MAX_EXTRACT_PAGE_PIXELS:
            ratio = math.sqrt(MAX_EXTRACT_PAGE_PIXELS / (tw * th))
            nw = max(1, int(tw * ratio))
            nh = max(1, int(th * ratio))
            lanczos = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
            resized = work.resize((nw, nh), lanczos)
            work.close()
            transposed = None
            final_img = resized
        else:
            final_img = work
            transposed = None

        ext = target_path.suffix.lower()
        if ext in (".jpg", ".jpeg"):
            if final_img.mode not in ("RGB", "L"):
                rgb = final_img.convert("RGB")
                final_img.close()
                final_img = rgb
            final_img.save(target_path, format="JPEG", quality=92, optimize=True)
        else:
            final_img.save(target_path, format="PNG", optimize=True)
    finally:
        for handle in (final_img, transposed, img):
            if handle is not None and hasattr(handle, "close"):
                try:
                    handle.close()
                except Exception:
                    pass


def process_file(
    pdf_path: Path,
    output_dir: Path,
    progress_callback: Any | None = None,
    folder_name: str | None = None,
    use_ai_ocr: bool = False,
    force_ocr: bool = False,
    vision_model: str = "glm-ocr",
    source_lang: str = "auto",  # F1.2
    cancel_check: Any | None = None,
) -> "Path | None":
    """Extract a PDF, image, or text file into a translation workspace directory.

    Args:
        pdf_path: Path to the input file.
        output_dir: Output directory where the data will be placed.
        progress_callback: Callback function to report extraction progress.
        folder_name: Override for the output folder name.
        use_ai_ocr: Whether to use AI for OCR.
        force_ocr: Whether to force OCR for digital PDFs.
        vision_model: The AI vision model to use.
        source_lang: Source language hint for Tesseract (F1.2).

    Returns:
        The output directory path if successful, None otherwise.
    """
    if not pdf_path.is_file():
        logger.error("Input path is not a file: %s", pdf_path)
        return None

    if cancel_check and cancel_check():
        logger.info("Extraction cancelled before start: %s", pdf_path.name)
        return None

    if folder_name:
        file_stem = folder_name
    else:
        file_stem = pdf_path.stem

    # F1.18: sanitize stem and handle directory collisions (_2, _3, ...)
    doc_dir = _resolve_non_colliding_doc_dir(output_dir, file_stem, fallback="document")

    if progress_callback:
        progress_callback(f"Starting extraction for {pdf_path.name}...", 0)
    else:
        logger.info("Extracting: %s", pdf_path.name)

    img_dir = doc_dir / "images"
    doc_dir.mkdir(parents=True, exist_ok=True)
    img_dir.mkdir(parents=True, exist_ok=True)

    if pdf_path.suffix.lower() == ".txt":
        return _process_text_file(pdf_path, doc_dir, progress_callback)

    image_paths: list[str] = []
    pre_extracted: dict[
        int,
        tuple[
            float,
            float,
            str,
            list[dict[str, Any]],
            list[tuple[float, float, float, float, float]],
            bool,
        ],
    ] = {}

    if pdf_path.suffix.lower() in [".jpg", ".jpeg", ".png"]:
        msg = "   -> Processing Single Image..."
        if progress_callback:
            progress_callback(msg, 10)
        else:
            logger.info(msg)

        target_path = img_dir / f"slide_1{pdf_path.suffix.lower()}"
        _prepare_single_slide_image(pdf_path, target_path)
        image_paths = [str(target_path)]

    else:
        msg = "   -> Rasterizing (pypdfium2)..."
        if progress_callback:
            progress_callback(msg, 10)
        else:
            logger.info(msg)

        page_scales: list[int] | None = None
        if not force_ocr:
            page_scales, pre_extracted = _probe_pdf_digital_pages(pdf_path)

        try:
            if page_scales is not None:
                image_paths = rasterize_pdf(pdf_path, img_dir, scales=page_scales)
            else:
                image_paths = rasterize_pdf(pdf_path, img_dir)
        except Exception as e:
            err = f"Rasterization failed: {e}"
            if progress_callback:
                progress_callback(err, 0)
            else:
                logger.error(err)
            return None

    # F1.14: cap workers at 2 when use_ai_ocr to avoid overloading Ollama
    base_cpu = min(os.cpu_count() or 4, 8)
    cpu_count = min(2, base_cpu) if use_ai_ocr else base_cpu

    msg = f"   -> Processing {len(image_paths)} slides..."
    if progress_callback:
        progress_callback(msg, 20)

    tasks: list[tuple[Any, ...]] = [
        (
            str(pdf_path),
            p,
            i,
            use_ai_ocr,
            force_ocr,
            vision_model,
            source_lang,
            pre_extracted.get(i),
        )
        for i, p in enumerate(image_paths)
    ]

    extracted_data: list[dict[str, Any]] = []
    total = len(tasks)
    if total <= 1:
        for completed_idx, task in enumerate(tasks, start=1):
            result = process_page(task)
            if cancel_check and cancel_check():
                logger.info("Extraction cancelled mid-run: %s", pdf_path.name)
                return None
            extracted_data.append(result)
            if progress_callback:
                percent = 20 + int((completed_idx / total) * 60)
                progress_callback(f"Extracting slide {completed_idx}/{total}", percent)
    else:
        executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=min(cpu_count, total)
        )
        cancelled_mid_run = False
        try:
            futures = [executor.submit(process_page, t) for t in tasks]
            completed = 0
            for fut in concurrent.futures.as_completed(futures):
                if cancel_check and cancel_check():
                    cancelled_mid_run = True
                    logger.info("Extraction cancelled mid-run: %s", pdf_path.name)
                    return None
                extracted_data.append(fut.result())
                completed += 1
                if progress_callback:
                    percent = 20 + int((completed / total) * 60)
                    progress_callback(f"Extracting slide {completed}/{total}", percent)
        finally:
            executor.shutdown(
                wait=not cancelled_mid_run, cancel_futures=cancelled_mid_run
            )

    if cancel_check and cancel_check():
        return None

    extracted_data.sort(key=lambda x: x["slide_num"])

    msg = "   -> Detecting languages..."
    if progress_callback:
        progress_callback(msg, 85)

    for item in extracted_data:
        full_text = item["full_text"]
        if len(full_text) > 20:
            try:
                item["lang"] = detect_langs(full_text)[0].lang
            except Exception:
                item["lang"] = "unknown"

    json_path = doc_dir / "input_data.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(extracted_data, f, indent=2, ensure_ascii=False)

    if progress_callback:
        progress_callback("Extraction complete.", 100)
    return doc_dir


_SUPPORTED_MERGE_EXTS: tuple[str, ...] = (".pdf", ".jpg", ".jpeg", ".png", ".txt")


def process_files_merged(
    file_paths: Sequence[Path | str],
    output_base_dir: Path | str,
    merged_name: str | None = None,
    force_ocr: bool = False,
    use_ai_ocr: bool = False,
    vision_model: str = "glm-ocr:latest",
    progress_callback: Any = None,
    source_lang: str = "auto",
    cancel_check: Callable[[], bool] | None = None,
    source_names: Sequence[str] | None = None,
) -> Path | None:
    """Extract multiple input files and merge their pages into one workspace.

    Accepts 1+ ``.pdf``, ``.jpg``, ``.jpeg``, ``.png``, or ``.txt`` files in
    exact order, extracts each into an isolated temporary folder, copies/renames
    page images sequentially to ``images/slide_1.<ext> .. images/slide_K.<ext>``,
    and writes a unified ``input_data.json`` ready for ``process_folder``.
    """
    paths = [Path(p) for p in file_paths]
    if not paths:
        logger.error("process_files_merged received no input files")
        return None

    if source_names is not None and len(source_names) != len(paths):
        logger.error(
            "source_names length (%d) does not match file_paths length (%d)",
            len(source_names),
            len(paths),
        )
        return None

    display_names = [
        (Path(source_names[i]).name or fp.name) if source_names is not None else fp.name
        for i, fp in enumerate(paths)
    ]

    if cancel_check and cancel_check():
        logger.info("Merged extraction cancelled before start")
        return None

    for fp in paths:
        if not fp.is_file():
            logger.error("Input path is not a file: %s", fp)
            return None
        if fp.suffix.lower() not in _SUPPORTED_MERGE_EXTS:
            logger.error("Unsupported file type for merged extraction: %s", fp)
            return None

    out_base = Path(output_base_dir)
    stage_root = Path(tempfile.mkdtemp(prefix="loctran_merge_"))
    stage_root_resolved = stage_root.resolve()
    stage_images = stage_root / "merged_images"
    stage_images.mkdir(parents=True, exist_ok=True)
    try:
        total_files = len(paths)
        merged_data: list[dict[str, Any]] = []
        next_page_num = 1

        for idx, fp in enumerate(paths):
            src_label = display_names[idx]
            if cancel_check and cancel_check():
                logger.info(
                    "Merged extraction cancelled before file %d/%d",
                    idx + 1,
                    total_files,
                )
                return None

            def _sub_progress(
                msg: str,
                pct: int,
                _idx: int = idx,
                _name: str = src_label,
            ) -> None:
                if progress_callback:
                    clamped = max(0, min(100, int(pct)))
                    scaled = int(((_idx * 100) + clamped) / total_files)
                    progress_callback(
                        f"[{_idx + 1}/{total_files}] {_name}: {msg}",
                        min(99, scaled),
                    )

            part_base = stage_root / "part_current"
            part_base.mkdir(parents=True, exist_ok=True)
            try:
                sub_doc = process_file(
                    fp,
                    part_base,
                    progress_callback=_sub_progress if progress_callback else None,
                    folder_name=f"doc_{idx:03d}",
                    use_ai_ocr=use_ai_ocr,
                    force_ocr=force_ocr,
                    vision_model=vision_model,
                    source_lang=source_lang,
                    cancel_check=cancel_check,
                )

                if cancel_check and cancel_check():
                    logger.info(
                        "Merged extraction cancelled during file %d/%d",
                        idx + 1,
                        total_files,
                    )
                    return None

                if sub_doc is None:
                    logger.warning("Extraction produced no output for %s", fp)
                    continue

                sub_json = Path(sub_doc) / "input_data.json"
                if not sub_json.is_file():
                    logger.warning("Missing input_data.json for %s", fp)
                    continue

                with open(sub_json, encoding="utf-8") as jf:
                    slides = json.load(jf)
                if isinstance(slides, list):
                    for raw_slide in slides:
                        if not isinstance(raw_slide, dict):
                            continue
                        slide = dict(raw_slide)
                        old_img = slide.get("image_path")
                        if isinstance(old_img, str) and old_img:
                            old_img_path = Path(old_img)
                            ext = old_img_path.suffix.lower() or ".jpg"
                            staged_name = f"slide_{next_page_num}{ext}"
                            staged_img = stage_images / staged_name
                            if old_img_path.is_file():
                                if old_img_path.resolve().is_relative_to(
                                    stage_root_resolved
                                ):
                                    shutil.move(str(old_img_path), str(staged_img))
                                else:
                                    shutil.copy2(old_img_path, staged_img)
                            slide["_staged_img_name"] = staged_name
                        else:
                            slide["_staged_img_name"] = None

                        slide["slide_num"] = next_page_num
                        slide["page"] = next_page_num
                        slide["source_file"] = src_label
                        merged_data.append(slide)
                        next_page_num += 1
            finally:
                shutil.rmtree(part_base, ignore_errors=True)

        if cancel_check and cancel_check():
            return None

        if not merged_data:
            logger.warning("Merged extraction produced zero pages")
            return None

        out_base.mkdir(parents=True, exist_ok=True)
        raw_name = (
            merged_name if merged_name else f"{Path(display_names[0]).stem}_merged"
        )
        doc_dir = _resolve_non_colliding_doc_dir(out_base, raw_name, fallback="merged")

        img_dir = doc_dir / "images"
        doc_dir.mkdir(parents=True, exist_ok=True)
        img_dir.mkdir(parents=True, exist_ok=True)

        for slide in merged_data:
            if cancel_check and cancel_check():
                shutil.rmtree(doc_dir, ignore_errors=True)
                return None

            staged_name = slide.pop("_staged_img_name", None)
            if isinstance(staged_name, str) and staged_name:
                src_staged = stage_images / staged_name
                dest_img = img_dir / staged_name
                if src_staged.is_file():
                    shutil.move(str(src_staged), str(dest_img))
                slide["image_path"] = str(dest_img)
            else:
                slide["image_path"] = None

        json_path = doc_dir / "input_data.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(merged_data, f, indent=2, ensure_ascii=False)

        if progress_callback:
            progress_callback("Merged extraction complete.", 100)
        return doc_dir
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="PDF Extractor (Commercial Safe)")
    parser.add_argument("input_path", help="Path to PDF or folder")
    parser.add_argument("--output", help="Output directory")
    parser.add_argument(
        "--force-ocr",
        action="store_true",
        help="Ignore digital text and force fresh OCR",
    )
    parser.add_argument(
        "--use-ai-ocr",
        action="store_true",
        # F1.19: removed stale "DeepSeek" reference
        help="Use Ollama vision model for OCR segments (slower but better for tables/handwriting)",
    )
    # F1.2: source-lang CLI flag
    parser.add_argument(
        "--source-lang",
        default="auto",
        help="Source language ISO code (e.g. ja, zh-cn) or 'auto' for auto-detect",
    )

    args = parser.parse_args()

    input_path = Path(args.input_path).resolve()

    if args.output:
        output_dir = Path(args.output).resolve()
    else:
        if input_path.is_file():
            output_dir = input_path.parent / "outputs"
        else:
            output_dir = input_path / "outputs"

    if not check_dependencies():
        return

    files = []
    valid_exts = [".pdf", ".jpg", ".jpeg", ".png", ".txt"]

    if input_path.is_file() and input_path.suffix.lower() in valid_exts:
        files.append(input_path)
    elif input_path.is_dir():
        for ext in valid_exts:
            files.extend(list(input_path.glob(f"*{ext}")))

    if not files:
        logger.warning("No supported files (PDF/Images/Text) found in %s.", input_path)
        return

    for f in files:
        process_file(
            f,
            output_dir,
            force_ocr=args.force_ocr,
            use_ai_ocr=args.use_ai_ocr,
            source_lang=args.source_lang,
        )


if __name__ == "__main__":
    main()
