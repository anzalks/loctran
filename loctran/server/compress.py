from __future__ import annotations

import io
import logging
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, TypedDict

import pypdfium2 as pdfium
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)


class _CompressionResult(TypedDict):
    size: int
    data: bytes
    desc: str


def parse_size(size_str: str) -> int:
    """Parse human-readable size string to bytes."""
    size_str = size_str.strip().upper()
    multipliers = [("GB", 1024**3), ("MB", 1024**2), ("KB", 1024), ("B", 1)]
    for suffix, multiplier in multipliers:
        if size_str.endswith(suffix):
            try:
                return int(float(size_str[: -len(suffix)].strip()) * multiplier)
            except ValueError:
                pass
    try:
        return int(float(size_str))
    except ValueError:
        raise ValueError(f"Invalid size: {size_str}") from None


def format_size(size_bytes: int) -> str:
    """Format file size."""
    size_value = float(size_bytes)
    for unit in ["B", "KB", "MB", "GB"]:
        if size_value < 1024.0:
            return f"{size_value:.1f} {unit}"
        size_value /= 1024.0
    return f"{size_value:.1f} TB"


def compress_pdf_safe(input_path: str, output_path: str, target_size: int) -> dict:
    """Compress PDF by rasterizing to images and rebuilding (no Ghostscript)."""
    input_file = Path(input_path)
    original_size = input_file.stat().st_size

    if original_size <= target_size:
        if input_file.resolve() != Path(output_path).resolve():
            shutil.copy(input_path, output_path)
        return {
            "original_size": original_size,
            "compressed_size": original_size,
            "target_met": True,
            "best_effort": False,
            "output_path": str(output_path),
        }

    pdf = pdfium.PdfDocument(input_path)
    n_pages = len(pdf)
    qualities = [80, 60, 40]
    scales = [2, 1.5, 1.0]
    best_result: _CompressionResult | None = None

    for s in scales:
        temp_images: list[Image.Image] = []
        try:
            try:
                for i in range(n_pages):
                    page = pdf[i]
                    bitmap = page.render(scale=s)
                    pil_img = bitmap.to_pil()
                    if hasattr(bitmap, "close"):
                        try:
                            bitmap.close()
                        except Exception:
                            pass
                    if pil_img.mode == "RGBA":
                        pil_img = pil_img.convert("RGB")
                    temp_images.append(pil_img)
            except Exception as e:
                logger.warning("Rasterize attempt Scale=%s failed: %s", s, e)
                continue

            if not temp_images:
                continue

            for q in qualities:
                try:
                    buffer = io.BytesIO()
                    temp_images[0].save(
                        buffer,
                        "PDF",
                        resolution=72 * s,
                        save_all=True,
                        append_images=temp_images[1:],
                        quality=q,
                        optimize=True,
                    )
                    size = buffer.tell()

                    if best_result is None or size < best_result["size"]:
                        best_result = {
                            "size": size,
                            "data": buffer.getvalue(),
                            "desc": f"Scale {s}x, Q{q}",
                        }

                    if size <= target_size:
                        with open(output_path, "wb") as f:
                            f.write(buffer.getvalue())
                        return {
                            "original_size": original_size,
                            "compressed_size": size,
                            "target_met": True,
                            "best_effort": False,
                            "output_path": str(output_path),
                            "info": f"Rebuilt with {best_result['desc']}",
                        }
                except Exception as e:
                    logger.warning(
                        "Compression attempt Scale=%s Q=%s failed: %s", s, q, e
                    )
                    continue
        finally:
            temp_images.clear()

    # F6.4: if every attempt is larger than the original, return original unchanged
    if best_result is None or best_result["size"] >= original_size:
        if input_file.resolve() != Path(output_path).resolve():
            shutil.copy(input_path, output_path)
        return {
            "original_size": original_size,
            "compressed_size": original_size,
            "target_met": False,
            "best_effort": False,
            "output_path": str(output_path),
            "info": "Could not compress below original size; original returned",
        }

    with open(output_path, "wb") as f:
        f.write(best_result["data"])
    return {
        "original_size": original_size,
        "compressed_size": best_result["size"],
        "target_met": False,
        "best_effort": True,
        "output_path": str(output_path),
        "info": f"Best effort: {best_result['desc']}",
    }


def compress_image_to_size(input_path: str, output_path: str, target_size: int) -> dict:
    """Compress image, preserving the output format from the file extension (F6.2)."""
    img: Image.Image = Image.open(input_path)
    original_size = Path(input_path).stat().st_size
    out_ext = Path(output_path).suffix.lower()

    # F6.2: save as real PNG when output extension is .png
    if out_ext == ".png":
        if img.mode == "P":
            img = img.convert("RGBA")
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        compressed_size = buf.tell()
        with open(output_path, "wb") as f:
            f.write(buf.getvalue())
        return {
            "original_size": original_size,
            "compressed_size": compressed_size,
            "target_met": compressed_size <= target_size,
            "best_effort": compressed_size > target_size,
            "output_path": str(output_path),
        }

    # JPEG path
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")

    for q in [85, 70, 50, 30]:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True)
        if buf.tell() <= target_size:
            with open(output_path, "wb") as f:
                f.write(buf.getvalue())
            return {
                "original_size": original_size,
                "compressed_size": buf.tell(),
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
            }

    # F6.4: best-effort — keep smallest attempt
    compressed_size = buf.tell()
    if compressed_size >= original_size:
        if Path(input_path).resolve() != Path(output_path).resolve():
            shutil.copy(input_path, output_path)
        return {
            "original_size": original_size,
            "compressed_size": original_size,
            "target_met": False,
            "best_effort": False,
            "output_path": str(output_path),
            "info": "Could not compress below original size; original returned",
        }
    with open(output_path, "wb") as f:
        f.write(buf.getvalue())
    return {
        "original_size": original_size,
        "compressed_size": compressed_size,
        "target_met": False,
        "best_effort": True,
        "output_path": str(output_path),
    }


def _convert_pdf_to_images(input_path: str, output_path: str, target_size: int) -> dict:
    """F6.3: Convert all PDF pages to images; zip when >1 page."""
    pdf = pdfium.PdfDocument(input_path)
    n_pages = len(pdf)
    out_p = Path(output_path)
    original_size = Path(input_path).stat().st_size

    if n_pages == 1:
        page = pdf[0]
        bitmap = page.render(scale=2)
        pil_img = bitmap.to_pil()
        pil_img.save(output_path)
        res = compress_image_to_size(output_path, output_path, target_size)
        res["original_size"] = original_size
        res["output_path"] = str(output_path)
        return res

    # Multiple pages — save numbered files and zip
    page_paths = []
    for i in range(n_pages):
        page = pdf[i]
        bitmap = page.render(scale=2)
        pil_img = bitmap.to_pil()
        page_out = out_p.parent / f"{out_p.stem}_p{i + 1:03d}{out_p.suffix}"
        pil_img.save(str(page_out))
        page_paths.append(page_out)

    zip_path = out_p.parent / f"{out_p.stem}_pages.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for pp in page_paths:
            zf.write(pp, pp.name)
            pp.unlink(missing_ok=True)

    compressed_size = zip_path.stat().st_size
    return {
        "original_size": original_size,
        "compressed_size": compressed_size,
        "target_met": compressed_size <= target_size,
        "best_effort": compressed_size > target_size,
        "output_path": str(zip_path),
        "info": f"Converted {n_pages} pages; saved to {zip_path.name}",
    }


_SUPPORTED_CONVERTER_EXTS = frozenset({".pdf", ".jpg", ".jpeg", ".png"})


def _to_upright_rgb(raw_img: Image.Image) -> Image.Image:
    """Apply EXIF orientation transpose and convert image cleanly to RGB."""
    transposed = ImageOps.exif_transpose(raw_img)
    im = transposed if transposed is not None else raw_img
    if im.mode == "P" and "transparency" in im.info:
        im = im.convert("RGBA")
    if im.mode in ("RGBA", "LA"):
        alpha = im.getchannel("A")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im.convert("RGB"), mask=alpha)
        return bg
    return im.convert("RGB")


def _convert_image_to_pdf(
    input_path: str,
    output_path: str,
    target_size: int | None = None,
) -> dict[str, Any]:
    """F6.1: Convert image to a real PDF while enforcing *target_size* when set."""
    original_size = Path(input_path).stat().st_size
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(input_path) as raw_img:
        rgb_img = _to_upright_rgb(raw_img)

    try:
        init_buf = io.BytesIO()
        rgb_img.save(init_buf, "PDF", resolution=72.0)
        init_bytes = init_buf.getvalue()
        init_size = len(init_bytes)

        if target_size is None or init_size <= target_size:
            with open(out_p, "wb") as f:
                f.write(init_bytes)
            return {
                "original_size": original_size,
                "compressed_size": init_size,
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
            }

        orig_w, orig_h = rgb_img.size
        best_bytes = init_bytes
        best_size = init_size

        for scale in (1.0, 0.85, 0.7, 0.55):
            if scale < 1.0:
                new_w = max(1, int(round(orig_w * scale)))
                new_h = max(1, int(round(orig_h * scale)))
                scaled_img = rgb_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                owns_scaled = True
            else:
                scaled_img = rgb_img
                owns_scaled = False

            try:
                for quality in (85, 70, 50, 30):
                    jpg_buf = io.BytesIO()
                    scaled_img.save(jpg_buf, "JPEG", quality=quality, optimize=True)
                    jpg_buf.seek(0)
                    with Image.open(jpg_buf) as jpg_im:
                        re_rgb = jpg_im.convert("RGB")
                        pdf_buf = io.BytesIO()
                        re_rgb.save(
                            pdf_buf,
                            "PDF",
                            resolution=72.0 * scale,
                            quality=quality,
                            optimize=True,
                        )
                    cand_bytes = pdf_buf.getvalue()
                    cand_size = len(cand_bytes)

                    if cand_size < best_size:
                        best_size = cand_size
                        best_bytes = cand_bytes

                    if cand_size <= target_size:
                        with open(out_p, "wb") as f:
                            f.write(cand_bytes)
                        return {
                            "original_size": original_size,
                            "compressed_size": cand_size,
                            "target_met": True,
                            "best_effort": False,
                            "output_path": str(output_path),
                            "info": f"Scale {scale}x, Q{quality}",
                        }
            finally:
                if owns_scaled:
                    scaled_img.close()

        with open(out_p, "wb") as f:
            f.write(best_bytes)
        return {
            "original_size": original_size,
            "compressed_size": best_size,
            "target_met": False,
            "best_effort": True,
            "output_path": str(output_path),
        }
    finally:
        rgb_img.close()


def compress_file(
    input_path: str, output_path: str, target_size: int
) -> dict[str, Any]:
    """Main entry point."""
    in_p = Path(input_path)
    out_p = Path(output_path)
    in_ext = in_p.suffix.lower()
    out_ext = out_p.suffix.lower()

    if in_ext not in _SUPPORTED_CONVERTER_EXTS:
        raise ValueError(f"Unsupported format for Converter: {in_ext or '<none>'}")

    if in_ext == ".pdf" and out_ext == ".pdf":
        return compress_pdf_safe(input_path, output_path, target_size)

    elif in_ext == ".pdf" and out_ext in (".jpg", ".jpeg", ".png"):
        # F6.3: convert all pages
        return _convert_pdf_to_images(input_path, output_path, target_size)

    elif in_ext in (".jpg", ".jpeg", ".png") and out_ext == ".pdf":
        # F6.1: proper image-to-PDF conversion honouring target_size
        return _convert_image_to_pdf(input_path, output_path, target_size)

    else:
        # F6.2: image-to-image (respects output extension)
        return compress_image_to_size(input_path, output_path, target_size)


def merge_and_compress_files(
    input_paths: list[str],
    output_path: str,
    target_size: int,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Merge PDFs and/or images in order into one document and compress to *target_size*."""
    if not input_paths:
        raise ValueError("No input files provided")

    for p in input_paths:
        ext = Path(p).suffix.lower()
        if ext not in _SUPPORTED_CONVERTER_EXTS:
            raise ValueError(
                f"Unsupported format for Converter merge: {ext or '<none>'}"
            )

    original_size = sum(Path(p).stat().st_size for p in input_paths)
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_ext = out_p.suffix.lower()

    fd, tmp_name = tempfile.mkstemp(
        prefix=".loctran_merge_", suffix=".pdf", dir=str(out_p.parent)
    )
    os.close(fd)
    tmp_pdf = Path(tmp_name)
    dest_pdf: Any | None = None

    try:
        dest_pdf = pdfium.PdfDocument.new()
        for p in input_paths:
            if cancel_check and cancel_check():
                raise InterruptedError("Cancelled")
            ext = Path(p).suffix.lower()
            if ext == ".pdf":
                src_pdf = pdfium.PdfDocument(p)
                try:
                    dest_pdf.import_pages(src_pdf)
                finally:
                    if hasattr(src_pdf, "close"):
                        src_pdf.close()
            else:
                with Image.open(p) as raw_img:
                    rgb = _to_upright_rgb(raw_img)
                try:
                    pdf_buf = io.BytesIO()
                    rgb.save(pdf_buf, "PDF", resolution=72.0)
                    pdf_bytes = pdf_buf.getvalue()
                finally:
                    rgb.close()
                img_pdf = pdfium.PdfDocument(pdf_bytes)
                try:
                    dest_pdf.import_pages(img_pdf)
                finally:
                    if hasattr(img_pdf, "close"):
                        img_pdf.close()

        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")

        dest_pdf.save(str(tmp_pdf))
        if hasattr(dest_pdf, "close"):
            dest_pdf.close()
        dest_pdf = None

        if out_ext in (".jpg", ".jpeg", ".png"):
            res = _convert_pdf_to_images(str(tmp_pdf), output_path, target_size)
            res["original_size"] = original_size
            res["merged_count"] = len(input_paths)
            return res

        merged_raw_size = tmp_pdf.stat().st_size
        if merged_raw_size <= target_size:
            os.replace(tmp_pdf, out_p)
            final_size = out_p.stat().st_size
            return {
                "original_size": original_size,
                "compressed_size": final_size,
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
                "merged_count": len(input_paths),
                "info": f"Merged {len(input_paths)} files losslessly",
            }

        res = compress_pdf_safe(str(tmp_pdf), output_path, target_size)
        if not out_p.exists():
            shutil.copy(str(tmp_pdf), str(out_p))
        actual_written = Path(res.get("output_path", str(out_p)))
        res["original_size"] = original_size
        res["compressed_size"] = actual_written.stat().st_size
        res["output_path"] = str(actual_written)
        res["merged_count"] = len(input_paths)
        return res
    finally:
        if dest_pdf is not None and hasattr(dest_pdf, "close"):
            try:
                dest_pdf.close()
            except Exception:
                pass
        tmp_pdf.unlink(missing_ok=True)


def _sanitize_stem(raw_name: str, fallback: str = "file") -> str:
    """Sanitize a filename stem to safe filesystem characters."""
    stem = Path(Path(raw_name).name).stem
    cleaned = re.sub(r"[^A-Za-z0-9._\-]", "_", stem).strip("._")
    return cleaned or fallback


def batch_compress_files(
    items: list[tuple[str, str]],
    output_dir: str,
    output_format: str,
    target_size: int,
    zip_stem: str = "batch",
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[str, int], None] | None = None,
) -> dict[str, Any]:
    """Convert/compress multiple files separately, bundling >=2 outputs into a ZIP."""
    if not items:
        raise ValueError("No input files provided")

    fmt = (
        output_format.lower()
        if output_format.startswith(".")
        else f".{output_format.lower()}"
    )
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    produced: list[Path] = []
    used_candidates: set[Path] = set()
    total_orig = 0
    total_comp = 0
    all_met = True
    any_best_effort = False
    last_res: dict[str, Any] = {}
    n_items = len(items)

    for idx, (src_path, orig_name) in enumerate(items):
        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")

        if progress_cb is not None:
            pct = 10 + int(80 * idx / max(1, n_items))
            progress_cb(f"Converting {idx + 1}/{n_items}: {orig_name}...", pct)

        stem = _sanitize_stem(orig_name, fallback=f"file_{idx + 1}")
        out_file = out_dir / f"{stem}_compressed{fmt}"
        suffix_idx = 2
        while (
            out_file in used_candidates
            or out_file.exists()
            or (out_dir / f"{out_file.stem}_pages.zip").exists()
        ):
            out_file = out_dir / f"{stem}_{suffix_idx}_compressed{fmt}"
            suffix_idx += 1
        used_candidates.add(out_file)

        res = compress_file(src_path, str(out_file), target_size)
        actual_path = Path(res["output_path"])
        produced.append(actual_path)
        total_orig += int(res["original_size"])
        total_comp += int(res["compressed_size"])
        if not res.get("target_met", False):
            all_met = False
        if res.get("best_effort", False):
            any_best_effort = True
        last_res = res

    if cancel_check and cancel_check():
        raise InterruptedError("Cancelled")

    if len(produced) == 1:
        single_res = dict(last_res)
        single_res["count"] = 1
        single_res["output_files"] = [str(produced[0])]
        return single_res

    safe_zip_stem = _sanitize_stem(f"{zip_stem}.zip", fallback="batch")
    zip_path = out_dir / f"{safe_zip_stem}_converted_batch.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        seen_arcnames: set[str] = set()
        for p in produced:
            arcname = p.name
            if arcname in seen_arcnames:
                k = 2
                while f"{p.stem}_{k}{p.suffix}" in seen_arcnames:
                    k += 1
                arcname = f"{p.stem}_{k}{p.suffix}"
            seen_arcnames.add(arcname)
            zf.write(p, arcname)

    return {
        "original_size": total_orig,
        "compressed_size": total_comp,
        "zip_size": zip_path.stat().st_size,
        "target_met": all_met,
        "best_effort": any_best_effort,
        "output_path": str(zip_path),
        "output_files": [str(p) for p in produced],
        "count": n_items,
    }
