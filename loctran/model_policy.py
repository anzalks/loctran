from __future__ import annotations

import ctypes
import logging
import os
import re
import sys
from typing import Any

logger = logging.getLogger("loctran.model_policy")
DEFAULT_MODEL = "translategemma:4b"
DEFAULT_OCR_MODEL = "glm-ocr"
LOW_RESOURCE_MODEL = DEFAULT_MODEL


def _get_ollama() -> Any:
    """Return the ollama module if available.

    Returns:
        Imported ollama module object.

    Raises:
        RuntimeError: If the optional ollama dependency is unavailable.
    """
    try:
        import ollama  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Missing optional dependency 'ollama'.") from exc
    return ollama


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def estimate_system_ram_gb() -> float:
    """Estimate installed system RAM in GiB using the Python standard library.

    Returns:
        Total RAM in GiB (falls back to 8.0 GiB when OS probes are unavailable).
    """
    if sys.platform == "win32":
        try:
            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            windll = getattr(ctypes, "windll", None)
            if windll is not None and windll.kernel32.GlobalMemoryStatusEx(
                ctypes.byref(stat)
            ):
                if stat.ullTotalPhys > 0:
                    return float(stat.ullTotalPhys) / float(1024**3)
        except Exception:
            pass
        return 8.0

    sysconf_fn = getattr(os, "sysconf", None)
    if callable(sysconf_fn):
        try:
            page_size = int(sysconf_fn("SC_PAGE_SIZE"))
            phys_pages = int(sysconf_fn("SC_PHYS_PAGES"))
            if page_size > 0 and phys_pages > 0:
                return (page_size * phys_pages) / float(1024**3)
        except (ValueError, OSError, TypeError):
            pass

    return 8.0


def normalize_model_tag(name: str) -> str:
    """Append ':latest' to a model name that has no tag specified (F7.6)."""
    return name if ":" in name else f"{name}:latest"


def choose_startup_model(
    ram_gb: float,
    default_model: str = DEFAULT_MODEL,
    low_resource_model: str | None = None,
) -> str:
    """Return the appropriate startup model given available RAM (F7.8)."""
    if low_resource_model and ram_gb < 8.0:
        return low_resource_model
    return default_model


def extract_model_size_b(model_name: str) -> float | None:
    """Extract approximate parameter size from a model tag.

    Args:
        model_name: Model name or tag.

    Returns:
        Parsed parameter size in billions, or None if unknown.
    """
    match = re.search(r"(\d+(?:\.\d+)?)\s*b\b", model_name.lower())
    if not match:
        return None
    return float(match.group(1))


_RAM_PER_BILLION_PARAMS = 0.7


def should_warn_large_model(model_name: str, ram_gb: float) -> bool:
    """Return True when the model likely requires more RAM than available (F7.7).

    Uses ~0.7 GiB per billion parameters as an approximation.
    """
    size_b = extract_model_size_b(model_name)
    if size_b is None:
        return False
    return size_b * _RAM_PER_BILLION_PARAMS > ram_gb


def is_ollama_reachable() -> bool:
    """Return True if the Ollama server responds to a model-list probe."""
    try:
        _get_ollama().list()
        return True
    except Exception:
        return False


def list_local_models() -> list[str]:
    """List model tags available in the local Ollama store.

    Returns:
        List of model names. Returns empty list when unavailable.
    """
    try:
        result = _get_ollama().list()
    except Exception:
        return []

    if hasattr(result, "models"):
        return [m.model for m in result.models if getattr(m, "model", None)]

    models = result.get("models", []) if isinstance(result, dict) else []
    return [m.get("model", "") or m.get("name", "") for m in models if m]


def pull_model(model_name: str) -> bool:
    """Pull a model into the local Ollama model store.

    Args:
        model_name: Model tag to pull.

    Returns:
        True if pull request succeeded, otherwise False.
    """
    try:
        _get_ollama().pull(model_name)
        return True
    except Exception as exc:
        logger.warning("Failed to pull model '%s': %s", model_name, exc)
        return False


def ensure_startup_model(
    translation_model: str = DEFAULT_MODEL,
    ocr_model: str = DEFAULT_OCR_MODEL,
    default_model: str | None = None,
    low_resource_model: str | None = None,
) -> dict[str, Any]:
    """Ensure startup model availability.

    Legacy mode: when both default_model and low_resource_model are provided,
    preserve the previous single-model pull policy.

    Dual-model mode: verify/pull both OCR and translation models.
    """
    selected_translation = default_model or translation_model
    ram_gb = estimate_system_ram_gb()
    selected_model = choose_startup_model(
        ram_gb,
        default_model=selected_translation,
        low_resource_model=low_resource_model,
    )

    warning = None
    if should_warn_large_model(selected_translation, ram_gb):
        warning = (
            f"Model {selected_translation} may be too large for {ram_gb:.1f} GiB RAM. "
            "Consider a <4B model for smoother performance."
        )

    legacy_mode = bool(default_model and low_resource_model)
    if legacy_mode:
        local_models = list_local_models()
        pulled = False
        if not local_models:
            pulled = pull_model(selected_model)
        return {
            "ram_gb": ram_gb,
            "selected_model": selected_model,
            "pulled": pulled,
            "warning": warning,
            "required_models": [selected_model],
            "missing_models": ([] if (local_models or pulled) else [selected_model]),
            "pulled_models": [selected_model] if pulled else [],
            "verified": bool(local_models or pulled),
        }

    required_models = [selected_translation]
    if ocr_model:
        required_models.append(ocr_model)
    local_models = list_local_models()
    local_normalized = {normalize_model_tag(m) for m in local_models}

    missing_models = [
        m for m in required_models if normalize_model_tag(m) not in local_normalized
    ]
    pulled_models: list[str] = []
    for model_name in missing_models:
        if pull_model(model_name):
            pulled_models.append(model_name)

    refreshed_normalized = {normalize_model_tag(m) for m in list_local_models()}
    still_missing = [
        m for m in required_models if normalize_model_tag(m) not in refreshed_normalized
    ]
    pulled = bool(pulled_models)
    verified = not still_missing

    return {
        "ram_gb": ram_gb,
        "selected_model": selected_model,
        "required_models": required_models,
        "missing_models": still_missing,
        "pulled_models": pulled_models,
        "verified": verified,
        "pulled": pulled,
        "warning": warning,
    }
