from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Any, Dict, Optional, Set
from urllib.parse import urlparse

import uvicorn
from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from loctran import __version__ as _LOCTRAN_VERSION
from loctran.config import AppSettings, get_loctran_home, load_settings
from loctran.model_policy import (
    choose_startup_model,
    ensure_startup_model,
    estimate_system_ram_gb,
    is_ollama_reachable,
    list_local_models,
    normalize_model_tag,
    should_warn_large_model,
)

# --- Configuration & Logging ---
SETTINGS: AppSettings = load_settings()
DEBUG_MODE = SETTINGS.debug

# Configure Logging
logging.basicConfig(
    level=logging.DEBUG if DEBUG_MODE else logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("loctran")


def reconfigure_logging() -> None:
    """Re-read LOCTRAN_DEBUG env var and update log level accordingly."""
    global DEBUG_MODE
    DEBUG_MODE = os.getenv("LOCTRAN_DEBUG", "") == "1" or SETTINGS.debug
    level = logging.DEBUG if DEBUG_MODE else logging.INFO
    logging.getLogger().setLevel(level)
    logger.setLevel(level)


# F4.13: Runtime dirs in LOCTRAN_HOME (not repo root / site-packages)
BASE_DIR = Path(__file__).parent.parent.parent
LOCTRAN_HOME = get_loctran_home()
UPLOAD_DIR = LOCTRAN_HOME / "uploads"
OUTPUT_DIR = LOCTRAN_HOME / "outputs"


def _ensure_runtime_dirs() -> None:
    """Create runtime upload and output directories on demand."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# F4.6: filename sanitization
_UNSAFE_CHARS = re.compile(r"[^a-zA-Z0-9._\-]")


def _sanitize_filename(name: str) -> str:
    """Return a safe basename: strip path components, replace unsafe chars."""
    basename = Path(name).name
    safe = _UNSAFE_CHARS.sub("_", basename)
    return safe or "upload"


_SERIES_STEM_RE = re.compile(r"^(.{3,}?)[._\- ]+\d+$")
_KNOWN_OUTPUT_SUFFIXES: tuple[str, ...] = (
    "/index.html",
    ".jpeg",
    ".html",
    ".pdf",
    ".zip",
    ".jpg",
    ".png",
)


def _safe_stem_or_default(raw_stem: str, default: str = "document") -> str:
    """Sanitize a filename stem, returning ``default`` when empty."""
    trimmed = raw_stem.strip()
    if not trimmed:
        return default
    cleaned = _sanitize_filename(trimmed).strip("._")
    if not cleaned or (cleaned == "upload" and trimmed != "upload"):
        return default
    return cleaned


def suggest_output_stem(filenames: Sequence[str]) -> str:
    """Suggest a smart default stem across 1 or more input filenames."""
    if not filenames:
        return "document"
    first_raw_stem = Path(Path(filenames[0]).name).stem
    first_clean = _safe_stem_or_default(first_raw_stem, "document")
    if len(filenames) < 2:
        return first_clean

    shared_base: str | None = None
    for fn in filenames:
        raw_stem = Path(Path(fn).name).stem
        m = _SERIES_STEM_RE.match(raw_stem)
        if not m:
            return first_clean
        cand_base = _safe_stem_or_default(m.group(1), "")
        if len(cand_base) < 3:
            return first_clean
        if shared_base is None:
            shared_base = cand_base
        elif cand_base.lower() != shared_base.lower():
            return first_clean
    return shared_base or first_clean


def _clean_custom_output_stem(raw_name: str | None) -> str | None:
    """Normalize a user-provided custom output name to a safe stem or None."""
    if raw_name is None:
        return None
    trimmed = raw_name.strip()
    if not trimmed:
        return None
    lower = trimmed.lower()
    for suffix in _KNOWN_OUTPUT_SUFFIXES:
        if lower.endswith(suffix):
            trimmed = trimmed[: len(trimmed) - len(suffix)].strip()
            break
    if not trimmed:
        return None
    base = Path(trimmed.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        return None
    cleaned = _sanitize_filename(base).strip("._")
    if not cleaned or (cleaned == "upload" and base != "upload"):
        return None
    return cleaned


def _unique_output_file(directory: Path, stem: str, ext: str) -> Path:
    """Return a non-overwriting file path (``<stem><ext>``, ``<stem>_2<ext>``, ...)."""
    norm_ext = ext if ext.startswith(".") else f".{ext}"
    safe_stem = _safe_stem_or_default(stem, "document")
    candidate = directory / f"{safe_stem}{norm_ext}"
    pages_zip = directory / f"{safe_stem}_pages.zip"
    k = 2
    while candidate.exists() or pages_zip.exists():
        candidate = directory / f"{safe_stem}_{k}{norm_ext}"
        pages_zip = directory / f"{safe_stem}_{k}_pages.zip"
        k += 1
    return candidate


def _unique_output_dir(directory: Path, stem: str) -> Path:
    """Return a non-overwriting directory path (``<stem>``, ``<stem>_2``, ...)."""
    safe_stem = _safe_stem_or_default(stem, "document")
    candidate = directory / safe_stem
    k = 2
    while candidate.exists() and (not candidate.is_dir() or any(candidate.iterdir())):
        candidate = directory / f"{safe_stem}_{k}"
        k += 1
    return candidate


def _format_reduction(original_size: int, compressed_size: int) -> str:
    """Return formatted reduction percentage only when positive (> 0.0%), else ''."""
    if original_size > 0 and compressed_size < original_size:
        pct = (1 - compressed_size / original_size) * 100
        if round(pct, 1) > 0.0:
            return f"{pct:.1f}%"
    return ""


# F5.5: module-level keyword sets shared by endpoint validation and role filter
_VISION_KEYWORDS: tuple[str, ...] = (
    "vision",
    "llava",
    "moondream",
    "glm-ocr",
    "clip",
    "pixtral",
    "minicpm-v",
    "phi4",
)
_TRANSLATE_KEYWORDS: tuple[str, ...] = (
    "gemma",
    "qwen",
    "llama",
    "mistral",
    "hunyuan",
    "phi",
    "deepseek",
)


try:
    from loctran.extraction import process_file, process_files_merged
    from loctran.server.compress import (
        batch_compress_files,
        compress_file,
        format_size,
        merge_and_compress_files,
        parse_size,
    )
    from loctran.server.store import cleanup_old_jobs as _store_cleanup
    from loctran.server.store import init_db, list_active_jobs, upsert_job
    from loctran.translate import (
        DEFAULT_MODEL,
        check_ollama_connection,
        list_models,
        process_folder,
        write_batch_index_html,
    )
except ImportError as e:
    logger.error(f"Failed to import local modules: {e}")
    sys.exit(1)


# --- State Management ---
class JobStatus:
    QUEUED = "queued"
    EXTRACTING = "extracting"
    TRANSLATING = "translating"
    COMPLETED = "completed"
    FAILED = "failed"
    COMPRESSING = "compressing"
    CANCELLED = "cancelled"


# In-process cache (write-through to SQLite via store.py)
jobs: Dict[str, dict] = {}

# Lifecycle Management
active_connections: Set[WebSocket] = set()
DIALOG_OPEN = False
GRACE_PERIOD = 30  # F4.1: ≥30s to avoid killing active jobs
SHUTDOWN_EVENT = threading.Event()
JOB_RETENTION_SECONDS = 3600  # 1 Hour
_pending_shutdown_task: asyncio.Task[None] | None = None
_server_instance: uvicorn.Server | None = None
_signal_handlers_installed = False
_pull_status: dict[str, str] = {}  # F4.19: shared model pull progress
_model_pull_status: dict[str, dict] = {}  # per-model pull tracking

# F4.5: concurrency control
_JOB_SEMAPHORE = threading.Semaphore(2)
_cancel_requested: set[str] = set()

# Ollama Process Management
# Track whether Ollama was pre-existing (not spawned by this app)
ollama_was_preexisting = False
# Track the subprocess.Popen handle if *this* app spawned Ollama
_ollama_proc: subprocess.Popen | None = None

# --- Helper Functions ---


def _cleanup_stale_uploads(max_age_seconds: int = 86400) -> None:
    """F4.14: Delete upload files older than max_age_seconds (default 24h)."""
    if not UPLOAD_DIR.exists():
        return
    cutoff = time.time() - max_age_seconds
    for f in UPLOAD_DIR.iterdir():
        try:
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink()
                logger.info("Removed stale upload: %s", f.name)
        except Exception as exc:
            logger.warning("Failed to remove stale upload %s: %s", f, exc)


def _supports_kwarg(fn: Any, name: str) -> bool:
    """Return True if callable accepts keyword argument `name`."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    return name in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )


def _safe_cleanup_upload(file_path: Path) -> None:
    """Delete file_path only if it exists inside UPLOAD_DIR."""
    try:
        if file_path.exists() and file_path.resolve().is_relative_to(
            UPLOAD_DIR.resolve()
        ):
            file_path.unlink()
            logger.debug(f"Cleaned up upload file: {file_path}")
    except Exception as e:
        logger.warning(f"Failed to cleanup upload file {file_path}: {e}")


# --- Background Tasks ---


def _report_ocr_fallbacks(doc_dir, job_id, update_progress):
    """Check extracted data for AI OCR fallbacks and report to the user."""
    try:
        import json as _json

        json_path = doc_dir / "input_data.json"
        if not json_path.exists():
            return
        data = _json.loads(json_path.read_text(encoding="utf-8"))
        fallback_count = 0
        total_ai = 0
        for slide in data:
            for seg in slide.get("segments", []):
                if seg.get("ai_ocr_fallback"):
                    fallback_count += 1
                if seg.get("method", "").startswith("AI OCR"):
                    total_ai += 1
        if fallback_count > 0:
            msg = (
                f"AI OCR: {total_ai} segments enhanced, "
                f"{fallback_count} fell back to Tesseract "
                "(model may be unavailable)"
            )
            update_progress(msg, 48)
            if job_id in jobs:
                jobs[job_id]["ocr_fallback_count"] = fallback_count
    except Exception:
        pass


def run_pipeline(
    job_id: str,
    file_path: Path,
    lang: str,
    model: str,
    original_filename: str,
    output_root: Path | None = None,
    use_ai_ocr: bool = False,
    vision_model: str = "glm-ocr:latest",
    source_lang: str = "auto",  # F5.9
    output_name: str | None = None,
):
    """Background task to run extraction and translation."""

    def is_cancelled() -> bool:
        return (
            job_id in _cancel_requested
            or jobs.get(job_id, {}).get("status") == JobStatus.CANCELLED
        )

    def _mark_cancelled() -> None:
        _cancel_requested.discard(job_id)
        if job_id in jobs:
            jobs[job_id]["status"] = JobStatus.CANCELLED
            jobs[job_id]["message"] = "Job cancelled"
            upsert_job(jobs[job_id])

    # F4.5: Acquire concurrency slot; check cancel before heavy work
    with _JOB_SEMAPHORE:
        try:
            if is_cancelled():
                _mark_cancelled()
                return

            _ensure_runtime_dirs()
            effective_output_root = (
                output_root if output_root is not None else OUTPUT_DIR
            )
            effective_output_root.mkdir(parents=True, exist_ok=True)

            def update_progress(msg, percent):
                if is_cancelled():
                    return
                if job_id in jobs:
                    jobs[job_id]["message"] = msg
                    jobs[job_id]["progress"] = percent
                    upsert_job(jobs[job_id])

            # F5.3: monotonic progress — extraction 0-50, translation 50-100
            def _ext_progress(msg, pct):
                update_progress(msg, int(pct / 2))

            def _trans_progress(msg, pct):
                update_progress(msg, 50 + int(pct / 2))

            jobs[job_id]["status"] = JobStatus.EXTRACTING
            update_progress("Starting extraction...", 0)
            logger.info(f"Job {job_id}: Started extraction for {file_path.name}")

            # F4.16: Use custom output stem if supplied, else original filename stem
            custom_stem = _clean_custom_output_stem(output_name)
            folder_name = custom_stem or _safe_stem_or_default(
                Path(original_filename).stem, "document"
            )

            ext_kwargs: dict[str, Any] = {
                "progress_callback": _ext_progress,
                "folder_name": folder_name,
                "use_ai_ocr": use_ai_ocr,
                "vision_model": vision_model,
                "source_lang": source_lang,  # F5.9
            }
            if _supports_kwarg(process_file, "cancel_check"):
                ext_kwargs["cancel_check"] = is_cancelled

            doc_dir = process_file(
                file_path,
                effective_output_root,
                **ext_kwargs,
            )

            if is_cancelled():
                _mark_cancelled()
                return

            if not doc_dir:
                raise Exception("Extraction failed to create output directory")

            jobs[job_id]["result_path"] = str(doc_dir)

            # Report AI OCR fallback if it occurred
            if use_ai_ocr:
                _report_ocr_fallbacks(doc_dir, job_id, update_progress)

            # F4.5: check cancel between stages
            if is_cancelled():
                _mark_cancelled()
                return

            jobs[job_id]["status"] = JobStatus.TRANSLATING
            update_progress("Starting translation...", 50)

            trans_kwargs: dict[str, Any] = {"progress_callback": _trans_progress}
            if _supports_kwarg(process_folder, "cancel_check"):
                trans_kwargs["cancel_check"] = is_cancelled

            process_folder(doc_dir, lang, model, **trans_kwargs)

            if is_cancelled():
                _mark_cancelled()
                return

            update_progress("All done!", 100)
            jobs[job_id]["status"] = JobStatus.COMPLETED
            jobs[job_id]["result_url"] = f"/view/{job_id}/{doc_dir.name}.html"
            jobs[job_id]["stats"] = {
                "file_count": 1,
                "merged": False,
                "saved_as": Path(jobs[job_id]["result_path"]).name,
            }
            upsert_job(jobs[job_id])
            logger.info(f"Job {job_id}: Completed successfully")

        except Exception as e:
            if is_cancelled():
                logger.info(f"Job {job_id}: Cancelled during execution")
                _mark_cancelled()
                return
            logger.error(f"Job {job_id} Failed: {e}", exc_info=True)
            if job_id in jobs:
                jobs[job_id]["status"] = JobStatus.FAILED
                jobs[job_id]["message"] = f"Error: {str(e)}"
                upsert_job(jobs[job_id])
        finally:
            _cancel_requested.discard(job_id)
            _safe_cleanup_upload(file_path)


def run_batch_pipeline(
    job_id: str,
    file_items: list[tuple[Path, str]],
    lang: str,
    model: str,
    output_root: Path | None = None,
    use_ai_ocr: bool = False,
    vision_model: str = "glm-ocr:latest",
    source_lang: str = "auto",
    merge: bool = False,
    output_name: str | None = None,
) -> None:
    """Background task to run multi-file separate or merged translation."""
    import json as _json

    def is_cancelled() -> bool:
        return (
            job_id in _cancel_requested
            or jobs.get(job_id, {}).get("status") == JobStatus.CANCELLED
        )

    def _mark_cancelled() -> None:
        _cancel_requested.discard(job_id)
        if job_id in jobs:
            jobs[job_id]["status"] = JobStatus.CANCELLED
            jobs[job_id]["message"] = "Job cancelled"
            upsert_job(jobs[job_id])

    with _JOB_SEMAPHORE:
        try:
            if is_cancelled():
                _mark_cancelled()
                return

            _ensure_runtime_dirs()
            effective_output_root = (
                output_root if output_root is not None else OUTPUT_DIR
            )
            effective_output_root.mkdir(parents=True, exist_ok=True)

            def update_progress(msg: str, percent: int) -> None:
                if is_cancelled():
                    return
                if job_id in jobs:
                    jobs[job_id]["message"] = msg
                    jobs[job_id]["progress"] = percent
                    upsert_job(jobs[job_id])

            orig_names = [orig for _, orig in file_items]
            custom_stem = _clean_custom_output_stem(output_name)
            suggested_stem = suggest_output_stem(orig_names)
            n_files = len(file_items)

            if n_files == 1 and not merge:
                src_path, original_filename = file_items[0]

                def _ext_progress_single(msg: str, pct: int) -> None:
                    update_progress(msg, int(pct / 2))

                def _trans_progress_single(msg: str, pct: int) -> None:
                    update_progress(msg, 50 + int(pct / 2))

                jobs[job_id]["status"] = JobStatus.EXTRACTING
                update_progress("Starting extraction...", 0)

                single_folder_name = custom_stem or _safe_stem_or_default(
                    Path(original_filename).stem, "document"
                )
                ext_kwargs: dict[str, Any] = {
                    "progress_callback": _ext_progress_single,
                    "folder_name": single_folder_name,
                    "use_ai_ocr": use_ai_ocr,
                    "vision_model": vision_model,
                    "source_lang": source_lang,
                }
                if _supports_kwarg(process_file, "cancel_check"):
                    ext_kwargs["cancel_check"] = is_cancelled

                doc_dir = process_file(src_path, effective_output_root, **ext_kwargs)
                if is_cancelled():
                    _mark_cancelled()
                    return
                if not doc_dir:
                    raise Exception("Extraction failed to create output directory")

                jobs[job_id]["result_path"] = str(doc_dir)
                if use_ai_ocr:
                    _report_ocr_fallbacks(doc_dir, job_id, update_progress)
                if is_cancelled():
                    _mark_cancelled()
                    return

                jobs[job_id]["status"] = JobStatus.TRANSLATING
                update_progress("Starting translation...", 50)

                trans_kwargs: dict[str, Any] = {
                    "progress_callback": _trans_progress_single
                }
                if _supports_kwarg(process_folder, "cancel_check"):
                    trans_kwargs["cancel_check"] = is_cancelled

                process_folder(doc_dir, lang, model, **trans_kwargs)
                if is_cancelled():
                    _mark_cancelled()
                    return

                update_progress("All done!", 100)
                jobs[job_id]["status"] = JobStatus.COMPLETED
                jobs[job_id]["result_url"] = f"/view/{job_id}/{doc_dir.name}.html"
                jobs[job_id]["stats"] = {
                    "file_count": 1,
                    "merged": False,
                    "saved_as": Path(jobs[job_id]["result_path"]).name,
                }
                upsert_job(jobs[job_id])
                return

            if merge:

                def _ext_progress_merge(msg: str, pct: int) -> None:
                    update_progress(msg, int(pct / 2))

                def _trans_progress_merge(msg: str, pct: int) -> None:
                    update_progress(msg, 50 + int(pct / 2))

                jobs[job_id]["status"] = JobStatus.EXTRACTING
                update_progress("Starting merged extraction...", 0)

                merged_name = custom_stem or f"{suggested_stem}_merged"
                merge_kwargs: dict[str, Any] = {
                    "merged_name": merged_name,
                    "force_ocr": False,
                    "use_ai_ocr": use_ai_ocr,
                    "vision_model": vision_model,
                    "progress_callback": _ext_progress_merge,
                    "source_lang": source_lang,
                }
                if _supports_kwarg(process_files_merged, "cancel_check"):
                    merge_kwargs["cancel_check"] = is_cancelled
                if _supports_kwarg(process_files_merged, "source_names"):
                    merge_kwargs["source_names"] = orig_names

                doc_dir = process_files_merged(
                    [p for p, _ in file_items],
                    effective_output_root,
                    **merge_kwargs,
                )
                if is_cancelled():
                    _mark_cancelled()
                    return
                if not doc_dir:
                    raise Exception(
                        "Merged extraction failed to create output directory"
                    )

                jobs[job_id]["result_path"] = str(doc_dir)
                if use_ai_ocr:
                    _report_ocr_fallbacks(doc_dir, job_id, update_progress)
                if is_cancelled():
                    _mark_cancelled()
                    return

                jobs[job_id]["status"] = JobStatus.TRANSLATING
                update_progress("Starting translation...", 50)

                trans_kwargs = {"progress_callback": _trans_progress_merge}
                if _supports_kwarg(process_folder, "cancel_check"):
                    trans_kwargs["cancel_check"] = is_cancelled

                process_folder(doc_dir, lang, model, **trans_kwargs)
                if is_cancelled():
                    _mark_cancelled()
                    return

                update_progress("All done!", 100)
                jobs[job_id]["status"] = JobStatus.COMPLETED
                jobs[job_id]["result_url"] = f"/view/{job_id}/{doc_dir.name}.html"
                jobs[job_id]["stats"] = {
                    "file_count": n_files,
                    "merged": True,
                    "saved_as": Path(jobs[job_id]["result_path"]).name,
                }
                upsert_job(jobs[job_id])
                return

            # Separate multi-file batch mode (n_files >= 2 and not merge)
            batch_dir = _unique_output_dir(
                effective_output_root,
                custom_stem or f"{suggested_stem}_batch",
            )
            batch_dir.mkdir(parents=True, exist_ok=True)

            used_stems: dict[str, int] = {}
            entries: list[dict[str, Any]] = []

            for idx, (src_path, orig_name) in enumerate(file_items):
                if is_cancelled():
                    _mark_cancelled()
                    return

                base_stem = _safe_stem_or_default(
                    Path(orig_name).stem, f"doc_{idx + 1}"
                )
                stem_count = used_stems.get(base_stem, 0) + 1
                used_stems[base_stem] = stem_count
                folder_name = (
                    base_stem if stem_count == 1 else f"{base_stem}_{stem_count}"
                )

                slice_start = int(100 * idx / n_files)
                slice_end = int(100 * (idx + 1) / n_files)
                slice_mid = slice_start + max(1, (slice_end - slice_start) // 2)
                prefix = f"[{idx + 1}/{n_files}] {orig_name}"

                def _item_ext_progress(
                    msg: str,
                    pct: int,
                    _s0: int = slice_start,
                    _s1: int = slice_mid,
                    _pfx: str = prefix,
                ) -> None:
                    span = max(0, _s1 - _s0)
                    scaled = _s0 + int(max(0, min(100, int(pct))) * span / 100)
                    update_progress(f"{_pfx}: {msg}", scaled)

                def _item_trans_progress(
                    msg: str,
                    pct: int,
                    _s0: int = slice_mid,
                    _s1: int = slice_end,
                    _pfx: str = prefix,
                ) -> None:
                    span = max(0, _s1 - _s0)
                    scaled = _s0 + int(max(0, min(100, int(pct))) * span / 100)
                    update_progress(f"{_pfx}: {msg}", min(99, scaled))

                jobs[job_id]["status"] = JobStatus.EXTRACTING
                update_progress(f"{prefix}: Extracting...", slice_start)

                item_ext_kwargs: dict[str, Any] = {
                    "progress_callback": _item_ext_progress,
                    "folder_name": folder_name,
                    "use_ai_ocr": use_ai_ocr,
                    "vision_model": vision_model,
                    "source_lang": source_lang,
                }
                if _supports_kwarg(process_file, "cancel_check"):
                    item_ext_kwargs["cancel_check"] = is_cancelled

                doc_dir = process_file(src_path, batch_dir, **item_ext_kwargs)
                if is_cancelled():
                    _mark_cancelled()
                    return
                if not doc_dir:
                    raise Exception(f"Extraction failed for {orig_name}")

                if use_ai_ocr:
                    _report_ocr_fallbacks(doc_dir, job_id, update_progress)
                if is_cancelled():
                    _mark_cancelled()
                    return

                jobs[job_id]["status"] = JobStatus.TRANSLATING
                update_progress(f"{prefix}: Translating...", slice_mid)

                item_trans_kwargs: dict[str, Any] = {
                    "progress_callback": _item_trans_progress
                }
                if _supports_kwarg(process_folder, "cancel_check"):
                    item_trans_kwargs["cancel_check"] = is_cancelled

                process_folder(doc_dir, lang, model, **item_trans_kwargs)
                if is_cancelled():
                    _mark_cancelled()
                    return

                page_count = 0
                input_json = Path(doc_dir) / "input_data.json"
                if input_json.is_file():
                    try:
                        loaded = _json.loads(input_json.read_text(encoding="utf-8"))
                        if isinstance(loaded, list):
                            page_count = len(loaded)
                    except Exception:
                        page_count = 0

                html_name = f"{Path(doc_dir).name}.html"
                entries.append(
                    {
                        "filename": orig_name,
                        "html_rel_path": f"{Path(doc_dir).name}/{html_name}",
                        "page_count": page_count,
                    }
                )

            if is_cancelled():
                _mark_cancelled()
                return

            write_batch_index_html(batch_dir, entries, lang)
            jobs[job_id]["result_path"] = str(batch_dir)
            update_progress("All done!", 100)
            jobs[job_id]["status"] = JobStatus.COMPLETED
            jobs[job_id]["result_url"] = f"/view/{job_id}/index.html"
            jobs[job_id]["stats"] = {
                "file_count": n_files,
                "merged": False,
                "saved_as": Path(jobs[job_id]["result_path"]).name,
            }
            upsert_job(jobs[job_id])
            logger.info(f"Job {job_id}: Batch translation completed ({n_files} files)")

        except Exception as e:
            if is_cancelled():
                logger.info(f"Job {job_id}: Cancelled during batch execution")
                _mark_cancelled()
                return
            logger.error(f"Job {job_id} Failed: {e}", exc_info=True)
            if job_id in jobs:
                jobs[job_id]["status"] = JobStatus.FAILED
                jobs[job_id]["message"] = f"Error: {str(e)}"
                upsert_job(jobs[job_id])
        finally:
            _cancel_requested.discard(job_id)
            for src_path, _ in file_items:
                _safe_cleanup_upload(src_path)


def run_batch_conversion(
    job_id: str,
    file_items: list[tuple[Path, str]],
    target_size_str: str,
    output_root: Path | None = None,
    output_format: str = "pdf",
    merge: bool = False,
    output_name: str | None = None,
) -> None:
    """Background task to run multi-file separate or merged conversion."""

    def is_cancelled() -> bool:
        return (
            job_id in _cancel_requested
            or jobs.get(job_id, {}).get("status") == JobStatus.CANCELLED
        )

    def _mark_cancelled() -> None:
        _cancel_requested.discard(job_id)
        if job_id in jobs:
            jobs[job_id]["status"] = JobStatus.CANCELLED
            jobs[job_id]["message"] = "Job cancelled"
            upsert_job(jobs[job_id])

    with _JOB_SEMAPHORE:
        try:
            if is_cancelled():
                _mark_cancelled()
                return

            _ensure_runtime_dirs()
            effective_output_root = (
                output_root if output_root is not None else OUTPUT_DIR
            )
            effective_output_root.mkdir(parents=True, exist_ok=True)

            def update_progress(msg: str, percent: int) -> None:
                if is_cancelled():
                    return
                if job_id in jobs:
                    jobs[job_id]["message"] = msg
                    jobs[job_id]["progress"] = percent
                    upsert_job(jobs[job_id])

            jobs[job_id]["status"] = JobStatus.COMPRESSING
            update_progress("Starting conversion...", 10)

            try:
                target_bytes = parse_size(target_size_str)
            except ValueError as e:
                raise Exception(f"Invalid target size: {e}")

            fmt = (
                output_format if output_format.startswith(".") else f".{output_format}"
            )
            orig_names = [orig for _, orig in file_items]
            custom_stem = _clean_custom_output_stem(output_name)
            suggested_stem = suggest_output_stem(orig_names)

            if merge:
                update_progress("Merging and compressing...", 30)
                target_stem = custom_stem if custom_stem else f"{suggested_stem}_merged"
                merged_out = _unique_output_file(
                    effective_output_root, target_stem, fmt
                )
                result = merge_and_compress_files(
                    [str(p) for p, _ in file_items],
                    str(merged_out),
                    target_bytes,
                    cancel_check=is_cancelled,
                )
            elif len(file_items) == 1:
                update_progress("Compressing...", 50)
                input_stem = _safe_stem_or_default(Path(orig_names[0]).stem, "document")
                target_stem = custom_stem if custom_stem else f"{input_stem}_compressed"
                single_out = _unique_output_file(
                    effective_output_root, target_stem, fmt
                )
                result = compress_file(
                    str(file_items[0][0]),
                    str(single_out),
                    target_bytes,
                )
            else:
                bcf_kwargs: dict[str, Any] = {
                    "zip_stem": custom_stem or suggested_stem,
                    "cancel_check": is_cancelled,
                    "progress_cb": update_progress,
                }
                if _supports_kwarg(batch_compress_files, "exact_zip_stem"):
                    bcf_kwargs["exact_zip_stem"] = bool(custom_stem)
                result = batch_compress_files(
                    [(str(p), orig) for p, orig in file_items],
                    str(effective_output_root),
                    fmt,
                    target_bytes,
                    **bcf_kwargs,
                )

            if is_cancelled():
                _mark_cancelled()
                return

            actual_output = Path(result["output_path"])
            update_progress("All done!", 100)
            jobs[job_id]["status"] = JobStatus.COMPLETED
            jobs[job_id]["result_path"] = str(actual_output)
            jobs[job_id]["result_url"] = f"/view_file/{job_id}/{actual_output.name}"
            jobs[job_id]["stats"] = {
                "original": format_size(result["original_size"]),
                "compressed": format_size(result["compressed_size"]),
                "reduction": _format_reduction(
                    int(result["original_size"]), int(result["compressed_size"])
                ),
                "file_count": len(file_items),
                "merged": bool(merge),
                "saved_as": Path(jobs[job_id]["result_path"]).name,
            }
            upsert_job(jobs[job_id])
            logger.info(
                f"Job {job_id}: Batch conversion completed ({len(file_items)} files)"
            )

        except InterruptedError:
            logger.info(f"Job {job_id}: Cancelled during batch conversion")
            _mark_cancelled()
            return
        except Exception as e:
            if is_cancelled():
                logger.info(f"Job {job_id}: Cancelled during batch conversion")
                _mark_cancelled()
                return
            logger.error(f"Job {job_id} Failed: {e}", exc_info=True)
            if job_id in jobs:
                jobs[job_id]["status"] = JobStatus.FAILED
                jobs[job_id]["message"] = f"Error: {str(e)}"
                upsert_job(jobs[job_id])
        finally:
            _cancel_requested.discard(job_id)
            for src_path, _ in file_items:
                _safe_cleanup_upload(src_path)


def run_conversion(
    job_id: str,
    file_path: Path,
    original_filename: str,
    target_size_str: str,
    output_root: Path | None = None,
    output_format: str = "pdf",
    output_name: str | None = None,
):
    """Background task to run file compression/conversion."""

    def is_cancelled() -> bool:
        return (
            job_id in _cancel_requested
            or jobs.get(job_id, {}).get("status") == JobStatus.CANCELLED
        )

    def _mark_cancelled() -> None:
        _cancel_requested.discard(job_id)
        if job_id in jobs:
            jobs[job_id]["status"] = JobStatus.CANCELLED
            jobs[job_id]["message"] = "Job cancelled"
            upsert_job(jobs[job_id])

    with _JOB_SEMAPHORE:  # F4.5
        try:
            if is_cancelled():
                _mark_cancelled()
                return

            _ensure_runtime_dirs()
            effective_output_root = (
                output_root if output_root is not None else OUTPUT_DIR
            )
            effective_output_root.mkdir(parents=True, exist_ok=True)

            def update_progress(msg, percent):
                if is_cancelled():
                    return
                if job_id in jobs:
                    jobs[job_id]["message"] = msg
                    jobs[job_id]["progress"] = percent
                    upsert_job(jobs[job_id])

            jobs[job_id]["status"] = JobStatus.COMPRESSING
            update_progress("Starting conversion...", 10)
            logger.info(f"Job {job_id}: Started conversion for {file_path.name}")

            try:
                target_size = parse_size(target_size_str)
            except ValueError as e:
                raise Exception(f"Invalid target size: {e}")

            input_stem = _safe_stem_or_default(Path(original_filename).stem, "document")
            if not output_format.startswith("."):
                output_format = f".{output_format}"

            custom_stem = _clean_custom_output_stem(output_name)
            target_stem = custom_stem if custom_stem else f"{input_stem}_compressed"
            output_path = _unique_output_file(
                effective_output_root, target_stem, output_format
            )

            update_progress("Compressing...", 50)

            result = compress_file(str(file_path), str(output_path), target_size)

            if is_cancelled():
                _mark_cancelled()
                return

            actual_output = Path(result.get("output_path", str(output_path)))
            update_progress("All done!", 100)
            jobs[job_id]["status"] = JobStatus.COMPLETED
            jobs[job_id]["result_path"] = str(actual_output)
            jobs[job_id]["result_url"] = f"/view_file/{job_id}/{actual_output.name}"

            jobs[job_id]["stats"] = {
                "original": format_size(result["original_size"]),
                "compressed": format_size(result["compressed_size"]),
                "reduction": _format_reduction(
                    int(result["original_size"]), int(result["compressed_size"])
                ),
                "saved_as": Path(jobs[job_id]["result_path"]).name,
            }
            upsert_job(jobs[job_id])
            logger.info(
                f"Job {job_id}: Completed. Reduction: "
                f"{jobs[job_id]['stats']['reduction'] or 'none'}"
            )

        except Exception as e:
            if is_cancelled():
                logger.info(f"Job {job_id}: Cancelled during conversion")
                _mark_cancelled()
                return
            logger.error(f"Job {job_id} Failed: {e}", exc_info=True)
            if job_id in jobs:
                jobs[job_id]["status"] = JobStatus.FAILED
                jobs[job_id]["message"] = f"Error: {str(e)}"
                upsert_job(jobs[job_id])
        finally:
            _cancel_requested.discard(job_id)
            _safe_cleanup_upload(file_path)


# --- Lifecycle Helpers ---


def _desktop_mode_enabled() -> bool:
    """Return whether desktop auto-shutdown mode is enabled."""
    return os.getenv("LOCTRAN_DESKTOP_MODE", "0") == "1"


def _has_active_jobs() -> bool:
    """Return True when at least one job is not terminal."""
    terminal = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
    return any(job.get("status") not in terminal for job in jobs.values())


def _has_active_connections() -> bool:
    """Return True when there are active WebSocket clients."""
    return bool(active_connections)


def request_graceful_shutdown(reason: str) -> None:
    """Request graceful server shutdown without forcing process exit."""
    if SHUTDOWN_EVENT.is_set():
        return
    logger.info("Graceful shutdown requested: %s", reason)
    SHUTDOWN_EVENT.set()
    if _server_instance is not None:
        _server_instance.should_exit = True


def _cancel_pending_shutdown_task() -> None:
    """Cancel the delayed desktop shutdown task if it exists."""
    global _pending_shutdown_task
    if _pending_shutdown_task and not _pending_shutdown_task.done():
        _pending_shutdown_task.cancel()
    _pending_shutdown_task = None


async def _delayed_desktop_shutdown() -> None:
    """F4.1: Shutdown after GRACE_PERIOD if idle and no jobs are running."""
    try:
        await asyncio.sleep(GRACE_PERIOD)
    except asyncio.CancelledError:
        return

    if not _desktop_mode_enabled() or DIALOG_OPEN:
        return

    if _has_active_connections():
        logger.info("Desktop reconnect detected, cancelling shutdown")
        return

    # F4.1: Don't shut down while jobs are still running
    if _has_active_jobs():
        logger.info("Active jobs running; deferring desktop shutdown")
        return

    request_graceful_shutdown("desktop websocket disconnected")


def install_signal_handlers() -> None:
    """Install SIGINT and SIGTERM handlers that trigger graceful shutdown."""
    global _signal_handlers_installed
    if (
        _signal_handlers_installed
        or threading.current_thread() is not threading.main_thread()
    ):
        return

    def _handle_signal(signum, _frame) -> None:
        try:
            signame = signal.Signals(signum).name
        except Exception:
            signame = str(signum)
        request_graceful_shutdown(f"signal {signame}")

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    _signal_handlers_installed = True


def cleanup_old_jobs():
    """Remove old completed/failed/cancelled jobs from memory and SQLite."""
    try:
        deleted = _store_cleanup(JOB_RETENTION_SECONDS)
        terminal = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
        cutoff = time.time() - JOB_RETENTION_SECONDS
        for jid in list(jobs.keys()):
            job = jobs[jid]
            if job.get("status") in terminal and job.get("created_at", 0) < cutoff:
                del jobs[jid]
        if deleted:
            logger.info(f"Cleaned up {deleted} old jobs")
    except Exception as e:
        logger.error(f"Job cleanup failed: {e}")


async def _run_periodic_cleanup() -> None:
    """F4.4: Run job cleanup and stale upload removal every hour."""
    while True:
        await asyncio.sleep(3600)
        cleanup_old_jobs()
        _cleanup_stale_uploads()


def _start_ollama_if_needed() -> None:
    """Start Ollama if not running; skip if OLLAMA_HOST is set (remote)."""
    global _ollama_proc, ollama_was_preexisting

    # F4.15: Use configured translation model for the health check
    startup_model = getattr(SETTINGS, "translation_model", None) or DEFAULT_MODEL

    # F4.12: If a remote host is configured, don't try to start locally
    ollama_host = os.getenv("OLLAMA_HOST", "")

    try:
        is_running = bool(check_ollama_connection(startup_model))
    except Exception:
        is_running = False
    else:
        if not is_running:
            is_running = is_ollama_reachable()

    if is_running:
        ollama_was_preexisting = True
        logger.info("Ollama is already running (pre-existing instance).")
        return

    if ollama_host:
        logger.info("OLLAMA_HOST=%s set; not starting local Ollama.", ollama_host)
        return

    logger.info("Ollama not detected — starting 'ollama serve'...")
    ollama_was_preexisting = False
    from loctran.diagnostics import _find_ollama_binary

    ollama_cmd = _find_ollama_binary() or "ollama"
    try:
        _ollama_proc = subprocess.Popen(
            [ollama_cmd, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        # F4.12: Ollama binary not installed
        logger.warning("'ollama' binary not found — cannot start local Ollama.")
        return

    logger.info("Ollama started (PID %d). Waiting up to 15s...", _ollama_proc.pid)
    import ollama as _ollama_mod

    for _ in range(15):
        time.sleep(1)
        try:
            _ollama_mod.list()
            logger.info("Ollama API is ready.")
            return
        except Exception:
            continue
    logger.error("Ollama failed to initialize within 15 seconds.")


def check_ai_engine():
    """Check Ollama connection in background; update _pull_status (F4.19)."""
    _pull_status["status"] = "checking"
    _pull_status["detail"] = "Connecting to Ollama..."
    _start_ollama_if_needed()

    try:
        import ollama as _ollama_mod

        _ollama_mod.list()
        _pull_status["ollama_ok"] = "true"
    except Exception:
        _pull_status["status"] = "ollama_missing"
        _pull_status["detail"] = "Ollama is not running"
        _pull_status["ollama_ok"] = "false"
        return

    _pull_status["status"] = "ensuring_model"
    _pull_status["detail"] = "Checking models..."
    configured_trans = (
        getattr(SETTINGS, "translation_model", None) or SETTINGS.default_model
    )
    selected_trans = choose_startup_model(
        estimate_system_ram_gb(),
        default_model=configured_trans,
        low_resource_model=SETTINGS.low_resource_model,
    )
    startup_state = ensure_startup_model(
        translation_model=selected_trans,
        ocr_model=SETTINGS.ocr_model,
    )
    if startup_state.get("warning"):
        logger.warning("%s", startup_state["warning"])
    if startup_state.get("pulled_models"):
        for m in startup_state["pulled_models"]:
            logger.info("Pulled startup model: %s", m)

    still_missing = startup_state.get("missing_models", [])
    if still_missing:
        _pull_status["status"] = "models_missing"
        _pull_status["detail"] = f"Missing: {', '.join(still_missing)}"
        _pull_status["missing"] = ",".join(still_missing)
    else:
        _pull_status["status"] = "ready"
        _pull_status["detail"] = "All models ready"

    _pull_status["model"] = startup_state.get("selected_model", "")


def _stop_ollama() -> None:
    """Gracefully terminate Ollama only if *this* process started it.

    SAFETY: If Ollama was already running before loctran launched we leave it
    completely untouched — no pkill, no terminate.
    """
    global _ollama_proc

    if ollama_was_preexisting:
        logger.info("Ollama was pre-existing; skipping termination.")
        return

    if _ollama_proc and _ollama_proc.poll() is None:
        logger.info(f"Terminating Ollama (PID {_ollama_proc.pid})...")
        _ollama_proc.terminate()
        try:
            _ollama_proc.wait(timeout=5)
            logger.info("Ollama terminated gracefully.")
        except subprocess.TimeoutExpired:
            logger.warning("Ollama did not stop in time; force-killing.")
            _ollama_proc.kill()
        _ollama_proc = None
    else:
        logger.debug("No Ollama process to terminate.")


# --- FastAPI App ---


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Server starting up...")

    _ensure_runtime_dirs()
    init_db()

    # F4.2: Mark non-terminal jobs from previous run as FAILED (zombie recovery)
    _terminal = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
    for j in list_active_jobs():
        if j.get("status") not in _terminal:
            j["status"] = JobStatus.FAILED
            j["message"] = "Server restarted; job aborted"
            upsert_job(j)
        jobs[j["id"]] = j

    # F4.14: Remove stale uploads from previous runs
    _cleanup_stale_uploads()

    if _desktop_mode_enabled():
        logger.info("Desktop mode enabled: websocket auto-shutdown is active")
    else:
        logger.info("Desktop mode disabled: websocket auto-shutdown is inactive")

    t_ai = threading.Thread(target=check_ai_engine, daemon=True)
    t_ai.start()

    # F4.4: Schedule periodic cleanup
    cleanup_task = asyncio.create_task(_run_periodic_cleanup())

    yield

    # Shutdown
    logger.info("Server shutting down...")
    cleanup_task.cancel()
    with suppress(asyncio.CancelledError):
        await cleanup_task
    _cancel_pending_shutdown_task()
    for websocket in list(active_connections):
        with suppress(Exception):
            await websocket.close(code=1001, reason="Server shutting down")
    active_connections.clear()
    _stop_ollama()
    SHUTDOWN_EVENT.set()


app = FastAPI(title="Loctran", version=_LOCTRAN_VERSION, lifespan=lifespan)

# F4.18: CORS origins built from configured port (not hardcoded 8000)
_cors_port = SETTINGS.port
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        f"http://localhost:{_cors_port}",
        f"http://127.0.0.1:{_cors_port}",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_STATE_CHANGING_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


@app.middleware("http")
async def enforce_same_origin(request: Request, call_next):
    """Reject cross-origin and cross-site state-changing or dialog requests."""
    if (
        request.method in _STATE_CHANGING_METHODS
        or request.url.path == "/choose_folder"
    ):
        origin = request.headers.get("origin")
        if origin is not None:
            origin_host = (urlparse(origin).hostname or "").lower()
            req_host = (request.url.hostname or "").lower()
            same_host = bool(origin_host) and origin_host == req_host
            same_loopback = origin_host in _LOOPBACK_HOSTS and req_host in (
                _LOOPBACK_HOSTS | {"testserver"}
            )
            if not (same_host or same_loopback):
                return JSONResponse(
                    {"detail": "Cross-origin request denied"}, status_code=403
                )

        sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
        if sec_fetch_site == "cross-site":
            return JSONResponse(
                {"detail": "Cross-site request denied"}, status_code=403
            )

    return await call_next(request)


# Security Headers & Content Security Policy
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    script_src = (
        "script-src 'self' 'unsafe-inline'; "
        if request.url.path.startswith("/view/")
        else "script-src 'self'; "
    )
    # F5.8: removed Google Fonts hosts (fonts are now system/bundled)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "img-src 'self' data:; "
        "style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; "
        f"{script_src}"
        "connect-src 'self' ws: wss:;"
    )
    # Force browsers to revalidate (ETag / Last-Modified) the UI shell and its
    # script/stylesheet so a stale cached app.js never runs against a newer
    # index.html after an upgrade.
    if request.url.path in _REVALIDATE_ASSET_PATHS:
        response.headers["Cache-Control"] = "no-cache"
    return response


_REVALIDATE_ASSET_PATHS: frozenset[str] = frozenset(
    {"/", "/index.html", "/app.js", "/style.css", "/manifest.json"}
)


# Constants
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

# --- Endpoints ---


@app.get("/health")
def health_check():
    return {"status": "ok", "jobs": len(jobs)}


@app.get("/api/startup-info")
def get_startup_info():
    """Return the hardware-aware model recommendation for the frontend."""
    ram_gb = estimate_system_ram_gb()
    recommended_model = choose_startup_model(
        ram_gb,
        default_model=SETTINGS.default_model,
        low_resource_model=SETTINGS.low_resource_model,
    )
    return {
        "recommended_model": recommended_model,
        "ram_gb": ram_gb,
        "large_model_warning": should_warn_large_model(SETTINGS.default_model, ram_gb),
        "ollama_status": _pull_status,  # F4.19
    }


@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """Upload a PDF or Image file."""
    if not file.filename:
        raise HTTPException(400, "No filename provided")

    # F4.6: Sanitize before any path use
    safe_name = _sanitize_filename(file.filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in [".pdf", ".jpg", ".jpeg", ".png", ".txt"]:
        raise HTTPException(400, "Invalid file type. Only PDF, JPG, PNG, TXT allowed.")

    _ensure_runtime_dirs()
    file_id = str(uuid.uuid4())
    file_path = UPLOAD_DIR / f"{file_id}_{safe_name}"

    try:
        size = 0
        oversized = False
        with open(file_path, "wb") as buffer:
            while content := await file.read(1024 * 1024):  # 1MB chunks
                size += len(content)
                if size > MAX_FILE_SIZE:
                    oversized = True
                    break
                buffer.write(content)

        if oversized:
            file_path.unlink(missing_ok=True)
            raise HTTPException(
                413, f"File too large (Max {MAX_FILE_SIZE / 1024 / 1024}MB)"
            )

        return {"filename": file.filename, "saved_path": str(file_path), "id": file_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Upload failed: {e}")
        raise HTTPException(500, "File upload failed")


@app.get("/choose_folder")
def choose_folder(prompt: str = "Choose where to save"):
    """Opens a native folder picker dialog (cross-platform)."""
    # F4.8: Fixed server-side prompt prevents AppleScript/shell injection
    _SAFE_PROMPT = "Choose output folder"
    global DIALOG_OPEN
    DIALOG_OPEN = True
    try:
        if sys.platform == "darwin":
            script = f'POSIX path of (choose folder with prompt "{_SAFE_PROMPT}")'
            result = (
                subprocess.check_output(["osascript", "-e", script]).decode().strip()
            )
            return (
                {"path": result.rstrip("/")}
                if result
                else {"error": "No folder selected"}
            )

        elif sys.platform == "win32":
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                f'$f.Description = "{_SAFE_PROMPT}"; '
                'if ($f.ShowDialog() -eq "OK") { $f.SelectedPath } else { exit 1 }'
            )
            result = (
                subprocess.check_output(["powershell", "-Command", ps_script])
                .decode()
                .strip()
            )
            return {"path": result} if result else {"error": "No folder selected"}

        else:
            try:
                result = (
                    subprocess.check_output(
                        [
                            "zenity",
                            "--file-selection",
                            "--directory",
                            f"--title={_SAFE_PROMPT}",
                        ]
                    )
                    .decode()
                    .strip()
                )
                return {"path": result} if result else {"error": "No folder selected"}
            except FileNotFoundError:
                try:
                    result = (
                        subprocess.check_output(
                            [
                                "kdialog",
                                "--getexistingdirectory",
                                ".",
                                "--title",
                                _SAFE_PROMPT,
                            ]
                        )
                        .decode()
                        .strip()
                    )
                    return (
                        {"path": result} if result else {"error": "No folder selected"}
                    )
                except FileNotFoundError:
                    return {"error": "No dialog tool found (install zenity or kdialog)"}

    except subprocess.CalledProcessError:
        return {"error": "Selection cancelled"}
    except Exception as e:
        logger.error(f"Folder selection error: {e}")
        return {"error": f"Selection error: {e}"}
    finally:
        DIALOG_OPEN = False


def _validate_source_file(saved_path: str) -> Path:
    """Ensure saved_path is an existing file inside UPLOAD_DIR."""
    src = Path(saved_path)
    if not src.is_file():
        raise HTTPException(400, "Source file not found")
    if not src.resolve().is_relative_to(UPLOAD_DIR.resolve()):
        raise HTTPException(
            403, "Source file must be inside the server upload directory"
        )
    return src


def _resolve_output_root(output_path: Optional[str], default_subdir: str) -> Path:
    """Validate user-supplied output_path or return default output directory."""
    if output_path is not None and output_path != "":
        try:
            resolved = Path(output_path).expanduser().resolve()
        except Exception:
            raise HTTPException(400, "Invalid output directory")
        if (
            not resolved.exists()
            or not resolved.is_dir()
            or resolved == Path(resolved.anchor)
        ):
            raise HTTPException(400, "Invalid output directory")
        return resolved
    output_root = Path.home() / "Documents" / default_subdir
    output_root.mkdir(parents=True, exist_ok=True)
    return output_root


class BatchFileItem(BaseModel):
    filename: str
    saved_path: str


class BatchProcessRequest(BaseModel):
    files: list[BatchFileItem]
    lang: str
    model: str
    output_path: Optional[str] = None
    use_ai_ocr: bool = False
    vision_model: str = "glm-ocr:latest"
    source_lang: str = "auto"
    merge: bool = False
    output_name: Optional[str] = Field(default=None, max_length=120)


class BatchConvertRequest(BaseModel):
    files: list[BatchFileItem]
    target_size: str
    output_format: str
    output_path: Optional[str] = None
    merge: bool = False
    output_name: Optional[str] = Field(default=None, max_length=120)


def _validate_translation_models(model: str, vision_model: str) -> None:
    """Validate vision OCR model and log translation/memory advisories."""
    vision_name_lower = vision_model.lower()
    _vision_ok = any(kw in vision_name_lower for kw in _VISION_KEYWORDS)
    if not _vision_ok:
        import ollama as _ollama

        try:
            info = _ollama.show(vision_model)
            info_str = str(info).lower()
            _vision_ok = any(kw in info_str for kw in _VISION_KEYWORDS)
        except Exception:
            pass
    if not _vision_ok:
        raise HTTPException(
            status_code=400,
            detail=(
                "OCR engine must be a vision model. Please select a valid vision model."
            ),
        )

    # F4.11: Translation model keyword mismatch is a warning, not a hard block
    if not any(kw in model.lower() for kw in _TRANSLATE_KEYWORDS):
        logger.warning(
            "Model %r does not match known translation keywords — proceeding anyway",
            model,
        )

    ram_gb = estimate_system_ram_gb()
    if should_warn_large_model(model, ram_gb):
        logger.warning(
            "Model %s may be too large for %.1f GiB RAM. "
            "A <4B model is recommended for low-memory machines.",
            model,
            ram_gb,
        )


@app.post("/process")
def start_process(
    filename: str,
    saved_path: str,
    lang: str,
    model: str,
    background_tasks: BackgroundTasks,
    output_path: Optional[str] = None,
    use_ai_ocr: bool = False,
    vision_model: str = "glm-ocr:latest",
    source_lang: str = "auto",  # F5.9
    output_name: Annotated[Optional[str], Query(max_length=120)] = None,
):
    """Start the translation pipeline."""
    job_id = str(uuid.uuid4())

    # --- File validation ---
    src_path = _validate_source_file(saved_path)

    # Vision & translation model validation
    _validate_translation_models(model, vision_model)

    # --- Determine Output Root ---
    output_root = _resolve_output_root(output_path, "Loctran_Translations")

    msg = f"Queued (Saving to {output_root})"

    jobs[job_id] = {
        "id": job_id,
        "job_type": "translate",
        "filename": filename,
        "status": JobStatus.QUEUED,
        "progress": 0,
        "message": msg,
        "result_url": None,
        "result_path": None,
        "created_at": time.time(),
    }
    upsert_job(jobs[job_id])  # F4.3: persist at creation

    background_tasks.add_task(
        run_pipeline,
        job_id,
        src_path,
        lang,
        model,
        filename,
        output_root,
        use_ai_ocr,
        vision_model,
        source_lang,  # F5.9
        output_name,
    )

    logger.info(f"Queued translation job {job_id} for {filename}")
    return {"job_id": job_id}


@app.post("/process/batch")
def start_batch_process(
    req: BatchProcessRequest,
    background_tasks: BackgroundTasks,
):
    """Start a multi-file separate or merged translation job."""
    if not req.files:
        raise HTTPException(400, "At least one file is required")
    if len(req.files) > 50:
        raise HTTPException(400, "Maximum 50 files per batch")

    validated_items: list[tuple[Path, str]] = [
        (_validate_source_file(item.saved_path), item.filename) for item in req.files
    ]
    _validate_translation_models(req.model, req.vision_model)
    output_root = _resolve_output_root(req.output_path, "Loctran_Translations")

    job_id = str(uuid.uuid4())
    display_name = (
        req.files[0].filename if len(req.files) == 1 else f"{len(req.files)} files"
    )
    msg = f"Queued (Saving to {output_root})"

    jobs[job_id] = {
        "id": job_id,
        "job_type": "translate",
        "filename": display_name,
        "status": JobStatus.QUEUED,
        "progress": 0,
        "message": msg,
        "result_url": None,
        "result_path": None,
        "created_at": time.time(),
    }
    upsert_job(jobs[job_id])

    background_tasks.add_task(
        run_batch_pipeline,
        job_id,
        validated_items,
        req.lang,
        req.model,
        output_root,
        req.use_ai_ocr,
        req.vision_model,
        req.source_lang,
        req.merge,
        req.output_name,
    )

    logger.info(
        f"Queued batch translation job {job_id} ({len(req.files)} files, merge={req.merge})"
    )
    return {"job_id": job_id}


@app.post("/convert")
def start_conversion(
    filename: str,
    saved_path: str,
    target_size: str,
    output_format: str,
    background_tasks: BackgroundTasks,
    output_path: Optional[str] = None,
    output_name: Annotated[Optional[str], Query(max_length=120)] = None,
):
    """Start the conversion/compression job."""
    job_id = str(uuid.uuid4())

    # Validation
    src_path = _validate_source_file(saved_path)

    # Determine Output Root
    output_root = _resolve_output_root(output_path, "Loctran_Conversions")

    msg = f"Queued (Saving to {output_root})"

    jobs[job_id] = {
        "id": job_id,
        "job_type": "convert",
        "filename": filename,
        "status": JobStatus.QUEUED,
        "progress": 0,
        "message": msg,
        "result_url": None,
        "result_path": None,
        "created_at": time.time(),
    }
    upsert_job(jobs[job_id])  # F4.3: persist at creation

    background_tasks.add_task(
        run_conversion,
        job_id,
        src_path,
        filename,
        target_size,
        output_root,
        output_format,
        output_name,
    )

    logger.info(f"Queued conversion job {job_id} for {filename}")
    return {"job_id": job_id}


@app.post("/convert/batch")
def start_batch_conversion(
    req: BatchConvertRequest,
    background_tasks: BackgroundTasks,
):
    """Start a multi-file separate or merged conversion job."""
    if not req.files:
        raise HTTPException(400, "At least one file is required")
    if len(req.files) > 50:
        raise HTTPException(400, "Maximum 50 files per batch")

    validated_items: list[tuple[Path, str]] = []
    for item in req.files:
        src_path = _validate_source_file(item.saved_path)
        if (
            Path(item.filename).suffix.lower() == ".txt"
            or src_path.suffix.lower() == ".txt"
        ):
            raise HTTPException(
                400, "Text (.txt) files cannot be converted in Converter"
            )
        validated_items.append((src_path, item.filename))

    output_root = _resolve_output_root(req.output_path, "Loctran_Conversions")

    job_id = str(uuid.uuid4())
    display_name = (
        req.files[0].filename if len(req.files) == 1 else f"{len(req.files)} files"
    )
    msg = f"Queued (Saving to {output_root})"

    jobs[job_id] = {
        "id": job_id,
        "job_type": "convert",
        "filename": display_name,
        "status": JobStatus.QUEUED,
        "progress": 0,
        "message": msg,
        "result_url": None,
        "result_path": None,
        "created_at": time.time(),
    }
    upsert_job(jobs[job_id])

    background_tasks.add_task(
        run_batch_conversion,
        job_id,
        validated_items,
        req.target_size,
        output_root,
        req.output_format,
        req.merge,
        req.output_name,
    )

    logger.info(
        f"Queued batch conversion job {job_id} ({len(req.files)} files, merge={req.merge})"
    )
    return {"job_id": job_id}


@app.get("/status/{job_id}")
def get_status(job_id: str):
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return jobs[job_id]


@app.post("/cancel/{job_id}")
def cancel_job(job_id: str):
    """F4.5: Request cancellation of a queued or running job."""
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    status = jobs[job_id].get("status")
    _terminal = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
    if status in _terminal:
        return {"status": "already_terminal", "job_status": status}
    _cancel_requested.add(job_id)
    jobs[job_id]["status"] = JobStatus.CANCELLED
    jobs[job_id]["message"] = "Cancellation requested"
    upsert_job(jobs[job_id])
    return {"status": "cancel_requested", "job_id": job_id}


@app.get("/models")
def get_models():
    """List available Ollama models (legacy, filtered)."""
    try:
        all_models = list_models()
        translation_models = [
            m
            for m in all_models
            if "ocr" not in m.lower() and "vision" not in m.lower()
        ]
        return {"models": translation_models}
    except Exception as e:
        logger.error(f"Failed to list models: {e}")
        return {"models": []}


@app.get("/api/models")
def get_all_models(role: Optional[str] = None):
    """Return locally available Ollama models, optionally filtered by role.

    role=vision      → only vision/OCR models
    role=translation → exclude vision models (F5.5)
    """
    import ollama as _ollama

    try:
        result = _ollama.list()
        models = result.models if hasattr(result, "models") else list(result)
        all_names: list[str] = [
            str(getattr(m, "model", "")) for m in models if getattr(m, "model", None)
        ]
        if role == "vision":
            names = [
                n for n in all_names if any(kw in n.lower() for kw in _VISION_KEYWORDS)
            ]
        elif role == "translation":
            names = [
                n
                for n in all_names
                if not any(kw in n.lower() for kw in _VISION_KEYWORDS)
            ]
        else:
            names = all_names
        return {"models": [{"name": n} for n in names]}
    except Exception as e:
        logger.error(f"Failed to list Ollama models: {e}")
        return {"models": []}


@app.get("/api/model-catalog")
def get_model_catalog() -> dict[str, Any]:
    """Return curated local AI model presets, hardware RAM, and engine status."""
    from loctran.setup_deps import check_ollama, check_tesseract

    ram_gb = round(estimate_system_ram_gb(), 1)
    tess = check_tesseract()
    oll = check_ollama()
    ollama_running = bool(oll.get("running"))
    installed_models = list_local_models() if ollama_running else []
    installed_norm = {normalize_model_tag(m) for m in installed_models}

    preset_defs: list[dict[str, Any]] = [
        {
            "name": "translategemma:4b",
            "model": "translategemma:4b",
            "role": "translation",
            "size_label": "~3.3 GB",
            "min_ram_gb": 6,
            "recommended": bool(ram_gb < 16.0),
            "description": "Fast, accurate local translation across 100+ languages",
        },
        {
            "name": "translategemma:12b",
            "model": "translategemma:12b",
            "role": "translation",
            "size_label": "~8.1 GB",
            "min_ram_gb": 14,
            "recommended": bool(ram_gb >= 16.0),
            "description": "Higher-accuracy translation for 16 GB+ RAM machines",
        },
        {
            "name": "glm-ocr:latest",
            "model": "glm-ocr:latest",
            "role": "vision",
            "size_label": "~2.2 GB",
            "min_ram_gb": 4,
            "recommended": True,
            "description": "Vision OCR for complex scans, dense tables, and low contrast",
        },
    ]

    presets = [
        {
            **item,
            "installed": normalize_model_tag(str(item["name"])) in installed_norm,
        }
        for item in preset_defs
    ]

    return {
        "ram_gb": ram_gb,
        "ollama_running": ollama_running,
        "tesseract_installed": bool(tess.get("installed")),
        "tesseract_langs": list(tess.get("langs", [])),
        "presets": presets,
        "installed_models": installed_models,
    }


@app.get("/api/ollama-status")
def get_ollama_status():
    """Return granular Ollama + model readiness for the UI banner."""
    return dict(_pull_status)


@app.post("/api/pull-model")
async def pull_model_endpoint(request: Request):
    """Pull a model from Ollama on demand (triggered by the UI)."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON body")

    model_name = body.get("model", "").strip()
    if not model_name:
        raise HTTPException(400, "Missing 'model' field")
    if not re.match(r"^[\w.:/\-]+$", model_name):
        raise HTTPException(400, "Invalid model name")

    if model_name in _model_pull_status:
        st = _model_pull_status[model_name].get("status")
        if st == "pulling":
            return _model_pull_status[model_name]

    _model_pull_status[model_name] = {
        "status": "pulling",
        "model": model_name,
        "percent": 0,
        "completed": 0,
        "total": 0,
        "detail": f"Pulling {model_name}...",
    }

    def _on_pull_progress(info: dict[str, Any]) -> None:
        prev = _model_pull_status.get(model_name, {})
        pct = int(info.get("percent", prev.get("percent", 0)) or 0)
        comp = int(info.get("completed", prev.get("completed", 0)) or 0)
        tot = int(info.get("total", prev.get("total", 0)) or 0)
        _model_pull_status[model_name] = {
            "status": "pulling",
            "model": model_name,
            "percent": max(0, min(100, pct)),
            "completed": comp,
            "total": tot,
            "detail": str(info.get("detail") or f"Pulling {model_name}..."),
        }

    def _do_pull():
        try:
            from loctran.model_policy import pull_model

            if _supports_kwarg(pull_model, "progress_callback"):
                ok = pull_model(model_name, progress_callback=_on_pull_progress)
            else:
                ok = pull_model(model_name)
            if ok:
                prev_tot = int(
                    _model_pull_status.get(model_name, {}).get("total", 0) or 0
                )
                _model_pull_status[model_name] = {
                    "status": "done",
                    "model": model_name,
                    "percent": 100,
                    "completed": prev_tot,
                    "total": prev_tot,
                    "detail": f"{model_name} ready",
                }
                missing = _pull_status.get("missing", "")
                norm_target = normalize_model_tag(model_name)
                remaining = [
                    m
                    for m in missing.split(",")
                    if m and normalize_model_tag(m) != norm_target
                ]
                if remaining:
                    _pull_status["missing"] = ",".join(remaining)
                    _pull_status["detail"] = f"Missing: {', '.join(remaining)}"
                else:
                    _pull_status.pop("missing", None)
                    _pull_status["status"] = "ready"
                    _pull_status["detail"] = "All models ready"
            else:
                _model_pull_status[model_name] = {
                    "status": "failed",
                    "model": model_name,
                    "percent": 0,
                    "detail": f"Failed to pull {model_name}",
                }
        except Exception as exc:
            _model_pull_status[model_name] = {
                "status": "failed",
                "model": model_name,
                "percent": 0,
                "detail": str(exc),
            }

    threading.Thread(target=_do_pull, daemon=True, name=f"pull-{model_name}").start()
    return _model_pull_status[model_name]


@app.get("/api/pull-status/{model_name:path}")
def get_pull_status(model_name: str):
    """Poll the pull status for a specific model."""
    if model_name in _model_pull_status:
        return _model_pull_status[model_name]
    return {"status": "unknown", "model": model_name}


# --- First-Run Setup ---

_setup_progress: dict[str, Any] = {
    "running": False,
    "step": "",
    "percent": 0,
    "done": False,
    "result": None,
}


@app.get("/api/system-check")
def system_check():
    """Return full dependency status for the first-run setup wizard."""
    from loctran.setup_deps import check_all

    return check_all()


@app.post("/api/setup/install")
async def setup_install(request: Request):
    """Kick off dependency installation in a background thread."""
    from loctran.setup_deps import (
        install_all,
        install_ollama,
        install_tesseract,
        install_tesseract_langs,
        pull_models,
    )

    if _setup_progress["running"]:
        return {"error": "Setup already in progress"}

    try:
        body = await request.json()
    except Exception:
        body = {}
    component = body.get("component", "all")

    def _progress(msg: str, pct: int) -> None:
        _setup_progress["step"] = msg
        if pct >= 0:
            _setup_progress["percent"] = pct

    def _run() -> None:
        _setup_progress["running"] = True
        _setup_progress["done"] = False
        _setup_progress["result"] = None
        _setup_progress["step"] = ""
        _setup_progress["percent"] = 0

        installers = {
            "all": install_all,
            "tesseract": install_tesseract,
            "tesseract-langs": install_tesseract_langs,
            "ollama": install_ollama,
            "models": pull_models,
        }
        fn = installers.get(component, install_all)
        result = fn(_progress)

        _setup_progress["result"] = result
        _setup_progress["done"] = True
        _setup_progress["running"] = False
        _setup_progress["percent"] = 100

        if result.get("success") and component in ("all", "models"):
            _pull_status["status"] = "ready"
            _pull_status["detail"] = "All models ready"
            _pull_status.pop("missing", None)
        elif result.get("success") and component == "ollama":
            check_ai_engine()

    threading.Thread(target=_run, daemon=True, name="setup-install").start()
    return {"started": True, "component": component}


@app.get("/api/setup/progress")
def setup_progress_endpoint():
    """Poll setup installation progress."""
    return dict(_setup_progress)


# --- Secure File Serving ---


@app.get("/view/{job_id}/{relative_path:path}")
def view_result_file(job_id: str, relative_path: str):
    """Securely serve files from a job's output directory."""
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")

    if jobs[job_id].get("job_type") == "convert":
        raise HTTPException(403, "Access denied")

    result_path_str = jobs[job_id].get("result_path")
    if not result_path_str:
        raise HTTPException(404, "Result path not found")

    base_dir = Path(result_path_str).resolve()
    if not base_dir.is_dir():
        raise HTTPException(403, "Access denied")

    try:
        file_path = (base_dir / relative_path).resolve()
    except Exception:
        raise HTTPException(400, "Invalid path")

    # F4.7: Use relative_to() — robust against case-folding startswith bypasses
    try:
        file_path.relative_to(base_dir)
    except ValueError:
        logger.warning(f"Access denied: {file_path} is outside {base_dir}")
        raise HTTPException(403, "Access denied")

    if file_path.exists() and file_path.is_file():
        return FileResponse(file_path)

    raise HTTPException(404, "File not found")


@app.get("/view_file/{job_id}/{filename}")
def view_result_single_file(job_id: str, filename: str):
    """Securely serve a single result file."""
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")

    result_path_str = jobs[job_id].get("result_path")
    if not result_path_str:
        raise HTTPException(404, "Result path not found")

    file_path = Path(result_path_str)

    if file_path.name != filename:
        raise HTTPException(403, "Access denied")

    if file_path.exists() and file_path.is_file():
        return FileResponse(file_path)

    raise HTTPException(404, "File not found")


@app.post("/open_output_folder/{job_id}")
def open_output_folder(job_id: str):
    """Opens the result folder/file in native file explorer."""
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")

    path_str = jobs[job_id].get("result_path")
    if not path_str:
        raise HTTPException(404, "Result path not available")

    path = Path(path_str)

    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", str(path)])
        elif sys.platform == "win32":
            # F4.10: correct Windows explorer syntax for selecting a file/folder
            subprocess.run(["explorer", f"/select,{path}"])
        else:
            folder = path.parent if path.is_file() else path
            subprocess.run(["xdg-open", str(folder)])
        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Failed to open folder: {e}")
        return {"error": str(e)}


@app.websocket("/ws_heartbeat")
async def websocket_heartbeat(websocket: WebSocket):
    global _pending_shutdown_task
    await websocket.accept()
    active_connections.add(websocket)
    _cancel_pending_shutdown_task()
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        active_connections.discard(websocket)
        if (
            _desktop_mode_enabled()
            and not DIALOG_OPEN
            and not _has_active_connections()
        ):
            _pending_shutdown_task = asyncio.create_task(_delayed_desktop_shutdown())


def build_server(host: str = "127.0.0.1", port: int = 8000) -> uvicorn.Server:
    """Build and register a Uvicorn server instance for controlled shutdown."""
    global _server_instance
    log_config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    log_config["formatters"]["access"]["fmt"] = (
        "%(asctime)s - %(levelname)s - %(message)s"
    )

    config = uvicorn.Config(
        app,
        host=host,
        port=port,
        log_config=log_config,
        timeout_graceful_shutdown=5,
    )
    _server_instance = uvicorn.Server(config)
    return _server_instance


@app.get("/favicon.ico", include_in_schema=False)
def get_favicon() -> FileResponse:
    """Serve app icon at /favicon.ico so standalone reports never log 404."""
    static_dir = Path(__file__).parent / "static"
    png_icon = static_dir / "logo.png"
    if png_icon.is_file():
        return FileResponse(png_icon, media_type="image/png")
    svg_icon = static_dir / "logo-mark.svg"
    if svg_icon.is_file():
        return FileResponse(svg_icon, media_type="image/svg+xml")
    raise HTTPException(404, "Favicon not found")


# Mount static files
app.mount(
    "/",
    StaticFiles(directory=Path(__file__).parent / "static", html=True),
    name="static",
)

if __name__ == "__main__":
    if "--desktop-mode" in sys.argv:
        os.environ["LOCTRAN_DESKTOP_MODE"] = "1"
    install_signal_handlers()
    server = build_server(host="127.0.0.1", port=SETTINGS.port)
    server.run()
