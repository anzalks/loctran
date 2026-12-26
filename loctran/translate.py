from __future__ import annotations

import argparse
import ast
import concurrent.futures
import html as _html
import json
import logging
import os
import re
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Callable

from PIL import Image  # type: ignore

from loctran.exceptions import DependencyError, TranslationError
from loctran.render import get_overlay_html

DEBUG_MODE = os.getenv("LOCTRAN_DEBUG")
logger = logging.getLogger("loctran.translate")
DEFAULT_MODEL = "translategemma:4b"
DEFAULT_LANG = "English"
BATCH_SIZE = 5

# F3.1 / F3.3 — tuneable via environment
_TRANSLATE_TIMEOUT = int(os.getenv("LOCTRAN_TRANSLATE_TIMEOUT", "120"))
_TRANSLATE_NUM_CTX = int(os.getenv("LOCTRAN_NUM_CTX", "8192"))
_TRANSLATE_OPTIONS: dict[str, Any] = {"temperature": 0, "num_ctx": _TRANSLATE_NUM_CTX}
LOCTRAN_TRANSLATE_WORKERS = int(os.getenv("LOCTRAN_TRANSLATE_WORKERS", "2"))

# F3.7 — filter segments that contain at least one word character (Unicode-aware)
_HAS_WORD_CHAR = re.compile(r"\w", re.UNICODE)

# CJK / Kana / Hangul / Thai / Lao / Myanmar / Khmer scripts without word spaces
_NON_WS_SCRIPT_RE = re.compile(
    r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uac00-\ud7af"
    r"\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff]"
)

# F3.9 — language-name → ISO 639-1 map (covers the UI's dropdown)
_LANG_NAME_TO_ISO: dict[str, str] = {
    "english": "en",
    "french": "fr",
    "german": "de",
    "spanish": "es",
    "portuguese": "pt",
    "italian": "it",
    "dutch": "nl",
    "russian": "ru",
    "chinese": "zh",
    "simplified chinese": "zh",
    "traditional chinese": "zh",
    "chinese (simplified)": "zh",
    "chinese (traditional)": "zh",
    "japanese": "ja",
    "korean": "ko",
    "arabic": "ar",
    "hindi": "hi",
    "bengali": "bn",
    "thai": "th",
    "vietnamese": "vi",
    "turkish": "tr",
    "polish": "pl",
    "czech": "cs",
    "ukrainian": "uk",
    "hebrew": "he",
    "indonesian": "id",
    "malay": "ms",
    "swedish": "sv",
    "norwegian": "no",
    "danish": "da",
    "finnish": "fi",
    "greek": "el",
    "romanian": "ro",
    "hungarian": "hu",
    "catalan": "ca",
    "slovak": "sk",
    "bulgarian": "bg",
    "croatian": "hr",
    "persian": "fa",
    "urdu": "ur",
    "tamil": "ta",
    "telugu": "te",
    "kannada": "kn",
    "malayalam": "ml",
    "marathi": "mr",
    "gujarati": "gu",
    "punjabi": "pa",
    "swahili": "sw",
    "afrikaans": "af",
    "latvian": "lv",
    "lithuanian": "lt",
    "estonian": "et",
    "slovenian": "sl",
    "serbian": "sr",
    "albanian": "sq",
    "macedonian": "mk",
    "welsh": "cy",
    "irish": "ga",
    "icelandic": "is",
    "maltese": "mt",
    "basque": "eu",
    "galician": "gl",
    "belarusian": "be",
    "azerbaijani": "az",
    "georgian": "ka",
    "armenian": "hy",
    "kazakh": "kk",
    "uzbek": "uz",
    "mongolian": "mn",
    "nepali": "ne",
    "sinhala": "si",
    "sinhalese": "si",
    "burmese": "my",
    "khmer": "km",
    "lao": "lo",
    "odia": "or",
    "oriya": "or",
}

# Canonical ISO 639-1 → English display name (first occurrence in _LANG_NAME_TO_ISO)
_ISO_TO_LANG_NAME: dict[str, str] = {}
for _lname, _lcode in _LANG_NAME_TO_ISO.items():
    if _lcode not in _ISO_TO_LANG_NAME:
        _ISO_TO_LANG_NAME[_lcode] = _lname.title()
_ISO_TO_LANG_NAME["nb"] = "Norwegian"


def _char_script_family(ch: str) -> str | None:
    """Classify an alphabetic Unicode character into a broad script family."""
    cp = ord(ch)
    if (
        (0x0041 <= cp <= 0x024F)
        or (0x1E00 <= cp <= 0x1EFF)
        or (0x2C60 <= cp <= 0x2C7F)
        or (0xA720 <= cp <= 0xA7FF)
    ):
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
    if 0x0D80 <= cp <= 0x0DFF:
        return "sinhala"
    if (
        (0x0600 <= cp <= 0x06FF)
        or (0x0750 <= cp <= 0x077F)
        or (0x08A0 <= cp <= 0x08FF)
        or (0xFB50 <= cp <= 0xFDFF)
        or (0xFE70 <= cp <= 0xFEFF)
    ):
        return "arabic"
    if (0x0400 <= cp <= 0x052F) or (0x2DE0 <= cp <= 0x2DFF) or (0xA640 <= cp <= 0xA69F):
        return "cyrillic"
    if (0x0370 <= cp <= 0x03FF) or (0x1F00 <= cp <= 0x1FFF):
        return "greek"
    if 0x0590 <= cp <= 0x05FF:
        return "hebrew"
    if 0x0530 <= cp <= 0x058F:
        return "armenian"
    if 0x0E00 <= cp <= 0x0E7F:
        return "thai"
    if 0x0E80 <= cp <= 0x0EFF:
        return "lao"
    if 0x1000 <= cp <= 0x109F:
        return "myanmar"
    if (0x10A0 <= cp <= 0x10FF) or (0x2D00 <= cp <= 0x2D2F):
        return "georgian"
    if 0x1780 <= cp <= 0x17FF:
        return "khmer"
    if (0xAC00 <= cp <= 0xD7AF) or (0x1100 <= cp <= 0x11FF) or (0x3130 <= cp <= 0x318F):
        return "hangul"
    if (
        (0x3040 <= cp <= 0x30FF)
        or (0x3400 <= cp <= 0x9FFF)
        or (0xF900 <= cp <= 0xFAFF)
        or (0x20000 <= cp <= 0x2FA1F)
    ):
        return "cjk"
    return None


def _dominant_script_family(text: str) -> str | None:
    """Return the dominant script family when >= 2 letters and >= 65% share."""
    counts: dict[str, int] = {}
    total = 0
    for ch in text:
        if not ch.isalpha():
            continue
        fam = _char_script_family(ch) or "other"
        counts[fam] = counts.get(fam, 0) + 1
        total += 1
    if total < 2:
        return None
    best_fam, best_cnt = max(counts.items(), key=lambda kv: kv[1])
    if best_fam == "other" or (best_cnt / total) < 0.65:
        return None
    return best_fam


_TARGET_ISO_SCRIPT_FAMILY: dict[str, str] = {
    "hi": "devanagari",
    "mr": "devanagari",
    "ne": "devanagari",
    "bn": "bengali",
    "pa": "gurmukhi",
    "gu": "gujarati",
    "or": "oriya",
    "ta": "tamil",
    "te": "telugu",
    "kn": "kannada",
    "ml": "malayalam",
    "si": "sinhala",
    "ar": "arabic",
    "fa": "arabic",
    "ur": "arabic",
    "ru": "cyrillic",
    "uk": "cyrillic",
    "bg": "cyrillic",
    "sr": "cyrillic",
    "be": "cyrillic",
    "mk": "cyrillic",
    "kk": "cyrillic",
    "mn": "cyrillic",
    "el": "greek",
    "he": "hebrew",
    "hy": "armenian",
    "ka": "georgian",
    "th": "thai",
    "lo": "lao",
    "my": "myanmar",
    "km": "khmer",
    "ko": "hangul",
    "zh": "zh",
    "ja": "cjk",
}


def _text_matches_target_script(text: str, target_iso: str) -> bool:
    """Return True only if *text* has letters and every letter belongs to *target_iso*'s script."""
    code = target_iso.strip().lower()[:2]
    if not code or "\ufffd" in text:
        return False
    expected = _TARGET_ISO_SCRIPT_FAMILY.get(code, "latin")
    alpha_count = 0
    for ch in text:
        cp = ord(ch)
        if expected == "latin" and 0x0370 <= cp <= 0x1DFF:
            # Reject non-Latin combining marks (e.g. stray Indic matras mixed with ASCII)
            return False
        if not ch.isalpha():
            continue
        alpha_count += 1
        if expected == "latin":
            if not ((cp <= 0x024F) or (0x1E00 <= cp <= 0x1EFF)):
                return False
        elif expected == "zh":
            if not (
                (0x3400 <= cp <= 0x9FFF)
                or (0xF900 <= cp <= 0xFAFF)
                or (0x20000 <= cp <= 0x2FA1F)
            ):
                return False
        else:
            if _char_script_family(ch) != expected:
                return False
    return alpha_count > 0


def _detect_langs_safe(sample: str) -> list[Any]:
    """Run deterministic langdetect, returning [] when unavailable or inconclusive."""
    try:
        from langdetect import DetectorFactory, detect_langs as _detect_langs  # type: ignore

        DetectorFactory.seed = 0
        return list(_detect_langs(sample))
    except Exception:
        return []


def _infer_source_lang(
    text: str,
    target_iso: str,
    source_hint: str | None = None,
) -> tuple[str, str] | None:
    """Infer ``(LanguageName, iso_code)`` for TranslateGemma single-turn prompts."""
    tgt = target_iso.strip().lower()[:2]
    hint = (source_hint or "").strip().lower()
    if hint in _LANG_NAME_TO_ISO:
        hint = _LANG_NAME_TO_ISO[hint]
    elif len(hint) >= 2:
        hint = hint[:2]
    if hint not in _ISO_TO_LANG_NAME or hint == "un":
        hint = ""

    # Count non-Latin script characters first (unambiguous even on 1-2 word headings)
    has_kana = False
    has_han = False
    fam_counts: dict[str, int] = {}
    for ch in text:
        if not ch.isalpha():
            continue
        cp = ord(ch)
        if 0x3040 <= cp <= 0x30FF:
            has_kana = True
        elif (
            (0x3400 <= cp <= 0x9FFF)
            or (0xF900 <= cp <= 0xFAFF)
            or (0x20000 <= cp <= 0x2FA1F)
        ):
            has_han = True
        fam = _char_script_family(ch)
        if fam and fam != "latin":
            fam_counts[fam] = fam_counts.get(fam, 0) + 1

    if has_kana:
        return ("Japanese", "ja")
    if fam_counts.get("hangul", 0) > 0:
        return ("Korean", "ko")
    if has_han:
        if hint == "ja":
            return ("Japanese", "ja")
        return ("Chinese", "zh")

    if fam_counts:
        top_fam = max(fam_counts.items(), key=lambda kv: kv[1])[0]
        _FIXED_SCRIPT_LANG: dict[str, tuple[str, str]] = {
            "bengali": ("Bengali", "bn"),
            "tamil": ("Tamil", "ta"),
            "telugu": ("Telugu", "te"),
            "malayalam": ("Malayalam", "ml"),
            "kannada": ("Kannada", "kn"),
            "gujarati": ("Gujarati", "gu"),
            "gurmukhi": ("Punjabi", "pa"),
            "oriya": ("Odia", "or"),
            "sinhala": ("Sinhala", "si"),
            "thai": ("Thai", "th"),
            "lao": ("Lao", "lo"),
            "myanmar": ("Burmese", "my"),
            "khmer": ("Khmer", "km"),
            "hebrew": ("Hebrew", "he"),
            "greek": ("Greek", "el"),
            "georgian": ("Georgian", "ka"),
            "armenian": ("Armenian", "hy"),
        }
        if top_fam in _FIXED_SCRIPT_LANG:
            return _FIXED_SCRIPT_LANG[top_fam]
        if top_fam == "devanagari":
            dev_codes = ("hi", "mr", "ne")
            if hint in dev_codes:
                return (_ISO_TO_LANG_NAME[hint], hint)
            if len(text.strip()) >= 35 and len(text.split()) >= 5:
                langs = _detect_langs_safe(text)
                if langs and langs[0].lang[:2] in dev_codes:
                    c = langs[0].lang[:2]
                    return (_ISO_TO_LANG_NAME[c], c)
            return ("Hindi", "hi")
        if top_fam == "arabic":
            ar_codes = ("ar", "fa", "ur")
            if hint in ar_codes:
                return (_ISO_TO_LANG_NAME[hint], hint)
            if len(text.strip()) >= 30 and len(text.split()) >= 4:
                langs = _detect_langs_safe(text)
                if langs and langs[0].lang[:2] in ar_codes:
                    c = langs[0].lang[:2]
                    return (_ISO_TO_LANG_NAME[c], c)
            return ("Arabic", "ar")
        if top_fam == "cyrillic":
            cyr_codes = ("ru", "uk", "bg", "sr", "be", "mk", "kk", "mn")
            if hint in cyr_codes:
                return (_ISO_TO_LANG_NAME[hint], hint)
            if len(text.strip()) >= 30 and len(text.split()) >= 4:
                langs = _detect_langs_safe(text)
                if langs and langs[0].lang[:2] in cyr_codes:
                    c = langs[0].lang[:2]
                    return (_ISO_TO_LANG_NAME[c], c)
            return ("Russian", "ru")

    # Latin script fallback
    if len(text.strip()) >= 12:
        langs = _detect_langs_safe(text)
        if langs:
            det = langs[0].lang[:2]
            if det != tgt and det in _ISO_TO_LANG_NAME and langs[0].prob > 0.75:
                return (_ISO_TO_LANG_NAME[det], det)
    if hint and hint != tgt and hint in _ISO_TO_LANG_NAME:
        return (_ISO_TO_LANG_NAME[hint], hint)
    if tgt != "en":
        return ("English", "en")
    return None


def _get_ollama() -> Any:
    try:
        import ollama  # type: ignore
    except ImportError as exc:
        raise DependencyError(
            "Missing optional dependency 'ollama'. Install with: pip install loctran"
        ) from exc
    return ollama


_TRANSLATE_CLIENTS: dict[tuple[int, str, int], Any] = {}
_TRANSLATE_CLIENT_REFS: dict[int, weakref.ReferenceType[Any]] = {}
_CLIENT_LOCK = threading.Lock()


def _get_translate_client() -> Any:
    """Return a cached ollama.Client with a configured timeout (F3.1)."""
    ollama = _get_ollama()
    host = os.getenv("OLLAMA_HOST", "").strip()
    mod_id = id(ollama)
    key = (mod_id, host, _TRANSLATE_TIMEOUT)
    with _CLIENT_LOCK:
        ref = _TRANSLATE_CLIENT_REFS.get(mod_id)
        if key in _TRANSLATE_CLIENTS and ref is not None and ref() is ollama:
            return _TRANSLATE_CLIENTS[key]
        client = ollama.Client(timeout=_TRANSLATE_TIMEOUT)
        _TRANSLATE_CLIENTS[key] = client
        try:
            _TRANSLATE_CLIENT_REFS[mod_id] = weakref.ref(ollama)
        except TypeError:
            _TRANSLATE_CLIENT_REFS.pop(mod_id, None)
        return client


def _norm_model_tag(name: str) -> str:
    """Normalise an Ollama model name to always include a tag."""
    return name if ":" in name else name + ":latest"


def _lang_name_to_iso(name: str) -> str:
    """Convert a display language name (or 2-letter ISO code) to a 2-letter ISO code (F3.9)."""
    cleaned = name.lower().strip()
    if cleaned in _LANG_NAME_TO_ISO:
        return _LANG_NAME_TO_ISO[cleaned]
    if cleaned in _ISO_TO_LANG_NAME:
        return cleaned
    return ""


def check_ollama_connection(model_name: str) -> bool:
    """Check that Ollama is reachable and *model_name* is available (F3.2).

    Returns:
        True only if Ollama is reachable AND the model is present.
    """
    try:
        ollama = _get_ollama()
        models_resp = ollama.list()
        models_list = (
            models_resp.get("models", [])
            if isinstance(models_resp, dict)
            else getattr(models_resp, "models", [])
        )
        available = {
            _norm_model_tag(m["model"] if isinstance(m, dict) else m.model)
            for m in models_list
        }
        target = _norm_model_tag(model_name)
        if target not in available:
            logger.warning(
                "Model '%s' not found in Ollama. Run: ollama pull %s",
                model_name,
                model_name,
            )
            return False
        return True
    except Exception as exc:
        logger.error("Ollama connection check failed: %s", exc)
        return False


def list_models() -> list[str]:
    """Return a list of available Ollama model names."""
    try:
        resp = _get_ollama().list()
        models_list = (
            resp.get("models", [])
            if isinstance(resp, dict)
            else getattr(resp, "models", [])
        )
        return [m["model"] if isinstance(m, dict) else m.model for m in models_list]
    except Exception:
        return [DEFAULT_MODEL]


# ---------------------------------------------------------------------------
# JSON extraction
# ---------------------------------------------------------------------------


def _find_balanced_array(content: str) -> str | None:
    """Return the first balanced [...] block in *content* (F3.6).

    Properly tracks nested brackets and ignores brackets inside strings,
    so surrounding chatter or ']' inside a translated string doesn't
    cause a greedy mismatch.
    """
    start = content.find("[")
    if start == -1:
        return None
    depth = 0
    in_str = False
    escape_next = False
    for i, ch in enumerate(content[start:], start):
        if escape_next:
            escape_next = False
            continue
        if ch == "\\" and in_str:
            escape_next = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return content[start : i + 1]
    return None


def _extract_json_array(content: str) -> list[dict[str, Any]]:
    """Try multiple strategies to extract a JSON array from an LLM response.

    Raises:
        TranslationError: If all strategies fail.
    """
    # Strategy 1: ```json ... ``` fence
    m = re.search(r"```json\s*([\s\S]*?)\s*```", content)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    # Strategy 2: generic ``` ... ``` fence
    m = re.search(r"```\s*([\s\S]*?)\s*```", content)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    # Strategy 3: balanced-bracket scan (F3.6 — replaces greedy regex)
    balanced = _find_balanced_array(content)
    if balanced:
        try:
            return json.loads(balanced)
        except json.JSONDecodeError:
            pass
        try:
            result = ast.literal_eval(balanced)
            if isinstance(result, list):
                return result
        except (ValueError, SyntaxError):
            pass
    # Strategy 4: raw JSON parse
    try:
        return json.loads(content.strip())
    except json.JSONDecodeError:
        pass
    # Strategy 5: Python literal eval on full content
    try:
        result = ast.literal_eval(content.strip())
        if isinstance(result, list):
            return result
    except (ValueError, SyntaxError):
        pass
    raise TranslationError(
        f"Could not parse LLM response as JSON array: {content[:200]!r}"
    )


def _get_translation_value(item: dict) -> str | None:
    """Extract a translation string from an LLM response item (F3.5).

    Tries common key names and coerces to str.
    """
    for key in ("translation", "text", "translated", "output"):
        val = item.get(key)
        if val is not None:
            return str(val)
    return None


def _has_alphanumeric(text: str) -> bool:
    """Return True if text contains at least one alphanumeric character."""
    return any(c.isalnum() for c in text)


def _is_valid_translation(value: str, original: str) -> bool:
    """Validate LLM translation output (Phase 1)."""
    val = value.strip()
    if not val:
        return False
    if not _has_alphanumeric(val):
        return False
    if len(val) > max(80, 8 * len(original)):
        return False
    if (
        '"translation":' in val
        or '"original":' in val
        or "[{" in val
        or val.startswith("```")
    ):
        return False
    return True


# ---------------------------------------------------------------------------
# Retry helper (F3.11 — replaces triplicated inline loops)
# ---------------------------------------------------------------------------


def _translate_single_with_retry(
    text: str,
    target_lang: str,
    model: str,
    max_attempts: int = 3,
    source_lang_hint: str | None = None,
) -> str | None:
    """Translate *text* with exponential backoff (F3.11).

    Uses Ollama's official single-turn TranslateGemma prompt template when
    *model* is a TranslateGemma variant and source/target ISO codes resolve.
    Returns the translated string, or None if all attempts fail.
    """
    client = _get_translate_client()
    tgt_code = _lang_name_to_iso(target_lang)
    src_pair = (
        _infer_source_lang(text, tgt_code, source_lang_hint)
        if ("translategemma" in model.lower() and tgt_code)
        else None
    )
    if src_pair is not None and src_pair[1] != tgt_code:
        tgt_name = _ISO_TO_LANG_NAME.get(tgt_code, target_lang.strip())
        src_name, src_code = src_pair
        prompt = (
            f"You are a professional {src_name} ({src_code}) to {tgt_name} ({tgt_code}) translator. "
            f"Your goal is to accurately convey the meaning and nuances of the original {src_name} text "
            f"while adhering to {tgt_name} grammar, vocabulary, and cultural sensitivities. "
            f"Produce only the {tgt_name} translation, without any additional explanations or commentary. "
            f"Please translate the following {src_name} text into {tgt_name}:\n\n\n{text}"
        )
    else:
        prompt = (
            f"Translate the following text to {target_lang}. "
            f"Reply with ONLY the translation, no explanation:\n\n{text}"
        )

    orig_stripped = text.strip()
    quote_pairs = {('"', '"'), ("'", "'"), ("\u201c", "\u201d"), ("\u00ab", "\u00bb")}

    for attempt in range(max_attempts):
        try:
            res = client.chat(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                options=_TRANSLATE_OPTIONS,
            )
            val = res["message"]["content"].strip()
            if (
                len(val) >= 2
                and (val[0], val[-1]) in quote_pairs
                and (
                    not orig_stripped
                    or (orig_stripped[0], orig_stripped[-1]) not in quote_pairs
                )
            ):
                unquoted = val[1:-1].strip()
                if unquoted:
                    val = unquoted
            if not _is_valid_translation(val, text):
                raise TranslationError(f"Invalid translation returned: {val[:20]!r}")
            return val
        except Exception as exc:
            wait = 0.25 * (attempt + 1)
            logger.warning(
                "Single translate attempt %d/%d failed (text=%r): %r — retrying in %.2fs",
                attempt + 1,
                max_attempts,
                text[:50],
                exc,
                wait,
            )
            time.sleep(wait)
    return None


def _repair_missing(
    missing: list[dict[str, Any]],
    target_lang: str,
    model: str,
    source_lang_hint: str | None = None,
) -> dict[int, str]:
    """Fallback to single-item retry for missing items (Phase 2)."""
    results = {}
    for item in missing:
        if source_lang_hint is not None:
            translated = _translate_single_with_retry(
                item["text"], target_lang, model, source_lang_hint=source_lang_hint
            )
        else:
            translated = _translate_single_with_retry(item["text"], target_lang, model)
        if translated is not None:
            results[item["id"]] = translated
        else:
            logger.warning(
                "Sequential failed all retries for seg %d (text=%r)",
                item["id"],
                item["text"][:50],
            )
    return results


# ---------------------------------------------------------------------------
# Chunk translation
# ---------------------------------------------------------------------------


def _translate_chunk(
    chunk: list[dict[str, Any]],
    model: str,
    target_lang: str,
    source_lang_hint: str | None = None,
) -> dict[int, str]:
    """Translate a small list of segments.

    Uses direct single-passage prompts for TranslateGemma models (fine-tuned
    for single-turn translation rather than multi-object JSON arrays).  For
    other models, tries batch JSON first, then per-item sequential fallback via
    :func:`_translate_single_with_retry`.
    """
    if not chunk:
        return {}

    def _call_single(txt: str) -> str | None:
        if source_lang_hint is not None:
            return _translate_single_with_retry(
                txt, target_lang, model, source_lang_hint=source_lang_hint
            )
        return _translate_single_with_retry(txt, target_lang, model)

    if "translategemma" in model.lower():
        direct_results: dict[int, str] = {}
        workers = LOCTRAN_TRANSLATE_WORKERS
        if len(chunk) > 1 and workers > 1:
            max_w = min(workers, len(chunk))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_w) as pool:
                futures = [
                    (item, pool.submit(_call_single, item["text"])) for item in chunk
                ]
                for item, fut in futures:
                    translated = fut.result()
                    if translated is not None:
                        direct_results[item["id"]] = translated
                    else:
                        logger.warning(
                            "TranslateGemma failed all retries for seg %d (text=%r)",
                            item["id"],
                            item["text"][:50],
                        )
        else:
            for item in chunk:
                translated = _call_single(item["text"])
                if translated is not None:
                    direct_results[item["id"]] = translated
                else:
                    logger.warning(
                        "TranslateGemma failed all retries for seg %d (text=%r)",
                        item["id"],
                        item["text"][:50],
                    )
        return direct_results

    # Strip noise from input to prevent LLM confusion
    clean_chunk = [{"id": c["id"], "original": c["text"]} for c in chunk]
    prompt = (
        f"Translate the following text segments to {target_lang}.\n"
        "Maintain tone and meaning.\n"
        "Output ONLY a valid JSON array in the form: "
        '[{"id": 0, "original": "...", "translation": "..."}]\n\n'
        f"Input:\n{json.dumps(clean_chunk, ensure_ascii=False)}"
    )

    # Attempt 1: batch JSON via client with timeout + options (F3.1, F3.3)
    try:
        logger.debug(
            "Chunk batch: %d segs → model='%s', lang='%s'",
            len(chunk),
            model,
            target_lang,
        )
        client = _get_translate_client()
        res = client.chat(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            options=_TRANSLATE_OPTIONS,
        )
        content = res["message"]["content"]
        logger.debug("Chunk raw response (first 300 chars): %s", content[:300])
        data = _extract_json_array(content)

        # F3.5: ID-first mapping, original text fallback, position fallback
        id_map: dict[Any, str] = {}
        orig_map: dict[str, str] = {}
        for item in data:
            val = _get_translation_value(item)
            if val is not None:
                if item.get("id") is not None:
                    # coerce LLM ID to int just in case it returned a string
                    try:
                        item_id = int(item["id"])
                        if item_id in id_map:
                            logger.debug(
                                "Duplicate ID %d in LLM output, keeping first valid occurrence",
                                item_id,
                            )
                        else:
                            id_map[item_id] = val
                    except (ValueError, TypeError):
                        pass
                if isinstance(item.get("original"), str):
                    orig_key = item["original"].strip()
                    if orig_key not in orig_map:
                        orig_map[orig_key] = val

        results: dict[int, str] = {}
        for pos, c in enumerate(chunk):
            c_id = c["id"]
            c_text = c["text"].strip()
            val = id_map.get(c_id)
            if val is not None and _is_valid_translation(val, c_text):
                results[c_id] = val
            elif orig_map.get(c_text) is not None and _is_valid_translation(
                orig_map[c_text], c_text
            ):
                results[c_id] = orig_map[c_text]
            elif pos < len(data) and len(data) == len(chunk):
                # positional fallback ONLY when lengths match exactly
                fallback = _get_translation_value(data[pos])
                if fallback is not None and _is_valid_translation(fallback, c_text):
                    results[c_id] = fallback

        # Repair partial batches (Phase 2)
        missing = [c for c in chunk if c["id"] not in results]
        if missing:
            logger.debug(
                "Batch mapped %d/%d; repairing %d missing items",
                len(results),
                len(chunk),
                len(missing),
            )
            repaired = _repair_missing(
                missing, target_lang, model, source_lang_hint=source_lang_hint
            )
            results.update(repaired)

        logger.debug("Chunk batch mapped %d/%d", len(results), len(chunk))
        return results

    except Exception as exc:
        logger.warning(
            "Chunk batch failed (model='%s', lang='%s'): %r — falling back to per-segment.",
            model,
            target_lang,
            exc,
        )

    # Attempt 2: sequential per-item via shared retry helper (F3.11)
    return _repair_missing(chunk, target_lang, model, source_lang_hint=source_lang_hint)


# ---------------------------------------------------------------------------
# Paragraph grouping + redistribution (F3.8)
# ---------------------------------------------------------------------------


_PARA_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*•▪◦‣–—]|\(?\d{1,3}[.)]|[A-Za-z][.)])\s+")


def _group_segments_into_paragraphs(
    segments: list[dict[str, Any]],
    gap_factor: float = 0.6,
) -> list[list[dict[str, Any]]]:
    """Group unmerged single-line segments into paragraph blocks by proximity (F3.8).

    Already-merged multi-line paragraph segments from extraction stay in their
    own standalone group so distinct headings and paragraphs are never fused and
    re-sliced across incompatible bounding boxes.
    """
    if not segments:
        return []

    has_bbox = [s for s in segments if s.get("bbox")]
    no_bbox = [s for s in segments if not s.get("bbox")]
    if not has_bbox:
        return [[s] for s in segments]

    sorted_segs = sorted(has_bbox, key=lambda s: (s["bbox"][1], s["bbox"][0]))
    raw_heights = [
        h
        for h in ((s.get("min_word_height") or s["bbox"][3]) for s in sorted_segs)
        if h > 0
    ]
    if raw_heights:
        raw_heights.sort()
        median_h = raw_heights[len(raw_heights) // 2]
    else:
        median_h = 20
    max_gap = gap_factor * median_h

    def _can_join(prev: dict[str, Any], cur: dict[str, Any]) -> bool:
        if int(prev.get("line_count") or 1) > 1 or int(cur.get("line_count") or 1) > 1:
            return False
        fam_prev = _dominant_script_family(prev.get("text") or "")
        fam_cur = _dominant_script_family(cur.get("text") or "")
        if fam_prev is not None and fam_cur is not None and fam_prev != fam_cur:
            return False
        h_prev = prev.get("min_word_height") or prev["bbox"][3]
        h_cur = cur.get("min_word_height") or cur["bbox"][3]
        if h_prev > 0 and h_cur > 0 and min(h_prev, h_cur) / max(h_prev, h_cur) < 0.7:
            return False
        fp_prev, fp_cur = prev.get("font_px"), cur.get("font_px")
        if fp_prev and fp_cur and fp_prev > 0 and fp_cur > 0:
            if min(fp_prev, fp_cur) / max(fp_prev, fp_cur) < 0.72:
                return False
        avg_h = ((h_prev + h_cur) / 2.0) if (h_prev > 0 and h_cur > 0) else median_h
        prev_bottom = prev["bbox"][1] + prev["bbox"][3]
        gap = cur["bbox"][1] - prev_bottom
        if gap > max_gap or gap < -0.25 * avg_h:
            return False
        p_left, p_w = prev["bbox"][0], prev["bbox"][2]
        c_left, c_w = cur["bbox"][0], cur["bbox"][2]
        p_right = p_left + p_w
        c_right = c_left + c_w
        overlap = min(p_right, c_right) - max(p_left, c_left)
        min_w = min(p_w, c_w)
        if min_w <= 0:
            return overlap > 0
        if overlap / min_w < 0.4:
            return False
        if (prev.get("text") or "").rstrip().endswith(":"):
            return False
        if _PARA_LIST_ITEM_RE.match(cur.get("text") or ""):
            return False
        p_cx = p_left + p_w / 2.0
        c_cx = c_left + c_w / 2.0
        max_w = max(p_w, c_w)
        is_centered = abs(p_cx - c_cx) <= avg_h * 1.5 and (min_w / max_w) >= 0.5
        is_left_aligned = abs(c_left - p_left) <= avg_h * 2.5
        if not (is_left_aligned or is_centered):
            return False
        if not is_centered and (c_right - p_right) > max(avg_h * 3.0, c_w * 0.18):
            return False
        return True

    groups: list[list[dict[str, Any]]] = [[sorted_segs[0]]]
    for s in sorted_segs[1:]:
        joined = False
        for idx in range(len(groups) - 1, -1, -1):
            prev = groups[idx][-1]
            if _can_join(prev, s):
                # Ensure no intervening group blocks the column vertically
                c_left = min(prev["bbox"][0], s["bbox"][0])
                c_right = max(
                    prev["bbox"][0] + prev["bbox"][2], s["bbox"][0] + s["bbox"][2]
                )
                p_bottom = prev["bbox"][1] + prev["bbox"][3]
                s_top = s["bbox"][1]
                blocked = False
                for other_grp in groups[idx + 1 :]:
                    ob = other_grp[-1]["bbox"]
                    if min(c_right, ob[0] + ob[2]) <= max(c_left, ob[0]):
                        continue
                    o_cy = ob[1] + ob[3] / 2.0
                    if p_bottom - 2.0 <= o_cy <= s_top + 2.0:
                        blocked = True
                        break
                if not blocked:
                    groups[idx].append(s)
                    joined = True
                    break
        if not joined:
            groups.append([s])
    for s in no_bbox:
        groups.append([s])
    return groups


def _redistribute_translation(group: list[dict[str, Any]], translation: str) -> None:
    """Distribute *translation* proportionally across *group* segments (F3.8).

    Uses character-level proportional slicing for CJK / non-whitespace scripts
    and word-level distribution for whitespace-delimited scripts.  Trailing
    segments that receive ``""`` solely because all translated tokens were
    already placed in earlier segments are marked with
    ``redistributed_empty = True``.
    """
    if not group:
        return

    if len(group) == 1:
        group[0]["translation"] = translation
        group[0].pop("redistributed_empty", None)
        return

    stripped = translation.strip()
    words = stripped.split()
    total_chars = sum(len(s.get("text", "")) for s in group)
    if not words or total_chars == 0:
        for s in group:
            s["translation"] = translation
            s.pop("redistributed_empty", None)
        return

    use_char_slice = (
        len(words) < len(group) and bool(_NON_WS_SCRIPT_RE.search(stripped))
    ) or (len(words) == 1 and len(stripped) >= len(group) * 4)

    if use_char_slice:
        chars = stripped
        char_pos = 0
        for idx, s in enumerate(group):
            while char_pos < len(chars) and chars[char_pos].isspace():
                char_pos += 1
            n = len(s.get("text", ""))
            if idx == len(group) - 1 or char_pos >= len(chars):
                piece = chars[char_pos:].strip()
                char_pos = len(chars)
            else:
                share = max(1, round(len(chars) * n / total_chars))
                end = min(char_pos + share, len(chars))
                piece = chars[char_pos:end].strip()
                char_pos = end
            if piece:
                s["translation"] = piece
                s.pop("redistributed_empty", None)
            else:
                s["translation"] = ""
                s["redistributed_empty"] = True
        return

    word_pos = 0
    for idx, s in enumerate(group):
        n = len(s.get("text", ""))
        if idx == len(group) - 1 or word_pos >= len(words):
            piece = " ".join(words[word_pos:]).strip()
            word_pos = len(words)
        else:
            share = max(1, round(len(words) * n / total_chars))
            end = min(word_pos + share, len(words))
            piece = " ".join(words[word_pos:end]).strip()
            word_pos = end
        if piece:
            s["translation"] = piece
            s.pop("redistributed_empty", None)
        else:
            s["translation"] = ""
            s["redistributed_empty"] = True


# ---------------------------------------------------------------------------
# Main translation entry point
# ---------------------------------------------------------------------------


def translate_segments(
    segments: list[dict[str, Any]],
    model: str,
    target_lang: str,
    batch_size: int = BATCH_SIZE,
    _memo: dict[tuple, str] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    source_lang_hint: str | None = None,
) -> dict[int, str]:
    """Translate *segments*, chunked to avoid context overflow.

    Args:
        segments: Segment dicts that must contain a ``"text"`` key.
        model: Ollama model name.
        target_lang: Target language display name.
        batch_size: Max segments per LLM call.
        _memo: Optional cross-page memoisation cache shared by the caller (F3.4).
        cancel_check: Optional zero-arg predicate returning True when cancelled.
        source_lang_hint: Optional detected source language ISO code hint.

    Returns:
        Mapping of original list index → translated text.
    """
    if not segments:
        if cancel_check and cancel_check():
            raise TranslationError("Translation cancelled")
        return {}
    if _memo is None:
        _memo = {}

    results: dict[int, str] = {}
    to_translate: list[dict[str, Any]] = []

    for i, s in enumerate(segments):
        text = s.get("text", "").strip()
        if not text:
            continue
        if not _has_alphanumeric(text):
            results[i] = text
            continue
        key: tuple = (text, target_lang, model)
        if key in _memo:
            results[i] = _memo[key]  # F3.4: memo hit
        else:
            to_translate.append({"id": i, "text": text})

    if not to_translate:
        if cancel_check and cancel_check():
            raise TranslationError("Translation cancelled")
        return results

    total = len(to_translate)
    logger.debug(
        "translate_segments: %d segs (+ %d from memo), chunk=%d, model='%s', lang='%s'",
        total,
        len(results),
        batch_size,
        model,
        target_lang,
    )

    for chunk_start in range(0, total, batch_size):
        if cancel_check and cancel_check():
            raise TranslationError("Translation cancelled")
        chunk = to_translate[chunk_start : chunk_start + batch_size]
        if source_lang_hint is not None:
            chunk_results = _translate_chunk(
                chunk, model, target_lang, source_lang_hint=source_lang_hint
            )
        else:
            chunk_results = _translate_chunk(chunk, model, target_lang)
        results.update(chunk_results)
        # Update memo
        for item in chunk:
            if item["id"] in chunk_results:
                _memo[(item["text"], target_lang, model)] = chunk_results[item["id"]]

    # Gap-fill via shared retry helper (F3.11)
    missing = [s for s in to_translate if s["id"] not in results]
    if missing:
        if cancel_check and cancel_check():
            raise TranslationError("Translation cancelled")
        logger.debug("Gap-fill: retrying %d missing segments", len(missing))
        for idx_m, item in enumerate(missing):
            if idx_m > 0 and cancel_check and cancel_check():
                raise TranslationError("Translation cancelled")
            if source_lang_hint is not None:
                translated = _translate_single_with_retry(
                    item["text"],
                    target_lang,
                    model,
                    source_lang_hint=source_lang_hint,
                )
            else:
                translated = _translate_single_with_retry(
                    item["text"], target_lang, model
                )
            if translated is not None:
                results[item["id"]] = translated
                _memo[(item["text"], target_lang, model)] = translated

    got = len(results) - (len(segments) - total)  # exclude memo hits from count
    if got == 0 and total > 0:
        logger.error(
            "ALL translation attempts failed for %d segments. "
            "model='%s', lang='%s'. Check that Ollama is running.",
            total,
            model,
            target_lang,
        )
    elif got < total:
        logger.warning(
            "Partial translation: %d of %d segments could not be translated.",
            total - got,
            total,
        )
    else:
        logger.debug("translate_segments complete: %d/%d translated.", got, total)

    return results


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------


def process_folder(
    folder_path: str | Path,
    lang: str,
    model: str,
    progress_callback: Callable[[str, int], None] | None = None,
    batch_size: int = BATCH_SIZE,
    cancel_check: Callable[[], bool] | None = None,
) -> None:
    """Process a folder, translate segments, and build an HTML report.

    Args:
        folder_path: Directory containing ``input_data.json`` and images.
        lang: Target language (display name, e.g. ``"French"``).
        model: Ollama translation model name.
        progress_callback: Optional ``(message, pct)`` status callback.
        batch_size: Maximum segments per LLM batch call.
        cancel_check: Optional zero-arg predicate returning True when cancelled.

    Raises:
        TranslationError: If Ollama is unreachable, the model is missing, or
            cancellation is requested via *cancel_check*.
    """
    folder_path = Path(folder_path)
    json_path = folder_path / "input_data.json"
    html_path = folder_path / f"{folder_path.name}.html"

    if not json_path.exists():
        logger.error("input_data.json not found in %s", folder_path)
        return

    if not check_ollama_connection(model):
        msg = (
            f"Cannot reach Ollama or model '{model}' is not available. "
            f"Run: ollama pull {model}"
        )
        logger.error(msg)
        if progress_callback:
            progress_callback(f"Error: {msg}", 0)
        raise TranslationError(msg)

    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)

    logger.info(
        "Starting translation of %d slides → lang='%s', model='%s'",
        len(data),
        lang,
        model,
    )

    # F2.9/F2.10/F2.11: utf-8, lang attr, viewport, print CSS, resize JS
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(
            "<!DOCTYPE html>\n"
            '<html lang="en">\n'
            "<head>\n"
            '  <meta charset="utf-8">\n'
            '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
            "  <title>Translation Report</title>\n"
            "  <style>\n"
            "    * { box-sizing: border-box; }\n"
            "    body {\n"
            "      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto,\n"
            "        'Noto Sans', 'Hiragino Sans', 'Yu Gothic', 'Nirmala UI',\n"
            "        'Geeza Pro', 'Helvetica Neue', sans-serif;\n"
            "      padding: 24px; background: #f5f7fa;\n"
            "      color: #1a1a2e; line-height: 1.5;\n"
            "    }\n"
            "    h1 { font-size:1.5rem; font-weight:600; color:#2d3748;"
            " margin-bottom:24px; }\n"
            "    .row {\n"
            "      display:flex; gap:24px; margin-bottom:32px; background:white;\n"
            "      padding:20px; border-radius:10px;\n"
            "      box-shadow:0 1px 3px rgba(0,0,0,0.08),"
            " 0 1px 2px rgba(0,0,0,0.04);\n"
            "    }\n"
            "    .col { flex:1; min-width:0; }\n"
            "    .col h3 {\n"
            "      font-size:0.85rem; font-weight:600; color:#718096;\n"
            "      text-transform:uppercase; letter-spacing:0.03em;"
            " margin:0 0 12px 0;\n"
            "    }\n"
            "    .col-left { border-right:1px solid #e2e8f0; padding-right:20px; }\n"
            "    .col:last-child { padding-left:4px; }\n"
            "    img { max-width:100%; border-radius:4px; }\n"
            "    .col-left img { display:block; width:100%; height:auto; }\n"
            "    .translated-box:hover {\n"
            "      z-index:100 !important; overflow:visible !important;\n"
            "      height:auto !important;\n"
            "      outline:2px solid #6B5A8E !important;\n"
            "      border-radius:2px;\n"
            "    }\n"
            "    .text-original {\n"
            "      color:#2d3748; font-size:0.95rem; line-height:1.75;"
            " white-space:pre-wrap;\n"
            "    }\n"
            "    .text-translated {\n"
            "      color:#1a365d; font-size:0.95rem; line-height:1.75;"
            " white-space:pre-wrap;\n"
            "      background:#ebf8ff; padding:12px; border-radius:6px;\n"
            "      border-left:3px solid #4299e1;\n"
            "    }\n"
            "    .text-missing { color:#a0aec0; font-style:italic; }\n"
            "    .untranslated-note"
            " { font-size:0.8rem; color:#c05621; margin-top:4px; }\n"
            "    @media (max-width: 900px) {\n"
            "      .row { flex-direction:column; }\n"
            "      .col-left {\n"
            "        border-right:none; border-bottom:1px solid #e2e8f0;\n"
            "        padding-right:0; padding-bottom:16px;\n"
            "      }\n"
            "    }\n"
            "    @media print {\n"
            "      .translated-box {\n"
            "        white-space:normal !important; overflow:visible !important;\n"
            "        height:auto !important;\n"
            "      }\n"
            "      .overlay-container { break-inside:avoid; }\n"
            "    }\n"
            "  </style>\n"
            "  <script>\n"
            "    function fitBox(box) {\n"
            "      // Remember the source-derived responsive size (cqw) and white-space\n"
            "      // so we can restore them cleanly across resize and image-load passes.\n"
            "      if (box.dataset.origFs === undefined) {\n"
            "        box.dataset.origFs = box.style.fontSize;\n"
            "      }\n"
            "      if (box.dataset.origWs === undefined) {\n"
            "        box.dataset.origWs = box.style.whiteSpace || 'normal';\n"
            "      }\n"
            "      box.style.fontSize = box.dataset.origFs;\n"
            "      box.style.whiteSpace = box.dataset.origWs;\n"
            "      var maxW = box.clientWidth;\n"
            "      var maxH = box.clientHeight;\n"
            "      if (maxW < 2 || maxH < 2) return;\n"
            "      var span = box.querySelector('.translated-span') || box;\n"
            "      function fits(size) {\n"
            "        box.style.fontSize = size + 'px';\n"
            "        return span.scrollWidth <= maxW + 0.5 &&\n"
            "               span.offsetHeight <= maxH + 0.5 &&\n"
            "               box.scrollWidth <= maxW + 0.5 &&\n"
            "               box.scrollHeight <= maxH + 0.5;\n"
            "      }\n"
            "      function applySize(px) {\n"
            "        var cw = box.parentElement ? box.parentElement.clientWidth : 0;\n"
            "        box.style.fontSize = cw > 0 ? ((px / cw) * 100).toFixed(4) + 'cqw' : (px + 'px');\n"
            "      }\n"
            "      var high = parseFloat(getComputedStyle(box).fontSize);\n"
            "      var low = 4.0;\n"
            "      if (!high || high <= low) {\n"
            "        box.style.fontSize = box.dataset.origFs;\n"
            "        return;\n"
            "      }\n"
            "      if (box.dataset.singleLine === '1') {\n"
            "        box.style.whiteSpace = 'nowrap';\n"
            "        if (fits(high)) {\n"
            "          box.style.fontSize = box.dataset.origFs;\n"
            "          return;\n"
            "        }\n"
            "        var nowrapFloor = Math.max(7.0, high * 0.62);\n"
            "        if (high > nowrapFloor && fits(nowrapFloor)) {\n"
            "          var nLow = nowrapFloor, nHigh = high, nBest = nowrapFloor;\n"
            "          while (nHigh - nLow > 0.35) {\n"
            "            var nMid = (nLow + nHigh) / 2;\n"
            "            if (fits(nMid)) { nBest = nMid; nLow = nMid; }\n"
            "            else { nHigh = nMid; }\n"
            "          }\n"
            "          applySize(nBest);\n"
            "          return;\n"
            "        }\n"
            "        box.style.whiteSpace = 'normal';\n"
            "      }\n"
            "      if (fits(high)) {\n"
            "        box.style.fontSize = box.dataset.origFs;\n"
            "        return;\n"
            "      }\n"
            "      var best = low;\n"
            "      var bLow = low, bHigh = high;\n"
            "      while (bHigh - bLow > 0.35) {\n"
            "        var mid = (bLow + bHigh) / 2;\n"
            "        if (fits(mid)) { best = mid; bLow = mid; }\n"
            "        else { bHigh = mid; }\n"
            "      }\n"
            "      applySize(best);\n"
            "    }\n"
            "    function fitOne(box) {\n"
            "      box.style.visibility = 'hidden';\n"
            "      try { fitBox(box); }\n"
            "      finally { box.style.visibility = ''; }\n"
            "    }\n"
            "    function fitContainer(container) {\n"
            "      container.querySelectorAll('.translated-box').forEach(fitOne);\n"
            "    }\n"
            "    function runFit() {\n"
            "      document.querySelectorAll('.translated-box').forEach(fitOne);\n"
            "    }\n"
            "    function initFitObservers() {\n"
            "      runFit();\n"
            "      if (typeof ResizeObserver !== 'undefined') {\n"
            "        var ro = new ResizeObserver(function (entries) {\n"
            "          entries.forEach(function (e) { fitContainer(e.target); });\n"
            "        });\n"
            "        document.querySelectorAll('.overlay-container').forEach(function (c) {\n"
            "          ro.observe(c);\n"
            "        });\n"
            "      }\n"
            "      document.querySelectorAll('.overlay-container img').forEach(function (img) {\n"
            "        if (!img.complete) {\n"
            "          img.addEventListener('load', function () {\n"
            "            if (img.parentElement) fitContainer(img.parentElement);\n"
            "          });\n"
            "        }\n"
            "      });\n"
            "      if (document.fonts && document.fonts.ready) {\n"
            "        document.fonts.ready.then(runFit);\n"
            "      }\n"
            "    }\n"
            "    var _fitTimer = null;\n"
            "    window.addEventListener('resize', function () {\n"
            "      clearTimeout(_fitTimer);\n"
            "      _fitTimer = setTimeout(runFit, 150);\n"
            "    });\n"
            "    if (document.readyState === 'loading') {\n"
            "      document.addEventListener('DOMContentLoaded', initFitObservers);\n"
            "      window.addEventListener('load', runFit);\n"
            "    } else {\n"
            "      initFitObservers();\n"
            "      window.addEventListener('load', runFit);\n"
            "    }\n"
            "  </script>\n"
            "</head>\n"
            "<body>\n"
            "<h1>Translation Report</h1>\n"
        )

    total = len(data)
    target_iso = _lang_name_to_iso(lang)  # F3.9
    _memo: dict[tuple, str] = {}  # F3.4 cross-page memo

    _aborted = False
    with open(html_path, "a", encoding="utf-8") as f:
        try:
            if not data and cancel_check and cancel_check():
                raise TranslationError("Translation cancelled")
            for i, slide in enumerate(data):
                if cancel_check and cancel_check():
                    raise TranslationError("Translation cancelled")
                slide_num = slide["slide_num"]
                segments = slide.get("segments", [])
                img_path = slide["image_path"]

                # ── TEXT-ONLY slide ────────────────────────────────────────────
                if not img_path:
                    segments_to_trans = [
                        s for s in segments if s.get("text", "").strip()
                    ]
                    if not segments_to_trans:
                        continue
                    raw_txt_hint = (slide.get("lang") or "").strip().lower()
                    txt_hint = (
                        raw_txt_hint[:2]
                        if (
                            raw_txt_hint
                            and raw_txt_hint != "unknown"
                            and raw_txt_hint[:2] in _ISO_TO_LANG_NAME
                        )
                        else None
                    )
                    translations = translate_segments(
                        segments_to_trans,
                        model,
                        lang,
                        batch_size=batch_size,
                        _memo=_memo,
                        cancel_check=cancel_check,
                        source_lang_hint=txt_hint,
                    )
                    if cancel_check and cancel_check():
                        raise TranslationError("Translation cancelled")
                    for idx, s in enumerate(segments_to_trans):
                        s["translation"] = translations.get(idx, "")

                    # F2.1: escape before HTML insertion
                    original_text = "\n\n".join(
                        _html.escape(s["text"]) for s in segments_to_trans
                    )
                    translated_text = "\n\n".join(
                        _html.escape(s["translation"])
                        if s.get("translation")
                        else (f"[untranslated: {_html.escape(s['text'][:40])}…]")
                        for s in segments_to_trans
                    )
                    translated_cls = (
                        "text-translated"
                        if any(s.get("translation") for s in segments_to_trans)
                        else "text-missing"
                    )
                    n_untrans = sum(
                        1 for s in segments_to_trans if not s.get("translation")
                    )
                    untrans_note = (
                        f'<p class="untranslated-note">'
                        f"{n_untrans} segment"
                        f"{'s' if n_untrans != 1 else ''} untranslated</p>"
                        if n_untrans > 0
                        else ""
                    )
                    f.write(
                        '<div class="row">'
                        '<div class="col col-left">'
                        f"<h3>Paragraph {slide_num}</h3>"
                        f'<p class="text-original" dir="auto">'
                        f"{original_text}</p>"
                        "</div>"
                        '<div class="col col-right">'
                        "<h3>Translation</h3>"
                        f'<p class="{translated_cls}" dir="auto">'
                        f"{translated_text}</p>"
                        f"{untrans_note}"
                        "</div>"
                        "</div>\n"
                    )
                    if progress_callback:
                        progress_callback(
                            f"Processed paragraph {slide_num}",
                            int((i + 1) / total * 100),
                        )
                    continue

                # ── IMAGE slide ───────────────────────────────────────────────
                rel_img = f"images/{Path(img_path).name}"
                safe_rel_img = _html.escape(rel_img, quote=True)

                # F3.7: filter by word character presence, not bare length
                segments_to_trans = [
                    s for s in segments if _HAS_WORD_CHAR.search(s.get("text", ""))
                ]

                if not segments_to_trans:
                    logger.debug(
                        "Slide %d: no translatable segments, skipping.", slide_num
                    )
                    for s in segments:
                        s["translation"] = ""
                else:
                    # F3.8 / F3.9: build paragraph groups first, then perform
                    # bilingual-safe whole-slide and per-group same_lang checks
                    groups = _group_segments_into_paragraphs(segments_to_trans)
                    group_texts = [
                        " ".join(s["text"] for s in grp).strip() for grp in groups
                    ]

                    whole_slide_same_lang = False
                    if target_iso and all(
                        _text_matches_target_script(gt, target_iso)
                        for gt in group_texts
                        if gt
                    ):
                        full_sample = " ".join(gt for gt in group_texts if gt)[:1500]
                        if len(full_sample.strip()) >= 50:
                            langs = _detect_langs_safe(full_sample)
                            if (
                                langs
                                and langs[0].prob > 0.90
                                and langs[0].lang[:2] == target_iso[:2]
                            ):
                                has_foreign_grp = False
                                for gt in group_texts:
                                    if len(gt) >= 20:
                                        g_langs = _detect_langs_safe(gt)
                                        if (
                                            g_langs
                                            and g_langs[0].lang[:2] != target_iso[:2]
                                            and g_langs[0].prob > 0.60
                                        ):
                                            has_foreign_grp = True
                                            break
                                if not has_foreign_grp:
                                    whole_slide_same_lang = True
                                    logger.info(
                                        "Slide %d: mono-language '%s' (%.0f%%) matches "
                                        "target '%s' — preserving without translation.",
                                        slide_num,
                                        langs[0].lang,
                                        langs[0].prob * 100,
                                        target_iso,
                                    )

                    if whole_slide_same_lang:
                        for grp in groups:
                            for s in grp:
                                s["translation"] = s.get("text", "")
                                s["same_lang"] = True
                                s.pop("redistributed_empty", None)
                    else:
                        to_translate_groups: list[
                            tuple[list[dict[str, Any]], dict[str, Any]]
                        ] = []
                        for g_idx, grp in enumerate(groups):
                            gt = group_texts[g_idx]
                            grp_same = False
                            if (
                                target_iso
                                and _text_matches_target_script(gt, target_iso)
                                and len(gt) >= 25
                                and len(gt.split()) >= 4
                            ):
                                g_langs = _detect_langs_safe(gt)
                                if (
                                    g_langs
                                    and g_langs[0].lang[:2] == target_iso[:2]
                                    and g_langs[0].prob > 0.88
                                ):
                                    if target_iso[:2] == "en":
                                        all_ascii = all(
                                            ord(c) < 128 for c in gt if c.isalpha()
                                        )
                                        if all_ascii or g_langs[0].prob > 0.94:
                                            grp_same = True
                                    else:
                                        grp_same = True

                            if grp_same:
                                for s in grp:
                                    s["translation"] = s.get("text", "")
                                    s["same_lang"] = True
                                    s.pop("redistributed_empty", None)
                            else:
                                for s in grp:
                                    s.pop("same_lang", None)
                                to_translate_groups.append(
                                    (grp, {"text": gt, "bbox": grp[0]["bbox"]})
                                )

                        if to_translate_groups:
                            effective_hint: str | None = None
                            foreign_sample = " ".join(
                                comb["text"] for _grp, comb in to_translate_groups
                            )[:800]
                            if len(foreign_sample.strip()) >= 30:
                                f_langs = _detect_langs_safe(foreign_sample)
                                if (
                                    f_langs
                                    and f_langs[0].lang[:2] != target_iso[:2]
                                    and f_langs[0].lang[:2] in _ISO_TO_LANG_NAME
                                ):
                                    effective_hint = f_langs[0].lang[:2]
                            if effective_hint is None:
                                raw_sl = (slide.get("lang") or "").strip().lower()
                                if (
                                    raw_sl
                                    and raw_sl != "unknown"
                                    and raw_sl[:2] != target_iso[:2]
                                    and raw_sl[:2] in _ISO_TO_LANG_NAME
                                ):
                                    effective_hint = raw_sl[:2]

                            combined = [comb for _grp, comb in to_translate_groups]
                            block_translations = translate_segments(
                                combined,
                                model,
                                lang,
                                batch_size=batch_size,
                                _memo=_memo,
                                cancel_check=cancel_check,
                                source_lang_hint=effective_hint,
                            )
                            if cancel_check and cancel_check():
                                raise TranslationError("Translation cancelled")
                            for t_idx, (grp, _comb) in enumerate(to_translate_groups):
                                block_text = block_translations.get(t_idx, "")
                                _redistribute_translation(grp, block_text)
                                for s in grp:
                                    tr_txt = (s.get("translation") or "").strip()
                                    orig_txt = (s.get("text") or "").strip()
                                    if tr_txt:
                                        ws_eq = (
                                            " ".join(tr_txt.split()).casefold()
                                            == " ".join(orig_txt.split()).casefold()
                                        )
                                        alnum_tr = "".join(
                                            c for c in tr_txt if c.isalnum()
                                        ).casefold()
                                        alnum_or = "".join(
                                            c for c in orig_txt if c.isalnum()
                                        ).casefold()
                                        alnum_eq = (
                                            len(alnum_or) >= 4 and alnum_tr == alnum_or
                                        )
                                        if ws_eq or alnum_eq:
                                            s["same_lang"] = True

                with Image.open(img_path) as img:
                    w, h = img.size

                overlay_html = get_overlay_html(
                    w, h, rel_img, segments_to_trans, img_path=img_path
                )

                f.write(
                    '<div class="row">'
                    '<div class="col col-left">'
                    f"<h3>Original (Slide {slide_num})</h3>"
                    f'<img src="{safe_rel_img}" loading="lazy">'
                    "</div>"
                    '<div class="col col-right">'
                    "<h3>Translated Overlay</h3>"
                    f"{overlay_html}"
                    "</div>"
                    "</div>\n"
                )

                if progress_callback:
                    progress_callback(
                        f"Processed slide {slide_num}",
                        int((i + 1) / total * 100),
                    )

        except Exception as exc:
            _aborted = True
            logger.error("Report aborted mid-run: %s", exc)
            raise
        finally:
            if _aborted:
                f.write(
                    '<p style="color:red;text-align:center;padding:12px">'
                    "&#9888; Report was interrupted — output may be incomplete."
                    "</p>\n"
                )
            f.write("</body></html>\n")


def write_batch_index_html(
    batch_dir: Path,
    entries: list[dict[str, Any]],
    target_lang: str,
) -> Path:
    """Write a self-contained, XSS-safe index.html linking a separate-mode batch.

    Args:
        batch_dir: Root directory containing per-document translated subfolders.
        entries: List of dicts with ``filename``, ``html_rel_path``, and ``page_count``.
        target_lang: Target language display name.

    Returns:
        Path to the written ``batch_dir / "index.html"`` file.
    """
    batch_path = Path(batch_dir)
    batch_path.mkdir(parents=True, exist_ok=True)
    index_path = batch_path / "index.html"

    safe_lang = _html.escape(str(target_lang or DEFAULT_LANG), quote=True)
    doc_count = len(entries)
    doc_noun = "document" if doc_count == 1 else "documents"
    summary_text = f"{doc_count} {doc_noun} translated to {safe_lang}"

    total_pages = 0
    cards_html: list[str] = []
    for idx, entry in enumerate(entries, start=1):
        raw_name = str(entry.get("filename", f"Document {idx}"))
        safe_name = _html.escape(raw_name, quote=True)

        raw_rel = str(entry.get("html_rel_path", "")).strip().replace("\\", "/")
        scheme_probe = re.sub(r"[\x00-\x20]+", "", raw_rel).lower()
        first_seg = scheme_probe.split("/", 1)[0]
        if not raw_rel or raw_rel.startswith("/") or ":" in first_seg:
            safe_href = "#"
        else:
            safe_href = _html.escape(raw_rel, quote=True)

        try:
            n_pages = max(0, int(entry.get("page_count", 0) or 0))
        except (TypeError, ValueError):
            n_pages = 0
        total_pages += n_pages
        page_label = f"{n_pages} page" if n_pages == 1 else f"{n_pages} pages"

        cards_html.append(
            f'      <a class="doc-card" href="{safe_href}">\n'
            f'        <span class="doc-index">{idx:02d}</span>\n'
            '        <span class="doc-body">\n'
            f'          <span class="doc-title">{safe_name}</span>\n'
            f'          <span class="doc-meta">{page_label}</span>\n'
            "        </span>\n"
            '        <span class="doc-action">Open Report'
            '<svg class="chevron" viewBox="0 0 16 16" aria-hidden="true">'
            '<path d="M6 3.5L10.5 8 6 12.5" fill="none" stroke="currentColor" '
            'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
            "</svg></span>\n"
            "      </a>"
        )

    total_page_label = (
        f"{total_pages} total page"
        if total_pages == 1
        else f"{total_pages} total pages"
    )
    cards_block = (
        "\n".join(cards_html)
        if cards_html
        else '      <div class="empty-state">No translated documents in this batch.</div>'
    )

    html_doc = (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="UTF-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f"  <title>Batch Translation Report — {safe_lang}</title>\n"
        "  <style>\n"
        "    :root {\n"
        "      color-scheme: light dark;\n"
        "      --bg: #F5F3F7;\n"
        "      --surface: #FFFFFF;\n"
        "      --surface-hover: #FAF9FC;\n"
        "      --fg: #1D1B22;\n"
        "      --fg-muted: #656070;\n"
        "      --accent: #6B5A8E;\n"
        "      --accent-soft: rgba(107, 90, 142, 0.10);\n"
        "      --border: rgba(29, 27, 34, 0.12);\n"
        "      --hairline: 1px;\n"
        "    }\n"
        "    @media (-webkit-min-device-pixel-ratio: 2), (min-resolution: 2dppx) {\n"
        "      :root { --hairline: 0.5px; }\n"
        "    }\n"
        "    @media (prefers-color-scheme: dark) {\n"
        "      :root {\n"
        "        --bg: #121016;\n"
        "        --surface: #18151E;\n"
        "        --surface-hover: #201C28;\n"
        "        --fg: #ECE9F1;\n"
        "        --fg-muted: #9D96AA;\n"
        "        --accent: #9E8EC2;\n"
        "        --accent-soft: rgba(158, 142, 194, 0.14);\n"
        "        --border: rgba(255, 255, 255, 0.10);\n"
        "      }\n"
        "    }\n"
        "    * { box-sizing: border-box; }\n"
        "    body {\n"
        "      margin: 0;\n"
        "      padding: 48px 20px 64px;\n"
        '      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", '
        '"Segoe UI", system-ui, sans-serif;\n'
        "      background: var(--bg);\n"
        "      color: var(--fg);\n"
        "      -webkit-font-smoothing: antialiased;\n"
        "    }\n"
        "    .wrap {\n"
        "      max-width: 760px;\n"
        "      margin: 0 auto;\n"
        "    }\n"
        "    .header {\n"
        "      margin-bottom: 28px;\n"
        "      padding-bottom: 20px;\n"
        "      border-bottom: var(--hairline) solid var(--border);\n"
        "    }\n"
        "    .eyebrow {\n"
        "      display: inline-block;\n"
        "      font-size: 12px;\n"
        "      font-weight: 600;\n"
        "      letter-spacing: 0.04em;\n"
        "      text-transform: uppercase;\n"
        "      color: var(--accent);\n"
        "      background: var(--accent-soft);\n"
        "      padding: 4px 10px;\n"
        "      border-radius: 999px;\n"
        "      margin-bottom: 12px;\n"
        "    }\n"
        "    h1 {\n"
        "      margin: 0 0 8px;\n"
        "      font-size: 26px;\n"
        "      font-weight: 650;\n"
        "      letter-spacing: -0.02em;\n"
        "    }\n"
        "    .summary {\n"
        "      margin: 0;\n"
        "      font-size: 15px;\n"
        "      color: var(--fg-muted);\n"
        "    }\n"
        "    .summary-sep {\n"
        "      margin: 0 8px;\n"
        "      opacity: 0.5;\n"
        "    }\n"
        "    .card-list {\n"
        "      display: flex;\n"
        "      flex-direction: column;\n"
        "      gap: 10px;\n"
        "    }\n"
        "    .doc-card {\n"
        "      display: flex;\n"
        "      align-items: center;\n"
        "      gap: 16px;\n"
        "      padding: 16px 18px;\n"
        "      background: var(--surface);\n"
        "      border: var(--hairline) solid var(--border);\n"
        "      border-radius: 12px;\n"
        "      color: inherit;\n"
        "      text-decoration: none;\n"
        "      transition: background 140ms ease, border-color 140ms ease, "
        "transform 140ms ease;\n"
        "    }\n"
        "    .doc-card:hover, .doc-card:focus-visible {\n"
        "      background: var(--surface-hover);\n"
        "      border-color: var(--accent);\n"
        "      outline: none;\n"
        "    }\n"
        "    .doc-index {\n"
        "      flex: 0 0 34px;\n"
        "      height: 34px;\n"
        "      display: inline-flex;\n"
        "      align-items: center;\n"
        "      justify-content: center;\n"
        "      font-size: 12px;\n"
        "      font-weight: 600;\n"
        "      font-variant-numeric: tabular-nums;\n"
        "      color: var(--accent);\n"
        "      background: var(--accent-soft);\n"
        "      border-radius: 8px;\n"
        "    }\n"
        "    .doc-body {\n"
        "      flex: 1 1 auto;\n"
        "      min-width: 0;\n"
        "      display: flex;\n"
        "      flex-direction: column;\n"
        "      gap: 3px;\n"
        "    }\n"
        "    .doc-title {\n"
        "      font-size: 15px;\n"
        "      font-weight: 600;\n"
        "      white-space: nowrap;\n"
        "      overflow: hidden;\n"
        "      text-overflow: ellipsis;\n"
        "    }\n"
        "    .doc-meta {\n"
        "      font-size: 13px;\n"
        "      color: var(--fg-muted);\n"
        "    }\n"
        "    .doc-action {\n"
        "      flex: 0 0 auto;\n"
        "      display: inline-flex;\n"
        "      align-items: center;\n"
        "      gap: 6px;\n"
        "      font-size: 13px;\n"
        "      font-weight: 600;\n"
        "      color: var(--accent);\n"
        "    }\n"
        "    .chevron {\n"
        "      width: 15px;\n"
        "      height: 15px;\n"
        "    }\n"
        "    .empty-state {\n"
        "      padding: 28px;\n"
        "      text-align: center;\n"
        "      color: var(--fg-muted);\n"
        "      background: var(--surface);\n"
        "      border: var(--hairline) solid var(--border);\n"
        "      border-radius: 12px;\n"
        "    }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        '  <main class="wrap">\n'
        '    <header class="header">\n'
        '      <span class="eyebrow">Loctran Batch</span>\n'
        "      <h1>Translation Reports</h1>\n"
        f'      <p class="summary">{summary_text}'
        f'<span class="summary-sep">&middot;</span>{total_page_label}</p>\n'
        "    </header>\n"
        '    <section class="card-list">\n'
        f"{cards_block}\n"
        "    </section>\n"
        "  </main>\n"
        "</body>\n"
        "</html>\n"
    )

    index_path.write_text(html_doc, encoding="utf-8")
    return index_path


def main() -> None:
    """CLI entry point for standalone translation."""
    parser = argparse.ArgumentParser(description="LLM Translator")
    parser.add_argument(
        "input_path",
        help="Path to 'outputs' folder or specific document folder",
    )
    # F3.10: corrected help text — this is the *target* language
    parser.add_argument(
        "--lang", default=DEFAULT_LANG, help="Target language for translation"
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Ollama model")

    args = parser.parse_args()

    log_level = logging.DEBUG if DEBUG_MODE else logging.WARNING
    logging.basicConfig(
        level=log_level,
        format="%(levelname)s [%(name)s] %(message)s",
        stream=sys.stderr,
    )

    try:
        _get_ollama().list()
    except Exception:
        print("Ollama not connected.")
        return

    input_path = Path(args.input_path).resolve()
    if (input_path / "input_data.json").exists():
        process_folder(input_path, args.lang, args.model)
    else:
        for d in sorted(input_path.iterdir()):
            if d.is_dir() and not d.name.startswith("."):
                process_folder(d, args.lang, args.model)


if __name__ == "__main__":
    main()
