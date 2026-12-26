from __future__ import annotations

import inspect
import os
import re
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import click

from loctran import __version__

DEFAULT_MODEL = "translategemma:4b"
DEFAULT_LANG = "English"
BATCH_SIZE = 5

# Lazy-imported callables kept as module attributes so unit tests patching
# ``loctran.cli.process_file`` (etc.) continue to work without importing heavy
# libraries (PIL, pypdfium2, pydantic, langdetect) at CLI startup.
process_file: Any = None
process_files_merged: Any = None
process_folder: Any = None
run_doctor: Any = None
load_settings: Any = None
write_defaults: Any = None
compress_file: Any = None
batch_compress_files: Any = None
merge_and_compress_files: Any = None


def _resolve_write_defaults() -> Any:
    if write_defaults is not None:
        return write_defaults
    from loctran.config import write_defaults as _wd

    return _wd


def _resolve_load_settings() -> Any:
    if load_settings is not None:
        return load_settings
    from loctran.config import load_settings as _ls

    return _ls


def _resolve_process_file() -> Any:
    if process_file is not None:
        return process_file
    from loctran.extraction import process_file as _pf

    return _pf


def _resolve_process_files_merged() -> Any:
    if process_files_merged is not None:
        return process_files_merged
    from loctran.extraction import process_files_merged as _pfm

    return _pfm


def _resolve_process_folder() -> Any:
    if process_folder is not None:
        return process_folder
    from loctran.translate import process_folder as _pfold

    return _pfold


def _resolve_run_doctor() -> Any:
    if run_doctor is not None:
        return run_doctor
    from loctran.diagnostics import run_doctor as _rd

    return _rd


def _resolve_compress_file() -> Any:
    if compress_file is not None:
        return compress_file
    from loctran.server.compress import compress_file as _cf

    return _cf


def _resolve_batch_compress_files() -> Any:
    if batch_compress_files is not None:
        return batch_compress_files
    from loctran.server.compress import batch_compress_files as _bcf

    return _bcf


def _resolve_merge_and_compress_files() -> Any:
    if merge_and_compress_files is not None:
        return merge_and_compress_files
    from loctran.server.compress import merge_and_compress_files as _mcf

    return _mcf


def _wait_for_server(url: str, retries: int = 40, delay: float = 0.25) -> bool:
    """Wait for health endpoint to respond before opening the browser."""
    health_url = f"{url}/health"
    for _ in range(retries):
        try:
            with urllib.request.urlopen(health_url, timeout=0.5):
                return True
        except (urllib.error.URLError, TimeoutError):
            time.sleep(delay)
    return False


_SUPPORTED_INPUT_EXTS: tuple[str, ...] = (".pdf", ".jpg", ".jpeg", ".png", ".txt")
_SUPPORTED_CONVERT_EXTS: tuple[str, ...] = (".pdf", ".jpg", ".jpeg", ".png")
_UNSAFE_STEM_RE = re.compile(r"[^a-zA-Z0-9._\-]")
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
    trimmed = raw_stem.strip()
    if not trimmed:
        return default
    cleaned = _UNSAFE_STEM_RE.sub("_", Path(trimmed).name).strip("._")
    return cleaned or default


def _suggest_output_stem(filenames: Sequence[str]) -> str:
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
    cleaned = _UNSAFE_STEM_RE.sub("_", base).strip("._")
    return cleaned or None


def _unique_output_file(directory: Path, stem: str, ext: str) -> Path:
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
    safe_stem = _safe_stem_or_default(stem, "document")
    candidate = directory / safe_stem
    k = 2
    while candidate.exists() and (not candidate.is_dir() or any(candidate.iterdir())):
        candidate = directory / f"{safe_stem}_{k}"
        k += 1
    return candidate


def _callable_accepts_kwarg(fn: Any, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    return name in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    )


def _run_translate(
    input_path: str | Sequence[str],
    lang: str,
    model: str,
    vision_model: str,
    output: str | None,
    batch_size: int,
    extract_only: bool,
    force_ocr: bool,
    use_ai_ocr: bool,
    source_lang: str = "auto",
    merge: bool = False,
    output_name: str | None = None,
) -> int:
    """Run extraction and optional translation for one or more files or folders."""
    if isinstance(input_path, (str, Path)):
        raw_inputs = [Path(input_path).resolve()]
    else:
        raw_inputs = [Path(p).resolve() for p in input_path]

    if not raw_inputs:
        click.secho("At least one input path is required.", fg="red")
        return 1

    first_input = raw_inputs[0]
    if output:
        output_dir = Path(output).resolve()
    elif first_input.is_file():
        output_dir = first_input.parent / "outputs"
    else:
        output_dir = first_input / "outputs"

    targets: list[Path] = []
    for resolved_input in raw_inputs:
        if resolved_input.is_dir():
            dir_targets = sorted(
                p
                for p in resolved_input.iterdir()
                if p.is_file() and p.suffix.lower() in _SUPPORTED_INPUT_EXTS
            )
            targets.extend(dir_targets)
        else:
            targets.append(resolved_input)

    if not targets:
        click.secho(
            f"No supported files ({', '.join(_SUPPORTED_INPUT_EXTS)}) "
            f"found in {first_input}.",
            fg="red",
        )
        return 1

    custom_stem = _clean_custom_output_stem(output_name)
    orig_names = [t.name for t in targets]

    if merge:
        pfm_fn = _resolve_process_files_merged()
        pfold_fn = _resolve_process_folder() if not extract_only else None
        merged_name = custom_stem or f"{_suggest_output_stem(orig_names)}_merged"
        doc_dir = pfm_fn(
            targets,
            output_dir,
            merged_name=merged_name,
            force_ocr=force_ocr,
            use_ai_ocr=use_ai_ocr,
            vision_model=vision_model,
            source_lang=source_lang,
        )
        if not doc_dir:
            click.secho("Merged extraction failed. Aborting pipeline.", fg="red")
            return 1

        if not extract_only and pfold_fn is not None:
            pfold_fn(doc_dir, lang, model, batch_size=batch_size)

        click.secho("Pipeline complete.", fg="green")
        return 0

    pf_fn = _resolve_process_file()
    pfold_fn = _resolve_process_folder() if not extract_only else None

    target_output_dir = output_dir
    if custom_stem and len(targets) >= 2:
        target_output_dir = _unique_output_dir(output_dir, custom_stem)
        target_output_dir.mkdir(parents=True, exist_ok=True)

    failed = 0
    for target in targets:
        pf_kwargs: dict[str, Any] = {
            "force_ocr": force_ocr,
            "use_ai_ocr": use_ai_ocr,
            "vision_model": vision_model,
            "source_lang": source_lang,
        }
        if custom_stem and len(targets) == 1:
            pf_kwargs["folder_name"] = custom_stem

        doc_dir = pf_fn(
            target,
            target_output_dir,
            **pf_kwargs,
        )
        if not doc_dir:
            click.secho(f"Extraction failed for {target.name}.", fg="red")
            failed += 1
            continue

        if not extract_only and pfold_fn is not None:
            pfold_fn(doc_dir, lang, model, batch_size=batch_size)

    if failed:
        if len(targets) == 1:
            click.secho("Extraction failed. Aborting pipeline.", fg="red")
        else:
            click.secho(
                f"Completed with {failed}/{len(targets)} failed file(s).",
                fg="red",
            )
        return 1

    click.secho("Pipeline complete.", fg="green")
    return 0


def _run_convert(
    input_paths: str | Sequence[str],
    target_size: str = "1MB",
    output_format: str = "pdf",
    merge: bool = False,
    output: str | None = None,
    output_name: str | None = None,
) -> int:
    """Run separate or merged document/image compression and format conversion."""
    from loctran.server.compress import format_size, parse_size

    if isinstance(input_paths, (str, Path)):
        raw_inputs = [Path(input_paths).resolve()]
    else:
        raw_inputs = [Path(p).resolve() for p in input_paths]

    if not raw_inputs:
        click.secho("At least one input path is required.", fg="red")
        return 1

    try:
        target_bytes = parse_size(target_size)
    except ValueError as exc:
        click.secho(f"Invalid target size {target_size!r}: {exc}", fg="red")
        return 1

    first_input = raw_inputs[0]
    if output:
        output_dir = Path(output).resolve()
    elif first_input.is_file():
        output_dir = first_input.parent / "outputs"
    else:
        output_dir = first_input / "outputs"

    targets: list[Path] = []
    for resolved_input in raw_inputs:
        if resolved_input.is_dir():
            targets.extend(
                sorted(
                    p
                    for p in resolved_input.iterdir()
                    if p.is_file() and p.suffix.lower() in _SUPPORTED_CONVERT_EXTS
                )
            )
        else:
            ext = resolved_input.suffix.lower()
            if ext == ".txt":
                click.secho(
                    "Text (.txt) files cannot be converted in Converter.",
                    fg="red",
                )
                return 1
            if ext not in _SUPPORTED_CONVERT_EXTS:
                click.secho(
                    f"Unsupported format for Converter: {resolved_input.name}",
                    fg="red",
                )
                return 1
            targets.append(resolved_input)

    if not targets:
        click.secho(
            f"No supported files ({', '.join(_SUPPORTED_CONVERT_EXTS)}) "
            f"found in {first_input}.",
            fg="red",
        )
        return 1

    output_dir.mkdir(parents=True, exist_ok=True)
    fmt = (
        output_format.lower()
        if output_format.startswith(".")
        else f".{output_format.lower()}"
    )
    orig_names = [t.name for t in targets]
    custom_stem = _clean_custom_output_stem(output_name)
    suggested_stem = _suggest_output_stem(orig_names)

    if merge:
        target_stem = custom_stem if custom_stem else f"{suggested_stem}_merged"
        out_file = _unique_output_file(output_dir, target_stem, fmt)
        result = _resolve_merge_and_compress_files()(
            [str(p) for p in targets],
            str(out_file),
            target_bytes,
        )
    elif len(targets) == 1:
        first_clean = _safe_stem_or_default(targets[0].stem, "document")
        target_stem = custom_stem if custom_stem else f"{first_clean}_compressed"
        out_file = _unique_output_file(output_dir, target_stem, fmt)
        result = _resolve_compress_file()(
            str(targets[0]),
            str(out_file),
            target_bytes,
        )
    else:
        bcf_fn = _resolve_batch_compress_files()
        bcf_kwargs: dict[str, Any] = {"zip_stem": custom_stem or suggested_stem}
        if _callable_accepts_kwarg(bcf_fn, "exact_zip_stem"):
            bcf_kwargs["exact_zip_stem"] = bool(custom_stem)
        result = bcf_fn(
            [(str(p), p.name) for p in targets],
            str(output_dir),
            fmt,
            target_bytes,
            **bcf_kwargs,
        )

    actual_out = result.get("output_path", "")
    orig_bytes = int(result.get("original_size", 0))
    comp_bytes = int(result.get("compressed_size", 0))
    orig_str = format_size(orig_bytes)
    comp_str = format_size(comp_bytes)
    reduction_suffix = ""
    if orig_bytes > 0 and comp_bytes < orig_bytes:
        pct = (1 - comp_bytes / orig_bytes) * 100
        if round(pct, 1) > 0.0:
            reduction_suffix = f" ({pct:.1f}% reduction)"
    click.secho(
        f"Conversion complete: {actual_out} ({orig_str} -> {comp_str}){reduction_suffix}",
        fg="green",
    )
    return 0


@click.group(invoke_without_command=True)
@click.version_option(__version__, prog_name="loctran")
@click.option("--debug", is_flag=True, help="Enable debug logs and full tracebacks.")
@click.pass_context
def cli_entry(ctx: click.Context, debug: bool) -> None:
    """Loctran command-line interface.

    Documentation: https://loctran.readthedocs.io/en/latest/
    """
    _resolve_write_defaults()()
    if debug:
        os.environ["LOCTRAN_DEBUG"] = "1"
    ctx.ensure_object(dict)
    ctx.obj["debug"] = debug

    if ctx.invoked_subcommand is None:
        ctx.invoke(serve, desktop=True, no_browser=False, host="127.0.0.1", port=None)


@cli_entry.command("serve")
@click.option(
    "--desktop/--no-desktop",
    default=True,
    show_default=True,
    help="Enable auto-shutdown when UI disconnects.",
)
@click.option("--no-browser", is_flag=True, help="Do not auto-open the browser.")
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Host interface for the web server.",
)
@click.option("--port", type=int, default=None, help="Port for the web server.")
@click.pass_context
def serve(
    ctx: click.Context,
    desktop: bool,
    no_browser: bool,
    host: str,
    port: int | None,
) -> None:
    """Run the local web UI server."""
    settings = _resolve_load_settings()()
    effective_port = port or settings.port
    auto_open = (not no_browser) and settings.auto_open_browser
    os.environ["LOCTRAN_DESKTOP_MODE"] = "1" if desktop else "0"

    try:
        from loctran.server import server as server_mod

        server_mod.reconfigure_logging()
        server_mod.install_signal_handlers()
        uv_server = server_mod.build_server(host=host, port=effective_port)
        server_thread = threading.Thread(
            target=uv_server.run,
            name="loctran-uvicorn",
            daemon=False,
        )
        server_thread.start()

        base_url = f"http://{host}:{effective_port}"
        click.echo(f"{click.style('Loctran server started:', fg='green')} {base_url}")

        if auto_open:
            if _wait_for_server(base_url):
                webbrowser.open(base_url)
            else:
                click.secho(
                    "Server health check did not respond before browser open timeout.",
                    fg="yellow",
                )

        while server_thread.is_alive():
            server_thread.join(timeout=0.25)
    except KeyboardInterrupt:
        if "server_mod" in locals():
            server_mod.request_graceful_shutdown("keyboard interrupt")
    except Exception as exc:
        if ctx.obj.get("debug"):
            raise
        raise click.ClickException(f"Failed to start server: {exc}") from exc


@cli_entry.command("translate")
@click.argument(
    "input_path",
    nargs=-1,
    required=True,
    type=click.Path(exists=True, path_type=str),
)
@click.option("--lang", default=None, help="Target language.")
@click.option(
    "--source-lang",
    default="auto",
    show_default=True,
    help="Source language ISO code or name (or 'auto').",
)
@click.option("--model", default=None, help="Ollama translation model.")
@click.option("--ocr-model", default=None, help="Ollama vision OCR model.")
@click.option(
    "--output",
    type=click.Path(path_type=str),
    default=None,
    help="Custom output directory.",
)
@click.option(
    "--batch-size",
    default=None,
    type=int,
    help="Number of segments per translation batch.",
)
@click.option("--extract-only", is_flag=True, help="Run OCR/extraction only.")
@click.option("--force-ocr", is_flag=True, help="Ignore digital text and force OCR.")
@click.option("--use-ai-ocr", is_flag=True, help="Use AI OCR for extraction.")
@click.option(
    "--merge",
    is_flag=True,
    help="Merge multiple input files into a single translated report.",
)
@click.option(
    "--name",
    "-n",
    "output_name",
    default=None,
    help="Custom base name for the saved output file, folder, or batch archive.",
)
@click.pass_context
def translate_command(
    ctx: click.Context,
    input_path: tuple[str, ...],
    lang: str | None,
    source_lang: str,
    model: str | None,
    ocr_model: str | None,
    output: str | None,
    batch_size: int | None,
    extract_only: bool,
    force_ocr: bool,
    use_ai_ocr: bool,
    merge: bool = False,
    output_name: str | None = None,
) -> None:
    """Translate one or more files or folders using local OCR + Ollama."""
    settings = _resolve_load_settings()()
    resolved_lang = lang or settings.default_lang or DEFAULT_LANG
    settings_translation_model = getattr(settings, "translation_model", None)
    if not isinstance(settings_translation_model, str):
        settings_translation_model = None

    settings_default_model = getattr(settings, "default_model", None)
    if not isinstance(settings_default_model, str):
        settings_default_model = None

    resolved_model = (
        model or settings_translation_model or settings_default_model or DEFAULT_MODEL
    )
    resolved_ocr_model = ocr_model or settings.ocr_model
    resolved_batch_size = batch_size or settings.batch_size or BATCH_SIZE

    normalized_input: str | Sequence[str] = (
        input_path[0] if len(input_path) == 1 else input_path
    )

    try:
        exit_code = _run_translate(
            input_path=normalized_input,
            lang=resolved_lang,
            model=resolved_model,
            vision_model=resolved_ocr_model,
            output=output,
            batch_size=resolved_batch_size,
            extract_only=extract_only,
            force_ocr=force_ocr,
            use_ai_ocr=use_ai_ocr,
            source_lang=source_lang,
            merge=merge,
            output_name=output_name,
        )
    except Exception as exc:
        if ctx.obj.get("debug"):
            raise
        raise click.ClickException(f"Translation failed: {exc}") from exc
    raise SystemExit(exit_code)


@cli_entry.command("convert")
@click.argument(
    "input_paths",
    nargs=-1,
    required=True,
    type=click.Path(exists=True, path_type=str),
)
@click.option(
    "--size",
    "target_size",
    default="1MB",
    show_default=True,
    help="Target maximum file size (e.g. 500KB, 1MB).",
)
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["pdf", "jpg", "png"], case_sensitive=False),
    default="pdf",
    show_default=True,
    help="Output file format.",
)
@click.option(
    "--merge",
    is_flag=True,
    help="Merge multiple input files into one output file.",
)
@click.option(
    "--output",
    type=click.Path(path_type=str),
    default=None,
    help="Custom output directory.",
)
@click.option(
    "--name",
    "-n",
    "output_name",
    default=None,
    help="Custom base name for the saved output file, folder, or batch archive.",
)
@click.pass_context
def convert_command(
    ctx: click.Context,
    input_paths: tuple[str, ...],
    target_size: str,
    output_format: str,
    merge: bool,
    output: str | None,
    output_name: str | None = None,
) -> None:
    """Convert and compress one or more PDFs or images."""
    try:
        exit_code = _run_convert(
            input_paths=input_paths,
            target_size=target_size,
            output_format=output_format,
            merge=merge,
            output=output,
            output_name=output_name,
        )
    except Exception as exc:
        if ctx.obj.get("debug"):
            raise
        raise click.ClickException(f"Conversion failed: {exc}") from exc
    raise SystemExit(exit_code)


@cli_entry.command("doctor")
def doctor_command() -> None:
    """Run environment diagnostics for dependencies and models."""
    raise SystemExit(_resolve_run_doctor()())


if __name__ == "__main__":
    cli_entry()
