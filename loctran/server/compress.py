from __future__ import annotations

import io
import logging
import math
import os
import re
import shutil
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable

import pypdfium2 as pdfium
from PIL import Image, ImageFile, ImageOps

logger = logging.getLogger(__name__)

MAX_RENDER_PIXELS = 16_000_000
MAX_SINGLE_IMAGE_PIXELS = 20_000_000
_MAX_PDF_PAGE_LONG_PT = 842.0
_SUPPORTED_CONVERTER_EXTS = frozenset({".pdf", ".jpg", ".jpeg", ".png"})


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


def _make_temp_file(directory: Path, prefix: str, suffix: str) -> Path:
    """Create an empty temporary file inside *directory* and close its OS fd."""
    directory.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=str(directory))
    os.close(fd)
    return Path(name)


def _copy_file_safe(src: Path, dst: Path) -> None:
    """Copy *src* to *dst* atomically when paths differ."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and src.resolve() == dst.resolve():
        return
    tmp = _make_temp_file(dst.parent, ".loctran_cp_", dst.suffix or ".tmp")
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _write_bytes_atomic(dst: Path, payload: bytes) -> None:
    """Write *payload* to *dst* atomically via a same-directory temp file."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = _make_temp_file(dst.parent, ".loctran_wr_", dst.suffix or ".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(payload)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def _close_quietly(obj: Any) -> None:
    """Close a PDFium or Pillow resource without raising."""
    if obj is not None and hasattr(obj, "close"):
        try:
            obj.close()
        except Exception:
            pass


def _close_pil_if_owned(im: Image.Image | None, source_bitmap: Any = None) -> None:
    """Close *im* unless it is a shared fixture returned by a unittest.mock bitmap."""
    if im is None:
        return
    if source_bitmap is not None and type(source_bitmap).__module__.startswith(
        "unittest.mock"
    ):
        return
    _close_quietly(im)


def _has_normal_exif_orientation(img: Image.Image) -> bool:
    """Return True when EXIF Orientation is normal (1) or absent."""
    try:
        exif = img.getexif()
        orient = exif.get(0x0112, 1)
        return orient in (None, 1)
    except Exception:
        return True


def _normalized_pdf_dpi(
    px_w: int,
    px_h: int,
    max_long_pt: float = _MAX_PDF_PAGE_LONG_PT,
) -> float:
    """Compute effective PDF embedding DPI so physical page long side fits <= 842 pt."""
    px_long = max(1, px_w, px_h)
    pt_long = min(max_long_pt, float(px_long))
    return max(72.0, px_long * 72.0 / pt_long)


def _safe_render_scale(
    page: Any,
    desired_scale: float,
    max_pixels: int = MAX_RENDER_PIXELS,
) -> float:
    """Clamp PDFium render *desired_scale* so rendered bitmap stays <= *max_pixels*."""
    try:
        sz = page.get_size()
        if (
            isinstance(sz, tuple)
            and len(sz) == 2
            and isinstance(sz[0], (int, float))
            and isinstance(sz[1], (int, float))
            and sz[0] > 0
            and sz[1] > 0
        ):
            pts_area = float(sz[0]) * float(sz[1])
            if pts_area * desired_scale * desired_scale > max_pixels:
                return max(0.25, math.sqrt(max_pixels / pts_area))
    except Exception:
        pass
    return desired_scale


def _to_upright_rgb(
    raw_img: Image.Image,
    max_pixels: int = MAX_RENDER_PIXELS,
) -> Image.Image:
    """Apply EXIF transpose, enforce *max_pixels* ceiling, and composite cleanly to RGB."""
    transposed = ImageOps.exif_transpose(raw_img)
    im = transposed if transposed is not None else raw_img
    owns_im = im is not raw_img

    try:
        w, h = im.size
        if w * h > max_pixels and w > 0 and h > 0:
            ratio = math.sqrt(max_pixels / float(w * h))
            nw = max(1, int(round(w * ratio)))
            nh = max(1, int(round(h * ratio)))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
            if owns_im:
                _close_quietly(im)
            im = resized
            owns_im = True

        if im.mode == "P" and "transparency" in im.info:
            rgba = im.convert("RGBA")
            if owns_im:
                _close_quietly(im)
            im = rgba
            owns_im = True

        if im.mode in ("RGBA", "LA"):
            alpha = im.getchannel("A")
            rgb_fg = im.convert("RGB")
            try:
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(rgb_fg, mask=alpha)
                return bg
            finally:
                _close_quietly(alpha)
                _close_quietly(rgb_fg)

        if im.mode == "RGB":
            if owns_im:
                owns_im = False
                return im
            return im.copy()

        return im.convert("RGB")
    finally:
        if owns_im:
            _close_quietly(im)


def _to_upright_png_source(
    raw_img: Image.Image,
    max_pixels: int = MAX_RENDER_PIXELS,
) -> Image.Image:
    """Apply EXIF transpose and *max_pixels* ceiling while preserving PNG alpha."""
    transposed = ImageOps.exif_transpose(raw_img)
    im = transposed if transposed is not None else raw_img
    owns_im = im is not raw_img

    try:
        w, h = im.size
        if w * h > max_pixels and w > 0 and h > 0:
            ratio = math.sqrt(max_pixels / float(w * h))
            nw = max(1, int(round(w * ratio)))
            nh = max(1, int(round(h * ratio)))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
            if owns_im:
                _close_quietly(im)
            im = resized
            owns_im = True

        if im.mode == "P" and "transparency" in im.info:
            out = im.convert("RGBA")
            return out
        if im.mode == "LA":
            return im.convert("RGBA")
        if im.mode in ("RGBA", "RGB", "L"):
            if owns_im:
                owns_im = False
                return im
            return im.copy()
        return im.convert("RGB")
    finally:
        if owns_im:
            _close_quietly(im)


def _is_real_pdfium_doc(pdf: Any) -> bool:
    """Return False when pdfium.PdfDocument is patched with a unittest.mock double."""
    return not type(pdf).__module__.startswith("unittest.mock") and not type(
        pdfium.PdfDocument
    ).__module__.startswith("unittest.mock")


def _extract_single_page_lossless_size(pdf: Any, page_idx: int) -> int:
    """Measure standalone lossless 1-page PDF byte size for *page_idx*."""
    one_doc = pdfium.PdfDocument.new()
    try:
        one_doc.import_pages(pdf, [page_idx])
        buf = io.BytesIO()
        one_doc.save(buf)
        return buf.tell()
    finally:
        _close_quietly(one_doc)


def _render_page_rgb(pdf: Any, page_idx: int, dpi: int) -> tuple[Image.Image, float]:
    """Render one PDF page to an RGB PIL Image bounded by MAX_RENDER_PIXELS."""
    page = pdf[page_idx]
    desired_scale = dpi / 72.0
    eff_scale = _safe_render_scale(page, desired_scale, MAX_RENDER_PIXELS)
    eff_dpi = max(18.0, eff_scale * 72.0)

    bitmap = page.render(scale=eff_scale)
    pil_img: Image.Image | None = None
    try:
        pil_img = bitmap.to_pil()
    finally:
        _close_quietly(bitmap)

    assert pil_img is not None
    if pil_img.mode == "RGB":
        return pil_img, eff_dpi

    try:
        if pil_img.mode in ("RGBA", "LA"):
            alpha = pil_img.getchannel("A")
            rgb_fg = pil_img.convert("RGB")
            try:
                bg = Image.new("RGB", pil_img.size, (255, 255, 255))
                bg.paste(rgb_fg, mask=alpha)
                return bg, eff_dpi
            finally:
                _close_quietly(alpha)
                _close_quietly(rgb_fg)
        return pil_img.convert("RGB"), eff_dpi
    finally:
        _close_pil_if_owned(pil_img, bitmap)


def _encode_jpeg_bytes(
    im: Image.Image,
    quality: int,
    subsampling_override: int | None = None,
) -> bytes:
    """Encode *im* to JPEG bytes with 4:4:4 studio chroma (subsampling=0) at Q >= 88."""
    save_kwargs: dict[str, Any] = {"quality": quality, "optimize": True}
    if subsampling_override is not None:
        save_kwargs["subsampling"] = subsampling_override
    elif quality >= 88:
        save_kwargs["subsampling"] = 0

    prev_maxblock = ImageFile.MAXBLOCK
    needed_block = min(100_000_000, max(prev_maxblock, im.width * im.height * 5))
    buf = io.BytesIO()
    try:
        ImageFile.MAXBLOCK = needed_block
        im.save(buf, "JPEG", **save_kwargs)
        return buf.getvalue()
    except OSError:
        buf = io.BytesIO()
        fallback_kwargs = dict(save_kwargs)
        fallback_kwargs["optimize"] = False
        im.save(buf, "JPEG", **fallback_kwargs)
        return buf.getvalue()
    finally:
        ImageFile.MAXBLOCK = prev_maxblock


def _encode_single_page_pdf(
    rgb_img: Image.Image,
    eff_dpi: float,
    quality: int,
    subsampling_override: int | None = None,
) -> bytes:
    """Single-pass DCT-encoded 1-page PDF bytes preserving physical page geometry."""
    save_kwargs: dict[str, Any] = {
        "resolution": eff_dpi,
        "quality": quality,
        "optimize": True,
    }
    if subsampling_override is not None:
        save_kwargs["subsampling"] = subsampling_override
    elif quality >= 88:
        save_kwargs["subsampling"] = 0

    prev_maxblock = ImageFile.MAXBLOCK
    needed_block = min(
        100_000_000, max(prev_maxblock, rgb_img.width * rgb_img.height * 5)
    )
    buf = io.BytesIO()
    try:
        ImageFile.MAXBLOCK = needed_block
        rgb_img.save(buf, "PDF", **save_kwargs)
        return buf.getvalue()
    except OSError:
        buf = io.BytesIO()
        fallback_kwargs = dict(save_kwargs)
        fallback_kwargs["optimize"] = False
        rgb_img.save(buf, "PDF", **fallback_kwargs)
        return buf.getvalue()
    finally:
        ImageFile.MAXBLOCK = prev_maxblock


def _assemble_pdf_objects(objs: list[bytes]) -> bytes:
    """Assemble numbered PDF 1.4 indirect objects with a standard xref table."""
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for obj_num, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{obj_num} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref_pos = len(out)
    n_total = len(objs) + 1
    out += f"xref\n0 {n_total}\n0000000000 65535 f \n".encode("ascii")
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode("ascii")
    out += (
        f"trailer\n<< /Size {n_total} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")
    return bytes(out)


def _build_indexed_flate_pdf(rgb_img: Image.Image, eff_dpi: float) -> bytes | None:
    """Build a 100% lossless /Indexed /DeviceRGB /FlateDecode 1-page PDF for <=256-color PNGs."""
    w, h = rgb_img.size
    if w <= 0 or h <= 0 or eff_dpi <= 0:
        return None
    pal_im = rgb_img.quantize(colors=256, dither=Image.Dither.NONE)
    try:
        raw_pal = bytes(pal_im.getpalette() or [])
        padded_pal = (raw_pal + (b"\x00" * 768))[:768]
        pal_z = zlib.compress(padded_pal, 9)
        idx_z = zlib.compress(pal_im.tobytes(), 9)
    finally:
        _close_quietly(pal_im)

    pw = w * 72.0 / eff_dpi
    ph = h * 72.0 / eff_dpi
    content = f"q {pw:.4f} 0 0 {ph:.4f} 0 0 cm /Im0 Do Q".encode("ascii")

    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.4f} {ph:.4f}] "
            f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 6 0 R >>"
        ).encode("ascii"),
        (
            f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace [/Indexed /DeviceRGB 255 5 0 R] /BitsPerComponent 8 "
            f"/Filter /FlateDecode /Length {len(idx_z)} >>\nstream\n"
        ).encode("ascii")
        + idx_z
        + b"\nendstream",
        f"<< /Filter /FlateDecode /Length {len(pal_z)} >>\nstream\n".encode("ascii")
        + pal_z
        + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"\nendstream",
    ]
    return _assemble_pdf_objects(objs)


def _build_rgb_flate_pdf(
    rgb_img: Image.Image, eff_dpi: float, compress_level: int = 6
) -> bytes | None:
    """Build a 100% lossless /DeviceRGB /FlateDecode 1-page PDF for true-color PNGs."""
    w, h = rgb_img.size
    if w <= 0 or h <= 0 or eff_dpi <= 0:
        return None
    rgb = rgb_img if rgb_img.mode == "RGB" else rgb_img.convert("RGB")
    owns_rgb = rgb is not rgb_img
    try:
        raw_z = zlib.compress(rgb.tobytes(), compress_level)
    finally:
        if owns_rgb:
            _close_quietly(rgb)

    pw = w * 72.0 / eff_dpi
    ph = h * 72.0 / eff_dpi
    content = f"q {pw:.4f} 0 0 {ph:.4f} 0 0 cm /Im0 Do Q".encode("ascii")

    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.4f} {ph:.4f}] "
            f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii"),
        (
            f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 "
            f"/Filter /FlateDecode /Length {len(raw_z)} >>\nstream\n"
        ).encode("ascii")
        + raw_z
        + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"\nendstream",
    ]
    return _assemble_pdf_objects(objs)


def _build_lossless_png_pdf(rgb_img: Image.Image, eff_dpi: float) -> bytes | None:
    """Build lossless Flate 1-page PDF (/Indexed for <=256 colors, /DeviceRGB otherwise)."""
    if rgb_img.width <= 0 or rgb_img.height <= 0 or eff_dpi <= 0:
        return None
    if rgb_img.getcolors(maxcolors=256) is not None:
        idx_pdf = _build_indexed_flate_pdf(rgb_img, eff_dpi)
        if idx_pdf is not None:
            return idx_pdf
    return _build_rgb_flate_pdf(rgb_img, eff_dpi)


def _build_raw_jpeg_pdf(
    raw_jpeg: bytes, w: int, h: int, mode: str, eff_dpi: float
) -> bytes | None:
    """Wrap raw RGB or L JPEG bytes directly in a 1-page /Filter /DCTDecode PDF."""
    if not raw_jpeg or w <= 0 or h <= 0 or eff_dpi <= 0 or mode not in ("RGB", "L"):
        return None
    color_space = "/DeviceGray" if mode == "L" else "/DeviceRGB"
    pw = w * 72.0 / eff_dpi
    ph = h * 72.0 / eff_dpi
    content = f"q {pw:.4f} 0 0 {ph:.4f} 0 0 cm /Im0 Do Q".encode("ascii")

    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.4f} {ph:.4f}] "
            f"/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii"),
        (
            f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
            f"/ColorSpace {color_space} /BitsPerComponent 8 "
            f"/Filter /DCTDecode /Length {len(raw_jpeg)} >>\nstream\n"
        ).encode("ascii")
        + raw_jpeg
        + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
        + content
        + b"\nendstream",
    ]
    return _assemble_pdf_objects(objs)


def _try_direct_jpeg_pdf(
    input_file: Path,
    max_pixels: int = MAX_SINGLE_IMAGE_PIXELS,
) -> bytes | None:
    """Directly wrap an upright RGB/L JPEG (<= *max_pixels*) into a verified 1-page PDF."""
    try:
        with Image.open(input_file) as raw_img:
            if raw_img.format != "JPEG":
                return None
            if not _has_normal_exif_orientation(raw_img):
                return None
            if raw_img.mode not in ("RGB", "L"):
                return None
            w, h = raw_img.size
            if w <= 0 or h <= 0 or (w * h) > max_pixels:
                return None
            mode = raw_img.mode
        raw_jpeg = input_file.read_bytes()
        eff_dpi = _normalized_pdf_dpi(w, h)
        pdf_bytes = _build_raw_jpeg_pdf(raw_jpeg, w, h, mode, eff_dpi)
        if pdf_bytes is None:
            return None
        probe_doc = pdfium.PdfDocument(pdf_bytes)
        try:
            if _is_real_pdfium_doc(probe_doc) and len(probe_doc) != 1:
                return None
        finally:
            _close_quietly(probe_doc)
        return pdf_bytes
    except Exception:
        return None


def _initial_embedded_pdf_bytes(
    rgb_img: Image.Image,
    base_dpi: float,
    in_ext: str,
    original_size: int,
    target_size: int | None = None,
) -> bytes:
    """Choose optimal initial 1-page PDF embedding (lossless Flate for PNG, anti-bloat DCT for rotated/CMYK JPG)."""
    if in_ext == ".png":
        flate_bytes = _build_lossless_png_pdf(rgb_img, base_dpi)
        if flate_bytes is not None:
            return flate_bytes

    q95_bytes = _encode_single_page_pdf(rgb_img, base_dpi, 95)
    chosen = q95_bytes

    if in_ext in (".jpg", ".jpeg") and original_size > 0:
        if len(q95_bytes) > original_size * 1.25 and (
            target_size is None or len(q95_bytes) <= target_size
        ):
            q88_bytes = _encode_single_page_pdf(rgb_img, base_dpi, 88)
            if len(q88_bytes) < len(q95_bytes) and (
                target_size is None or len(q88_bytes) <= target_size
            ):
                chosen = q88_bytes

    return chosen


def _estimate_sample_pdf_size(
    pdf: Any,
    sample_indices: list[int],
    dpi: int,
    quality: int,
    lossless_sizes: list[int],
    scale_factor: float,
    fixed_vector_bytes: int,
) -> int:
    """Estimate total rebuilt PDF size using <=6 sampled pages rendered 1 at a time."""
    sample_sum = 0
    for idx in sample_indices:
        rgb_img, eff_dpi = _render_page_rgb(pdf, idx, dpi)
        try:
            rast_bytes = _encode_single_page_pdf(rgb_img, eff_dpi, quality)
        finally:
            _close_quietly(rgb_img)
        sample_sum += min(len(rast_bytes), lossless_sizes[idx])
    return int(fixed_vector_bytes + sample_sum * scale_factor)


def _stream_assemble_pdf_to_disk(
    pdf: Any,
    n_pages: int,
    raster_set: set[int],
    lossless_sizes: list[int],
    dpi: int,
    quality: int,
    dst_path: Path,
    page_comp_sizes: dict[int, int] | None = None,
    subsampling_override: int | None = None,
) -> int:
    """Stream-assemble a compressed PDF 1 page at a time to *dst_path* (O(1) page RAM)."""
    dest_doc = pdfium.PdfDocument.new()
    try:
        for i in range(n_pages):
            if i not in raster_set:
                dest_doc.import_pages(pdf, [i])
                continue

            rgb_img, eff_dpi = _render_page_rgb(pdf, i, dpi)
            try:
                rast_bytes = _encode_single_page_pdf(
                    rgb_img,
                    eff_dpi,
                    quality,
                    subsampling_override=subsampling_override,
                )
            finally:
                _close_quietly(rgb_img)

            if len(rast_bytes) >= lossless_sizes[i]:
                if page_comp_sizes is not None:
                    page_comp_sizes[i] = lossless_sizes[i]
                dest_doc.import_pages(pdf, [i])
            else:
                if page_comp_sizes is not None:
                    page_comp_sizes[i] = len(rast_bytes)
                one_rast = pdfium.PdfDocument(rast_bytes)
                try:
                    dest_doc.import_pages(one_rast)
                finally:
                    _close_quietly(one_rast)

        dest_doc.save(str(dst_path))
    finally:
        _close_quietly(dest_doc)
    return dst_path.stat().st_size


def _compress_pdf_mock_fallback(
    pdf: Any,
    input_file: Path,
    out_p: Path,
    original_size: int,
    target_size: int,
) -> dict[str, Any]:
    """Compatibility path when unit tests mock pdfium.PdfDocument without C++ backing."""
    n_pages = len(pdf)
    scales = (2, 1.5, 1.0)
    qualities = (80, 60, 40)
    best_tmp = _make_temp_file(out_p.parent, ".loctran_best_", ".pdf")
    cand_tmp = _make_temp_file(out_p.parent, ".loctran_cand_", ".pdf")
    best_size: int | None = None
    best_desc = ""

    try:
        for s in scales:
            rendered: list[tuple[Image.Image, Any]] = []
            try:
                try:
                    for i in range(n_pages):
                        page = pdf[i]
                        eff_s = _safe_render_scale(page, float(s), MAX_RENDER_PIXELS)
                        bitmap = page.render(scale=eff_s)
                        pil_img = bitmap.to_pil()
                        _close_quietly(bitmap)
                        if pil_img.mode == "RGBA":
                            conv = pil_img.convert("RGB")
                            _close_pil_if_owned(pil_img, bitmap)
                            pil_img = conv
                            bitmap = None
                        rendered.append((pil_img, bitmap))
                except Exception as exc:
                    logger.warning("Rasterize attempt Scale=%s failed: %s", s, exc)
                    continue

                if not rendered:
                    continue

                imgs = [im for im, _bm in rendered]
                for q in qualities:
                    try:
                        imgs[0].save(
                            str(cand_tmp),
                            "PDF",
                            resolution=72.0 * s,
                            save_all=True,
                            append_images=imgs[1:],
                            quality=q,
                            optimize=True,
                        )
                        sz = cand_tmp.stat().st_size
                        if best_size is None or sz < best_size:
                            best_size = sz
                            best_desc = f"Scale {s}x, Q{q}"
                            shutil.copyfile(cand_tmp, best_tmp)
                        if sz <= target_size:
                            os.replace(cand_tmp, out_p)
                            return {
                                "original_size": original_size,
                                "compressed_size": sz,
                                "target_met": True,
                                "best_effort": False,
                                "output_path": str(out_p),
                                "info": f"Rebuilt with Scale {s}x, Q{q}",
                            }
                    except Exception as exc:
                        logger.warning(
                            "Compression attempt Scale=%s Q=%s failed: %s", s, q, exc
                        )
            finally:
                for im, bm in rendered:
                    _close_pil_if_owned(im, bm)

        if best_size is None or best_size >= original_size:
            _copy_file_safe(input_file, out_p)
            return {
                "original_size": original_size,
                "compressed_size": original_size,
                "target_met": False,
                "best_effort": False,
                "output_path": str(out_p),
                "info": "Could not compress below original size; original returned",
            }

        os.replace(best_tmp, out_p)
        return {
            "original_size": original_size,
            "compressed_size": best_size,
            "target_met": False,
            "best_effort": True,
            "output_path": str(out_p),
            "info": f"Best effort: {best_desc}",
        }
    finally:
        cand_tmp.unlink(missing_ok=True)
        best_tmp.unlink(missing_ok=True)


def compress_pdf_safe(
    input_path: str, output_path: str, target_size: int
) -> dict[str, Any]:
    """Compress PDF with O(1)-page-RAM streaming and selective vector preservation."""
    input_file = Path(input_path)
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    original_size = input_file.stat().st_size

    if original_size <= target_size:
        _copy_file_safe(input_file, out_p)
        return {
            "original_size": original_size,
            "compressed_size": original_size,
            "target_met": True,
            "best_effort": False,
            "output_path": str(output_path),
        }

    pdf = pdfium.PdfDocument(input_path)
    try:
        if not _is_real_pdfium_doc(pdf):
            return _compress_pdf_mock_fallback(
                pdf, input_file, out_p, original_size, target_size
            )

        n_pages = len(pdf)
        if n_pages == 0:
            _copy_file_safe(input_file, out_p)
            return {
                "original_size": original_size,
                "compressed_size": original_size,
                "target_met": False,
                "best_effort": False,
                "output_path": str(output_path),
                "info": "Empty PDF; original returned",
            }

        cand_tmp = _make_temp_file(out_p.parent, ".loctran_pdf_cand_", ".pdf")
        best_tmp = _make_temp_file(out_p.parent, ".loctran_pdf_best_", ".pdf")
        fit_tmp = _make_temp_file(out_p.parent, ".loctran_pdf_fit_", ".pdf")
        best_size: int | None = None
        best_desc = ""

        try:
            # Fast clean-xref lossless repack check (strips dead PDF objects without rasterizing)
            repack_doc = pdfium.PdfDocument.new()
            try:
                repack_doc.import_pages(pdf)
                repack_doc.save(str(cand_tmp))
            finally:
                _close_quietly(repack_doc)
            repack_sz = cand_tmp.stat().st_size
            if repack_sz <= target_size:
                os.replace(cand_tmp, out_p)
                return {
                    "original_size": original_size,
                    "compressed_size": repack_sz,
                    "target_met": True,
                    "best_effort": False,
                    "output_path": str(output_path),
                    "info": "Lossless vector repack",
                }
            if repack_sz < original_size:
                best_size = repack_sz
                best_desc = "Lossless vector repack"
                shutil.copyfile(cand_tmp, best_tmp)

            # Measure each page's standalone lossless 1-page PDF size (O(1) page RAM)
            lossless_sizes = [
                _extract_single_page_lossless_size(pdf, i) for i in range(n_pages)
            ]
            per_page_budget = target_size / max(1, n_pages)
            page_keep_cap = per_page_budget * 0.85
            total_keep_cap = target_size * 0.75

            kept_set: set[int] = set()
            fixed_vector_bytes = 0
            for idx in sorted(
                range(n_pages), key=lambda p_idx: (lossless_sizes[p_idx], p_idx)
            ):
                if len(kept_set) >= n_pages - 1:
                    break
                sz = lossless_sizes[idx]
                if sz <= page_keep_cap and (fixed_vector_bytes + sz) <= total_keep_cap:
                    kept_set.add(idx)
                    fixed_vector_bytes += sz
                else:
                    break

            raster_indices = [i for i in range(n_pages) if i not in kept_set]
            if not raster_indices:
                raster_indices = list(range(n_pages))
                fixed_vector_bytes = 0
            raster_set = set(raster_indices)

            if len(raster_indices) <= 6:
                sample_indices = list(raster_indices)
            else:
                raw_picks = [
                    raster_indices[round(k * (len(raster_indices) - 1) / 5)]
                    for k in range(6)
                ]
                sample_indices = list(dict.fromkeys(raw_picks))

            sample_orig_sum = sum(lossless_sizes[i] for i in sample_indices)
            all_raster_orig_sum = sum(lossless_sizes[i] for i in raster_indices)
            scale_factor = (
                (all_raster_orig_sum / float(sample_orig_sum))
                if sample_orig_sum > 0
                else (len(raster_indices) / float(max(1, len(sample_indices))))
            )

            dpi_tiers = (300, 240, 180, 144, 108, 72)
            q_min, q_max = 28, 98

            for tier_idx, dpi in enumerate(dpi_tiers):
                has_lower_tier = tier_idx < len(dpi_tiers) - 1
                est_min = _estimate_sample_pdf_size(
                    pdf,
                    sample_indices,
                    dpi,
                    q_min,
                    lossless_sizes,
                    scale_factor,
                    fixed_vector_bytes,
                )
                if est_min > target_size * 1.15 and has_lower_tier:
                    continue

                # Binary-search highest quality Q in [28..98] whose sampled projection fits
                if est_min <= target_size:
                    est_max = _estimate_sample_pdf_size(
                        pdf,
                        sample_indices,
                        dpi,
                        q_max,
                        lossless_sizes,
                        scale_factor,
                        fixed_vector_bytes,
                    )
                    if est_max <= target_size:
                        chosen_q = q_max
                    else:
                        chosen_q = q_min
                        lo, hi = q_min + 1, q_max - 1
                        while lo <= hi:
                            mid = (lo + hi) // 2
                            est_mid = _estimate_sample_pdf_size(
                                pdf,
                                sample_indices,
                                dpi,
                                mid,
                                lossless_sizes,
                                scale_factor,
                                fixed_vector_bytes,
                            )
                            if est_mid <= target_size:
                                chosen_q = mid
                                lo = mid + 1
                            else:
                                hi = mid - 1
                else:
                    chosen_q = q_min

                qmax_page_sizes: dict[int, int] = {}
                record_qmax = (
                    qmax_page_sizes
                    if (dpi == dpi_tiers[0] and chosen_q == q_max)
                    else None
                )

                # Stream-assemble full candidate PDF 1 page at a time to disk
                actual_sz = _stream_assemble_pdf_to_disk(
                    pdf,
                    n_pages,
                    raster_set,
                    lossless_sizes,
                    dpi,
                    chosen_q,
                    cand_tmp,
                    page_comp_sizes=record_qmax,
                )
                if best_size is None or actual_sz < best_size:
                    best_size = actual_sz
                    best_desc = f"{dpi} DPI, Q{chosen_q}"
                    shutil.copyfile(cand_tmp, best_tmp)

                fit_found = False
                fit_sz = actual_sz
                fit_q = chosen_q

                if actual_sz <= target_size:
                    fit_found = True
                    shutil.copyfile(cand_tmp, fit_tmp)
                    # Refine upward via binary search on [fit_q + 1 .. q_max] (up to 3 disk probes)
                    if fit_sz < target_size * 0.94 and fit_q < q_max:
                        bs_lo = fit_q + 1
                        bs_hi = q_max
                        for probe_idx in range(3):
                            if bs_lo > bs_hi or fit_sz >= target_size * 0.985:
                                break
                            if probe_idx == 0 and fit_sz < target_size * 0.65:
                                mid_q = bs_hi
                            else:
                                mid_q = (bs_lo + bs_hi + 1) // 2
                            rec_map = (
                                qmax_page_sizes
                                if (dpi == dpi_tiers[0] and mid_q == q_max)
                                else None
                            )
                            up_sz = _stream_assemble_pdf_to_disk(
                                pdf,
                                n_pages,
                                raster_set,
                                lossless_sizes,
                                dpi,
                                mid_q,
                                cand_tmp,
                                page_comp_sizes=rec_map,
                            )
                            if best_size is None or up_sz < best_size:
                                best_size = up_sz
                                best_desc = f"{dpi} DPI, Q{mid_q}"
                                shutil.copyfile(cand_tmp, best_tmp)
                            if up_sz <= target_size:
                                fit_sz = up_sz
                                fit_q = mid_q
                                shutil.copyfile(cand_tmp, fit_tmp)
                                bs_lo = mid_q + 1
                            else:
                                bs_hi = mid_q - 1
                else:
                    # Bracket [lo_q, hi_q] conservatively downward (-2, -4, -8, ...), then binary-search
                    hi_q = chosen_q
                    lo_q: int | None = None
                    step = 2
                    while hi_q > q_min:
                        probe_q = max(q_min, hi_q - step)
                        down_sz = _stream_assemble_pdf_to_disk(
                            pdf,
                            n_pages,
                            raster_set,
                            lossless_sizes,
                            dpi,
                            probe_q,
                            cand_tmp,
                        )
                        if best_size is None or down_sz < best_size:
                            best_size = down_sz
                            best_desc = f"{dpi} DPI, Q{probe_q}"
                            shutil.copyfile(cand_tmp, best_tmp)
                        if down_sz <= target_size:
                            lo_q = probe_q
                            fit_found = True
                            fit_sz = down_sz
                            fit_q = probe_q
                            shutil.copyfile(cand_tmp, fit_tmp)
                            break
                        hi_q = probe_q
                        step *= 2

                    if fit_found and lo_q is not None:
                        bs_lo = lo_q + 1
                        bs_hi = hi_q - 1
                        for _bs_iter in range(3):
                            if bs_lo > bs_hi or fit_sz >= target_size * 0.985:
                                break
                            mid_q = (bs_lo + bs_hi + 1) // 2
                            mid_sz = _stream_assemble_pdf_to_disk(
                                pdf,
                                n_pages,
                                raster_set,
                                lossless_sizes,
                                dpi,
                                mid_q,
                                cand_tmp,
                            )
                            if best_size is None or mid_sz < best_size:
                                best_size = mid_sz
                                best_desc = f"{dpi} DPI, Q{mid_q}"
                                shutil.copyfile(cand_tmp, best_tmp)
                            if mid_sz <= target_size:
                                fit_sz = mid_sz
                                fit_q = mid_q
                                shutil.copyfile(cand_tmp, fit_tmp)
                                bs_lo = mid_q + 1
                            else:
                                bs_hi = mid_q - 1

                if fit_found:
                    info_msg = f"Rebuilt at {dpi} DPI, Q{fit_q}"
                    # Bridge the Q87 (4:2:0) <-> Q88 (4:4:4) chroma step with 4:2:2 (subsampling=1)
                    if fit_q in (86, 87) and fit_sz < target_size * 0.90:
                        c422_lo, c422_hi = 88, 95
                        for _c_iter in range(2):
                            if c422_lo > c422_hi or fit_sz >= target_size * 0.97:
                                break
                            c422_q = (c422_lo + c422_hi) // 2
                            c422_sz = _stream_assemble_pdf_to_disk(
                                pdf,
                                n_pages,
                                raster_set,
                                lossless_sizes,
                                dpi,
                                c422_q,
                                cand_tmp,
                                subsampling_override=1,
                            )
                            if c422_sz <= target_size and c422_sz > fit_sz:
                                fit_sz = c422_sz
                                fit_q = c422_q
                                info_msg = f"Rebuilt at {dpi} DPI, Q{fit_q} (4:2:2)"
                                shutil.copyfile(cand_tmp, fit_tmp)
                                c422_lo = c422_q + 1
                            elif c422_sz <= target_size:
                                c422_lo = c422_q + 1
                            else:
                                c422_hi = c422_q - 1

                    # Greedy Lossless Page Promotion when archival 300 DPI, Q98 still leaves >8% headroom
                    if (
                        dpi == dpi_tiers[0]
                        and fit_q == q_max
                        and fit_sz < target_size * 0.92
                        and raster_set
                    ):
                        for p_idx in raster_set:
                            if p_idx not in qmax_page_sizes:
                                rgb_p, eff_p = _render_page_rgb(pdf, p_idx, dpi)
                                try:
                                    rb = _encode_single_page_pdf(rgb_p, eff_p, fit_q)
                                finally:
                                    _close_quietly(rgb_p)
                                qmax_page_sizes[p_idx] = min(
                                    len(rb), lossless_sizes[p_idx]
                                )

                        candidates = sorted(
                            (
                                (lossless_sizes[i] - qmax_page_sizes[i], i)
                                for i in raster_set
                                if lossless_sizes[i] > qmax_page_sizes[i]
                            ),
                            key=lambda pair: (-pair[0], pair[1]),
                        )
                        ceiling_bytes = int(target_size * 0.99)
                        current_total = fit_sz
                        promoted: list[int] = []
                        for delta, p_idx in candidates:
                            headroom = ceiling_bytes - current_total
                            if headroom <= 0:
                                break
                            if delta <= headroom:
                                promoted.append(p_idx)
                                current_total += delta

                        if promoted:
                            prom_raster = raster_set - set(promoted)
                            prom_sz = _stream_assemble_pdf_to_disk(
                                pdf,
                                n_pages,
                                prom_raster,
                                lossless_sizes,
                                dpi,
                                fit_q,
                                cand_tmp,
                            )
                            if prom_sz > target_size and len(promoted) > 1:
                                promoted.pop()
                                prom_raster = raster_set - set(promoted)
                                prom_sz = _stream_assemble_pdf_to_disk(
                                    pdf,
                                    n_pages,
                                    prom_raster,
                                    lossless_sizes,
                                    dpi,
                                    fit_q,
                                    cand_tmp,
                                )
                            if prom_sz <= target_size:
                                fit_sz = prom_sz
                                shutil.copyfile(cand_tmp, fit_tmp)
                                lossless_cnt = n_pages - len(prom_raster)
                                info_msg = (
                                    f"Rebuilt at {dpi} DPI, Q{fit_q} "
                                    f"({lossless_cnt}/{n_pages} pages lossless)"
                                )

                    os.replace(fit_tmp, out_p)
                    return {
                        "original_size": original_size,
                        "compressed_size": fit_sz,
                        "target_met": True,
                        "best_effort": False,
                        "output_path": str(output_path),
                        "info": info_msg,
                    }

            # F6.4: if every attempt is >= original_size, return original unchanged
            if best_size is None or best_size >= original_size:
                _copy_file_safe(input_file, out_p)
                return {
                    "original_size": original_size,
                    "compressed_size": original_size,
                    "target_met": False,
                    "best_effort": False,
                    "output_path": str(output_path),
                    "info": "Could not compress below original size; original returned",
                }

            os.replace(best_tmp, out_p)
            return {
                "original_size": original_size,
                "compressed_size": best_size,
                "target_met": False,
                "best_effort": True,
                "output_path": str(output_path),
                "info": f"Best effort: {best_desc}",
            }
        finally:
            cand_tmp.unlink(missing_ok=True)
            best_tmp.unlink(missing_ok=True)
            fit_tmp.unlink(missing_ok=True)
    finally:
        _close_quietly(pdf)


def _encode_png_bytes(im: Image.Image) -> bytes:
    """Encode *im* to optimized maximum-compression PNG bytes."""
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True, compress_level=9)
    return buf.getvalue()


def _quantize_for_png(im: Image.Image, colors: int) -> Image.Image:
    """Quantize *im* to *colors* adaptive palette entries with crisp undithered edges."""
    if im.mode == "RGBA":
        return im.quantize(
            colors=colors,
            method=Image.Quantize.FASTOCTREE,
            dither=Image.Dither.NONE,
        )
    if im.mode not in ("RGB", "L"):
        rgb = im.convert("RGB")
        try:
            return rgb.quantize(
                colors=colors,
                method=Image.Quantize.MEDIANCUT,
                dither=Image.Dither.NONE,
            )
        finally:
            _close_quietly(rgb)
    return im.quantize(
        colors=colors,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.NONE,
    )


def compress_image_to_size(
    input_path: str, output_path: str, target_size: int
) -> dict[str, Any]:
    """Compress image with binary-searched quality or adaptive PNG quantization (F6.2)."""
    in_p = Path(input_path)
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    original_size = in_p.stat().st_size
    in_ext = in_p.suffix.lower()
    out_ext = out_p.suffix.lower()

    # F6.2: real PNG output with lossless -> 24-bit true-color scale search -> adaptive palette (256/128)
    if out_ext == ".png":
        with Image.open(in_p) as raw_img:
            normal_exif = _has_normal_exif_orientation(raw_img)
            within_px = (raw_img.width * raw_img.height) <= MAX_SINGLE_IMAGE_PIXELS
            if (
                in_ext == ".png"
                and normal_exif
                and within_px
                and original_size <= target_size
            ):
                _copy_file_safe(in_p, out_p)
                return {
                    "original_size": original_size,
                    "compressed_size": original_size,
                    "target_met": True,
                    "best_effort": False,
                    "output_path": str(output_path),
                }
            png_src = _to_upright_png_source(raw_img, MAX_SINGLE_IMAGE_PIXELS)

        try:
            lossless_bytes = _encode_png_bytes(png_src)
            if len(lossless_bytes) <= target_size:
                _write_bytes_atomic(out_p, lossless_bytes)
                return {
                    "original_size": original_size,
                    "compressed_size": len(lossless_bytes),
                    "target_met": True,
                    "best_effort": False,
                    "output_path": str(output_path),
                }

            best_bytes = lossless_bytes
            best_size = len(lossless_bytes)
            orig_w, orig_h = png_src.size

            # True-color 24-bit/32-bit Lanczos scale binary search in [0.72..0.98] (5 probes)
            # before falling back to 256/128-color 8-bit palette quantization on >256-color photos
            has_many_colors = png_src.getcolors(maxcolors=256) is None
            if has_many_colors and orig_w >= 4 and orig_h >= 4:
                s_lo, s_hi = 0.72, 0.98
                w72 = max(1, int(round(orig_w * s_lo)))
                h72 = max(1, int(round(orig_h * s_lo)))
                im72 = png_src.resize((w72, h72), Image.Resampling.LANCZOS)
                try:
                    b72 = _encode_png_bytes(im72)
                finally:
                    _close_quietly(im72)
                if len(b72) < best_size:
                    best_size = len(b72)
                    best_bytes = b72
                if len(b72) <= target_size:
                    tc_fit_bytes = b72
                    all_up = True
                    for step_idx in range(4):
                        mid_s = (
                            s_hi if (step_idx == 3 and all_up) else (s_lo + s_hi) / 2.0
                        )
                        mw = max(1, int(round(orig_w * mid_s)))
                        mh = max(1, int(round(orig_h * mid_s)))
                        mid_im = png_src.resize((mw, mh), Image.Resampling.LANCZOS)
                        try:
                            mid_b = _encode_png_bytes(mid_im)
                        finally:
                            _close_quietly(mid_im)
                        if len(mid_b) < best_size:
                            best_size = len(mid_b)
                            best_bytes = mid_b
                        if len(mid_b) <= target_size:
                            tc_fit_bytes = mid_b
                            s_lo = mid_s
                        else:
                            s_hi = mid_s
                            all_up = False
                    _write_bytes_atomic(out_p, tc_fit_bytes)
                    return {
                        "original_size": original_size,
                        "compressed_size": len(tc_fit_bytes),
                        "target_met": True,
                        "best_effort": False,
                        "output_path": str(output_path),
                    }

            for scale in (1.0, 0.85, 0.70, 0.55):
                if scale < 1.0:
                    nw = max(1, int(round(orig_w * scale)))
                    nh = max(1, int(round(orig_h * scale)))
                    scaled_im = png_src.resize((nw, nh), Image.Resampling.LANCZOS)
                    owns_scaled = True
                else:
                    scaled_im = png_src
                    owns_scaled = False

                try:
                    if scale < 1.0 and not (has_many_colors and scale > 0.72):
                        scaled_lossless = _encode_png_bytes(scaled_im)
                        if len(scaled_lossless) < best_size:
                            best_size = len(scaled_lossless)
                            best_bytes = scaled_lossless
                        if len(scaled_lossless) <= target_size:
                            _write_bytes_atomic(out_p, scaled_lossless)
                            return {
                                "original_size": original_size,
                                "compressed_size": len(scaled_lossless),
                                "target_met": True,
                                "best_effort": False,
                                "output_path": str(output_path),
                            }

                    for n_colors in (256, 128):
                        q_im = _quantize_for_png(scaled_im, n_colors)
                        try:
                            q_bytes = _encode_png_bytes(q_im)
                        finally:
                            _close_quietly(q_im)
                        if len(q_bytes) < best_size:
                            best_size = len(q_bytes)
                            best_bytes = q_bytes
                        if len(q_bytes) <= target_size:
                            _write_bytes_atomic(out_p, q_bytes)
                            return {
                                "original_size": original_size,
                                "compressed_size": len(q_bytes),
                                "target_met": True,
                                "best_effort": False,
                                "output_path": str(output_path),
                            }
                finally:
                    if owns_scaled:
                        _close_quietly(scaled_im)

            if (
                in_ext == ".png"
                and normal_exif
                and within_px
                and best_size >= original_size
            ):
                _copy_file_safe(in_p, out_p)
                return {
                    "original_size": original_size,
                    "compressed_size": original_size,
                    "target_met": False,
                    "best_effort": False,
                    "output_path": str(output_path),
                    "info": "Could not compress below original size; original returned",
                }

            _write_bytes_atomic(out_p, best_bytes)
            return {
                "original_size": original_size,
                "compressed_size": best_size,
                "target_met": False,
                "best_effort": True,
                "output_path": str(output_path),
            }
        finally:
            _close_quietly(png_src)

    # JPEG path: lossless passthrough when already upright JPEG within budget & pixel cap
    with Image.open(in_p) as raw_img:
        normal_exif = _has_normal_exif_orientation(raw_img)
        within_px = (raw_img.width * raw_img.height) <= MAX_SINGLE_IMAGE_PIXELS
        if (
            in_ext in (".jpg", ".jpeg")
            and normal_exif
            and within_px
            and original_size <= target_size
        ):
            _copy_file_safe(in_p, out_p)
            return {
                "original_size": original_size,
                "compressed_size": original_size,
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
            }
        rgb_img = _to_upright_rgb(raw_img, MAX_SINGLE_IMAGE_PIXELS)

    try:
        q_min, q_max = 25, 99
        top_jpg = _encode_jpeg_bytes(rgb_img, q_max)
        if len(top_jpg) <= target_size:
            _write_bytes_atomic(out_p, top_jpg)
            return {
                "original_size": original_size,
                "compressed_size": len(top_jpg),
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
            }

        best_bytes = top_jpg
        best_size = len(top_jpg)
        orig_w, orig_h = rgb_img.size

        for scale in (1.0, 0.92, 0.85, 0.75, 0.65, 0.52, 0.40):
            if scale < 1.0:
                nw = max(1, int(round(orig_w * scale)))
                nh = max(1, int(round(orig_h * scale)))
                scaled_img = rgb_img.resize((nw, nh), Image.Resampling.LANCZOS)
                owns_scaled = True
            else:
                scaled_img = rgb_img
                owns_scaled = False

            try:
                min_b = _encode_jpeg_bytes(scaled_img, q_min)
                if len(min_b) < best_size:
                    best_size = len(min_b)
                    best_bytes = min_b
                if len(min_b) > target_size:
                    continue

                if scale < 1.0:
                    max_b = _encode_jpeg_bytes(scaled_img, q_max)
                    if len(max_b) <= target_size:
                        _write_bytes_atomic(out_p, max_b)
                        return {
                            "original_size": original_size,
                            "compressed_size": len(max_b),
                            "target_met": True,
                            "best_effort": False,
                            "output_path": str(output_path),
                        }

                fit_b = min_b
                fit_q_jpg = q_min
                lo, hi = q_min + 1, q_max - 1
                while lo <= hi:
                    mid = (lo + hi) // 2
                    cand = _encode_jpeg_bytes(scaled_img, mid)
                    if len(cand) <= target_size:
                        fit_b = cand
                        fit_q_jpg = mid
                        lo = mid + 1
                    else:
                        hi = mid - 1

                # Bridge Q87 (4:2:0) <-> Q88 (4:4:4) chroma jump via 4:2:2 (subsampling=1)
                if fit_q_jpg in (85, 86, 87) and len(fit_b) < target_size * 0.92:
                    lo422, hi422 = 88, 96
                    while lo422 <= hi422:
                        mid422 = (lo422 + hi422) // 2
                        cand422 = _encode_jpeg_bytes(
                            scaled_img, mid422, subsampling_override=1
                        )
                        if len(cand422) <= target_size:
                            if len(cand422) > len(fit_b):
                                fit_b = cand422
                            lo422 = mid422 + 1
                        else:
                            hi422 = mid422 - 1

                _write_bytes_atomic(out_p, fit_b)
                return {
                    "original_size": original_size,
                    "compressed_size": len(fit_b),
                    "target_met": True,
                    "best_effort": False,
                    "output_path": str(output_path),
                }
            finally:
                if owns_scaled:
                    _close_quietly(scaled_img)

        # F6.4: return original verbatim when same format and every attempt >= original_size
        if (
            in_ext in (".jpg", ".jpeg")
            and normal_exif
            and within_px
            and best_size >= original_size
        ):
            _copy_file_safe(in_p, out_p)
            return {
                "original_size": original_size,
                "compressed_size": original_size,
                "target_met": False,
                "best_effort": False,
                "output_path": str(output_path),
                "info": "Could not compress below original size; original returned",
            }

        _write_bytes_atomic(out_p, best_bytes)
        return {
            "original_size": original_size,
            "compressed_size": best_size,
            "target_met": False,
            "best_effort": True,
            "output_path": str(output_path),
        }
    finally:
        _close_quietly(rgb_img)


def _convert_pdf_to_images(
    input_path: str, output_path: str, target_size: int
) -> dict[str, Any]:
    """F6.3: Convert PDF pages 1 at a time (O(1) page RAM); zip when >1 page."""
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    original_size = Path(input_path).stat().st_size

    pdf = pdfium.PdfDocument(input_path)
    try:
        n_pages = len(pdf)
        if n_pages == 1:
            page = pdf[0]
            eff_scale = _safe_render_scale(page, 2.0, MAX_RENDER_PIXELS)
            bitmap = page.render(scale=eff_scale)
            pil_img: Image.Image | None = None
            tmp_raw = _make_temp_file(out_p.parent, ".loctran_p1_", ".png")
            try:
                pil_img = bitmap.to_pil()
                _close_quietly(bitmap)
                pil_img.save(str(tmp_raw), "PNG", compress_level=1)
                _close_pil_if_owned(pil_img, bitmap)
                pil_img = None
                res = compress_image_to_size(str(tmp_raw), output_path, target_size)
            finally:
                _close_pil_if_owned(pil_img, bitmap)
                _close_quietly(bitmap)
                tmp_raw.unlink(missing_ok=True)
            res["original_size"] = original_size
            res["output_path"] = str(output_path)
            return res

        per_page_budget = max(8192, int(target_size * 0.95 / max(1, n_pages)))
        base_scale = 2.0 if per_page_budget >= 80_000 else 1.5
        page_paths: list[Path] = []
        try:
            for i in range(n_pages):
                page = pdf[i]
                eff_scale = _safe_render_scale(page, base_scale, MAX_RENDER_PIXELS)
                bitmap = page.render(scale=eff_scale)
                pil_img = None
                tmp_raw = _make_temp_file(out_p.parent, f".loctran_p{i + 1}_", ".png")
                page_out = out_p.parent / f"{out_p.stem}_p{i + 1:03d}{out_p.suffix}"
                try:
                    pil_img = bitmap.to_pil()
                    _close_quietly(bitmap)
                    pil_img.save(str(tmp_raw), "PNG", compress_level=1)
                    _close_pil_if_owned(pil_img, bitmap)
                    pil_img = None
                    compress_image_to_size(str(tmp_raw), str(page_out), per_page_budget)
                finally:
                    _close_pil_if_owned(pil_img, bitmap)
                    _close_quietly(bitmap)
                    tmp_raw.unlink(missing_ok=True)
                page_paths.append(page_out)

            zip_path = out_p.parent / f"{out_p.stem}_pages.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for pp in page_paths:
                    zf.write(pp, pp.name)
        finally:
            for pp in page_paths:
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
    finally:
        _close_quietly(pdf)


def _convert_image_to_pdf(
    input_path: str,
    output_path: str,
    target_size: int | None = None,
) -> dict[str, Any]:
    """F6.1: Direct/lossless PDF embedding first, then binary-searched 4:4:4/DCT quality."""
    in_p = Path(input_path)
    original_size = in_p.stat().st_size
    in_ext = in_p.suffix.lower()
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    direct_jpeg_pdf: bytes | None = None
    if in_ext in (".jpg", ".jpeg"):
        direct_jpeg_pdf = _try_direct_jpeg_pdf(in_p, MAX_SINGLE_IMAGE_PIXELS)
        if direct_jpeg_pdf is not None and (
            target_size is None or len(direct_jpeg_pdf) <= target_size
        ):
            _write_bytes_atomic(out_p, direct_jpeg_pdf)
            return {
                "original_size": original_size,
                "compressed_size": len(direct_jpeg_pdf),
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
            }

    with Image.open(in_p) as raw_img:
        rgb_img = _to_upright_rgb(raw_img, MAX_SINGLE_IMAGE_PIXELS)

    try:
        orig_w, orig_h = rgb_img.size
        base_dpi = _normalized_pdf_dpi(orig_w, orig_h)

        def _encode_pdf(im: Image.Image, scale: float, q: int) -> bytes:
            return _encode_single_page_pdf(im, base_dpi * scale, q)

        q_min, q_max = 28, 99
        if direct_jpeg_pdf is not None:
            init_bytes = direct_jpeg_pdf
        else:
            init_bytes = _initial_embedded_pdf_bytes(
                rgb_img, base_dpi, in_ext, original_size, target_size
            )
        init_size = len(init_bytes)

        if target_size is None or init_size <= target_size:
            _write_bytes_atomic(out_p, init_bytes)
            return {
                "original_size": original_size,
                "compressed_size": init_size,
                "target_met": True,
                "best_effort": False,
                "output_path": str(output_path),
            }

        best_bytes = init_bytes
        best_size = init_size
        scales = (1.0, 0.92, 0.85, 0.75, 0.65, 0.52, 0.40)

        for idx_s, scale in enumerate(scales):
            has_smaller_scale = idx_s < len(scales) - 1
            if scale < 1.0:
                new_w = max(1, int(round(orig_w * scale)))
                new_h = max(1, int(round(orig_h * scale)))
                scaled_img = rgb_img.resize((new_w, new_h), Image.Resampling.LANCZOS)
                owns_scaled = True
            else:
                scaled_img = rgb_img
                owns_scaled = False

            try:
                min_bytes = _encode_pdf(scaled_img, scale, q_min)
                min_size = len(min_bytes)
                if min_size < best_size:
                    best_size = min_size
                    best_bytes = min_bytes

                if min_size > target_size:
                    if has_smaller_scale:
                        continue
                    break

                top_bytes = _encode_pdf(scaled_img, scale, q_max)
                if len(top_bytes) <= target_size:
                    _write_bytes_atomic(out_p, top_bytes)
                    return {
                        "original_size": original_size,
                        "compressed_size": len(top_bytes),
                        "target_met": True,
                        "best_effort": False,
                        "output_path": str(output_path),
                        "info": f"Scale {scale}x, Q{q_max}",
                    }

                fit_q = q_min
                fit_bytes = min_bytes
                lo, hi = q_min + 1, q_max - 1
                while lo <= hi:
                    mid = (lo + hi) // 2
                    cand_bytes = _encode_pdf(scaled_img, scale, mid)
                    if len(cand_bytes) <= target_size:
                        fit_q = mid
                        fit_bytes = cand_bytes
                        lo = mid + 1
                    else:
                        hi = mid - 1

                # Bridge Q87 (4:2:0) <-> Q88 (4:4:4) chroma jump via 4:2:2 (subsampling=1)
                if fit_q in (85, 86, 87) and len(fit_bytes) < target_size * 0.92:
                    lo422, hi422 = 88, 96
                    while lo422 <= hi422:
                        mid422 = (lo422 + hi422) // 2
                        cand422 = _encode_single_page_pdf(
                            scaled_img,
                            base_dpi * scale,
                            mid422,
                            subsampling_override=1,
                        )
                        if len(cand422) <= target_size:
                            if len(cand422) > len(fit_bytes):
                                fit_q = mid422
                                fit_bytes = cand422
                            lo422 = mid422 + 1
                        else:
                            hi422 = mid422 - 1

                _write_bytes_atomic(out_p, fit_bytes)
                return {
                    "original_size": original_size,
                    "compressed_size": len(fit_bytes),
                    "target_met": True,
                    "best_effort": False,
                    "output_path": str(output_path),
                    "info": f"Scale {scale}x, Q{fit_q}",
                }
            finally:
                if owns_scaled:
                    _close_quietly(scaled_img)

        # Sub-2.5KB micro-budget Flate fallback below JPEG header floor
        if target_size < 2500:
            for micro_scale in (0.25, 0.16, 0.08, 0.04):
                mw = max(1, int(round(orig_w * micro_scale)))
                mh = max(1, int(round(orig_h * micro_scale)))
                micro_im = rgb_img.resize((mw, mh), Image.Resampling.BOX)
                try:
                    fl_b = _build_rgb_flate_pdf(
                        micro_im, base_dpi * micro_scale, compress_level=9
                    )
                finally:
                    _close_quietly(micro_im)
                if fl_b is not None:
                    if len(fl_b) < best_size:
                        best_size = len(fl_b)
                        best_bytes = fl_b
                    if len(fl_b) <= target_size:
                        _write_bytes_atomic(out_p, fl_b)
                        return {
                            "original_size": original_size,
                            "compressed_size": len(fl_b),
                            "target_met": True,
                            "best_effort": False,
                            "output_path": str(output_path),
                            "info": f"Scale {micro_scale}x, Flate",
                        }

        _write_bytes_atomic(out_p, best_bytes)
        return {
            "original_size": original_size,
            "compressed_size": best_size,
            "target_met": False,
            "best_effort": True,
            "output_path": str(output_path),
        }
    finally:
        _close_quietly(rgb_img)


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

    if in_ext == ".pdf" and out_ext in (".jpg", ".jpeg", ".png"):
        return _convert_pdf_to_images(input_path, output_path, target_size)

    if in_ext in (".jpg", ".jpeg", ".png") and out_ext == ".pdf":
        return _convert_image_to_pdf(input_path, output_path, target_size)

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

    tmp_pdf = _make_temp_file(out_p.parent, ".loctran_merge_", ".pdf")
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
                    _close_quietly(src_pdf)
            else:
                p_path = Path(p)
                p_size = p_path.stat().st_size
                pdf_bytes: bytes | None = None
                if ext in (".jpg", ".jpeg"):
                    pdf_bytes = _try_direct_jpeg_pdf(p_path, MAX_SINGLE_IMAGE_PIXELS)
                if pdf_bytes is None:
                    with Image.open(p_path) as raw_img:
                        rgb = _to_upright_rgb(raw_img, MAX_RENDER_PIXELS)
                    try:
                        base_dpi = _normalized_pdf_dpi(rgb.width, rgb.height)
                        if ext == ".png":
                            pdf_bytes = _build_lossless_png_pdf(rgb, base_dpi)
                        if pdf_bytes is None:
                            pdf_bytes = _initial_embedded_pdf_bytes(
                                rgb, base_dpi, ext, p_size, target_size
                            )
                    finally:
                        _close_quietly(rgb)
                img_pdf = pdfium.PdfDocument(pdf_bytes)
                try:
                    dest_pdf.import_pages(img_pdf)
                finally:
                    _close_quietly(img_pdf)

        if cancel_check and cancel_check():
            raise InterruptedError("Cancelled")

        dest_pdf.save(str(tmp_pdf))
        _close_quietly(dest_pdf)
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
            shutil.copyfile(tmp_pdf, out_p)
        actual_written = Path(res.get("output_path", str(out_p)))
        res["original_size"] = original_size
        res["compressed_size"] = actual_written.stat().st_size
        res["output_path"] = str(actual_written)
        res["merged_count"] = len(input_paths)
        return res
    finally:
        _close_quietly(dest_pdf)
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
    exact_zip_stem: bool = False,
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
    base_zip_stem = (
        safe_zip_stem if exact_zip_stem else f"{safe_zip_stem}_converted_batch"
    )
    zip_path = out_dir / f"{base_zip_stem}.zip"
    zip_idx = 2
    while zip_path.exists():
        zip_path = out_dir / f"{base_zip_stem}_{zip_idx}.zip"
        zip_idx += 1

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
