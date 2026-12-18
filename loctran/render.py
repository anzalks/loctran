from __future__ import annotations

from collections import Counter
import html as _html
from pathlib import Path
from typing import Any, cast
import unicodedata

__all__ = ["get_overlay_html"]

_TESSERACT_FUDGE = (
    0.85  # cap-height correction for Tesseract boxes (include descenders)
)
_DIGITAL_FUDGE = 0.90  # tight digital boxes; less correction needed
_CHAR_WIDTH_FACTOR = 0.55  # average char-width / font-size ratio

# Extended font stack: Latin + CJK + Indic + Arabic (F2.6)
_FONT_STACK = (
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "'Noto Sans', 'Noto Sans Devanagari', 'Hiragino Sans', 'Yu Gothic', "
    "'Nirmala UI', 'Kohinoor Devanagari', 'Geeza Pro', 'Arial Unicode MS', sans-serif"
)

_NARROW_ASCII = frozenset(" iIl1|.,:;!'`")


def _estimate_text_em_width(text: str) -> float:
    """Estimate visual line width in font ``em`` units across Unicode scripts."""
    em = 0.0
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Me", "Cf"):
            continue
        if cat == "Mc":
            em += 0.34
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            em += 1.02
        elif ch in _NARROW_ASCII:
            em += 0.32
        elif ("A" <= ch <= "Z") or ch in "mw@%":
            em += 0.72
        else:
            em += 0.62
    return em


def _is_rtl_text(text: str) -> bool:
    """Return True when strong RTL characters (Arabic/Hebrew/Thaana) dominate *text*."""
    rtl = 0
    ltr = 0
    for ch in text:
        bidi = unicodedata.bidirectional(ch)
        if bidi in ("R", "AL"):
            rtl += 1
        elif bidi == "L":
            ltr += 1
    return rtl > 0 and rtl >= ltr


def _load_rgb_image(img_source: Any) -> tuple[Any | None, bool]:
    """Resolve *img_source* (filesystem path or open PIL Image) to an RGB Image.

    Returns ``(rgb_image_or_none, should_close)``.
    """
    try:
        if hasattr(img_source, "crop") and hasattr(img_source, "size"):
            if getattr(img_source, "mode", None) == "RGB":
                return img_source, False
            return img_source.convert("RGB"), True

        from PIL import Image as _Img  # type: ignore

        p = Path(img_source)
        if not p.exists():
            return None, False
        with _Img.open(p) as im:
            return im.convert("RGB"), True
    except Exception:
        return None, False


def _sample_bg_with_rgb(
    img_source: Any,
    bbox: list | tuple,
) -> tuple[str, str, tuple[int, int, int] | None]:
    """Sample perimeter pixels around *bbox*, returning ``(bg_css, text_css, rgb)``."""
    rgb_im, should_close = _load_rgb_image(img_source)
    if rgb_im is None:
        return "white", "#1a1a2e", None
    try:
        iw, ih = rgb_im.size
        x0, y0 = int(bbox[0]), int(bbox[1])
        x1, y1 = x0 + int(bbox[2]), y0 + int(bbox[3])
        m = 4
        region = rgb_im.crop(
            (max(0, x0 - m), max(0, y0 - m), min(iw, x1 + m), min(ih, y1 + m))
        )
        pix = region.load()
        if pix is None:
            return "white", "#1a1a2e", None
        rw, rh = region.size
        if rw <= 0 or rh <= 0:
            return "white", "#1a1a2e", None
        edge_pixels = []
        for x in range(rw):
            edge_pixels.extend([pix[x, 0], pix[x, rh - 1]])
        for y in range(1, rh - 1):
            edge_pixels.extend([pix[0, y], pix[rw - 1, y]])
        if not edge_pixels:
            return "white", "#1a1a2e", None

        most_common = Counter(edge_pixels).most_common(1)[0][0]
        r, g, b = cast("tuple[int, int, int]", most_common)
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        text_css = "#000" if luminance > 0.5 else "#fff"
        return f"rgb({r},{g},{b})", text_css, (r, g, b)
    except Exception:
        return "white", "#1a1a2e", None
    finally:
        if should_close:
            try:
                rgb_im.close()
            except Exception:
                pass


def _sample_bg(
    img_source: Any,
    bbox: list | tuple,
    width: float,
    height: float,
) -> tuple[str, str]:
    """Sample pixels just outside *bbox* to derive background + text colour (F2.7).

    *img_source* may be an already-decoded ``PIL.Image.Image`` or a ``str | Path``.
    Returns ``(bg_css, text_css)``.  Falls back to white/dark on any error.
    """
    bg_css, text_css, _ = _sample_bg_with_rgb(img_source, bbox)
    return bg_css, text_css


def get_overlay_html(
    width: float,
    height: float,
    image_url: str,
    segments: list[dict[str, Any]],
    img_path: str | Path | Any | None = None,
) -> str:
    """Build an HTML overlay that places translated text boxes over the page image.

    Args:
        width: Image width in pixels.
        height: Image height in pixels.
        image_url: Relative URL/path for the ``<img>`` src.
        segments: Segment dicts with 'bbox', 'text', optional 'translation', 'method',
            'min_word_height'.
        img_path: Optional filesystem path (or open PIL Image) used to sample
            background colour once per page for all boxes (F2.7).  Omit to use white.

    Returns:
        Self-contained HTML snippet (no external deps).
    """
    aspect_ratio = width / height if height > 0 else 1
    escaped_url = _html.escape(image_url, quote=True)

    parts: list[str] = [
        '<div class="overlay-container" style="position: relative; display: inline-block;'
        ' container-type: inline-size; width: 100%;">',
        f'  <img src="{escaped_url}" style="display: block; width: 100%; height: auto;"'
        ' loading="lazy">',
    ]

    # Pre-filter renderable segments so neighbor-safe geometry ignores skipped items
    renderable: list[dict[str, Any]] = []
    for s in segments:
        bbox = s.get("bbox")
        if not bbox:
            continue
        translation = (s.get("translation") or "").strip()
        original_text = (s.get("text") or "").strip()
        is_translated = bool(translation)

        if not is_translated and not original_text:
            continue  # completely empty — nothing to render

        if not is_translated and s.get("redistributed_empty"):
            continue  # absorbed into earlier paragraph segment during redistribution

        raw_x0 = float(bbox[0])
        raw_y0 = float(bbox[1])
        raw_w = float(bbox[2])
        raw_h = float(bbox[3])
        raw_x1 = raw_x0 + raw_w
        raw_y1 = raw_y0 + raw_h
        raw_height_p = (raw_h / height) * 100 if height > 0 else 0.0
        raw_width_p = (raw_w / width) * 100 if width > 0 else 0.0

        method = s.get("method", "Tesseract")
        is_full_page_ocr = method == "AI OCR (Page)" or (
            s.get("min_word_height") is None
            and s.get("font_px") is None
            and raw_height_p >= 90
        )

        line_count = int(s.get("line_count") or 1)
        line_h_ref = float(s.get("min_word_height") or s.get("font_px") or raw_h)
        is_single_line = line_count <= 1 and (
            line_h_ref <= 0 or raw_h <= 1.9 * line_h_ref
        )

        # Cap extreme single-line vertical box outliers (>2.2x font height)
        # to 1.5x font height before computing neighbor-safe vertical clearance.
        base_y0, base_y1 = raw_y0, raw_y1
        if (
            not is_full_page_ocr
            and s.get("font_px") is not None
            and width > 0
            and height > 0
            and is_single_line
        ):
            raw_font_px = float(s["font_px"])
            if raw_h > raw_font_px * 2.2:
                expected_h = raw_font_px * 1.5
                mid_y = (raw_y0 + raw_y1) / 2.0
                base_y0 = mid_y - expected_h / 2.0
                base_y1 = mid_y + expected_h / 2.0

        alnum_t = "".join(c for c in translation if c.isalnum()).casefold()
        alnum_o = "".join(c for c in original_text if c.isalnum()).casefold()
        is_same_lang = bool(s.get("same_lang")) or (
            img_path is not None
            and is_translated
            and (
                (
                    " ".join(translation.split()).casefold()
                    == " ".join(original_text.split()).casefold()
                )
                or (len(alnum_o) >= 4 and alnum_t == alnum_o)
            )
        )

        renderable.append(
            {
                "seg": s,
                "bbox": bbox,
                "translation": translation,
                "original_text": original_text,
                "is_translated": is_translated,
                "same_lang": is_same_lang,
                "method": method,
                "is_full_page_ocr": is_full_page_ocr,
                "is_single_line": is_single_line,
                "line_h_ref": line_h_ref,
                "raw_x0": raw_x0,
                "raw_x1": raw_x1,
                "raw_w": raw_w,
                "raw_h": raw_h,
                "raw_width_p": raw_width_p,
                "raw_height_p": raw_height_p,
                "base_y0": base_y0,
                "base_y1": base_y1,
            }
        )

    # Pass 1: compute neighbor-safe vertical clearance (Devanagari upper matras & descenders)
    for idx, item in enumerate(renderable):
        by0 = item["base_y0"]
        by1 = item["base_y1"]
        if (
            item["is_translated"]
            and not item["same_lang"]
            and not item["is_full_page_ocr"]
            and height > 0
        ):
            pad_y = max(2.0, 0.14 * item["line_h_ref"])
            scan_y = max(pad_y, 0.45 * item["line_h_ref"])
            neighbor_up = max(0.0, by0)
            neighbor_down = max(0.0, height - by1)
            rx0, rx1 = item["raw_x0"], item["raw_x1"]
            for j, other in enumerate(renderable):
                if j == idx or other["is_full_page_ocr"]:
                    continue
                if min(rx1, other["raw_x1"]) <= max(rx0, other["raw_x0"]):
                    continue
                oy0, oy1 = other["base_y0"], other["base_y1"]
                if oy1 <= by0:
                    neighbor_up = min(neighbor_up, (by0 - oy1) * 0.5)
                elif oy0 >= by1:
                    neighbor_down = min(neighbor_down, (oy0 - by1) * 0.5)
                else:
                    if oy0 < by0:
                        neighbor_up = 0.0
                    if oy1 > by1:
                        neighbor_down = 0.0
            item["y0"] = by0 - min(pad_y, neighbor_up)
            item["y1"] = by1 + min(pad_y, neighbor_down)
            item["min_safe_y0"] = by0 - min(scan_y, neighbor_up)
            item["max_safe_y1"] = by1 + min(scan_y, neighbor_down)
        else:
            item["y0"] = by0
            item["y1"] = by1
            item["min_safe_y0"] = by0
            item["max_safe_y1"] = by1

    untranslated = 0
    bg_img: Any | None = None
    bg_img_owned = False
    bg_img_attempted = False

    try:
        for idx, item in enumerate(renderable):
            s = item["seg"]
            is_translated = item["is_translated"]
            if item["same_lang"] and is_translated:
                # Already in target language: preserve native typography/logos on the
                # underlying page while keeping this bbox in renderable neighbor bounds.
                continue

            bbox = item["bbox"]
            translation = item["translation"]
            original_text = item["original_text"]
            method = item["method"]
            is_full_page_ocr = item["is_full_page_ocr"]
            is_single_line = item["is_single_line"]
            line_h_ref = item["line_h_ref"]
            raw_width_p = item["raw_width_p"]
            raw_height_p = item["raw_height_p"]

            if not is_translated:
                untranslated += 1

            # F2.3: honour min_word_height (already clamped at source by F1.11)
            effective_height_p = raw_height_p
            if s.get("min_word_height") and height > 0:
                effective_height_p = (s["min_word_height"] / height) * 100

            # F2.5: per-method cap-height fudge factor
            fudge = _DIGITAL_FUDGE if method == "Digital" else _TESSERACT_FUDGE

            # Height-based font-size candidate (cqw = % of container width)
            height_cand = (effective_height_p / aspect_ratio) * fudge

            # F2.2: width-based candidate — use measured char_width when available
            display_text = translation if is_translated else original_text
            orig_n_chars = (
                max(1, len(original_text))
                if original_text
                else max(1, len(display_text))
            )
            measured_cw = s.get("char_width")
            if measured_cw and measured_cw > 0 and width > 0:
                cw_ratio = measured_cw / (s.get("min_word_height") or measured_cw)
                width_cand = raw_width_p / (cw_ratio * orig_n_chars)
            else:
                width_cand = raw_width_p / (_CHAR_WIDTH_FACTOR * orig_n_chars)

            box_padding = "0 1px"
            eff_font_px: float | None = None
            x0, x1 = item["raw_x0"], item["raw_x1"]
            y0, y1 = item["y0"], item["y1"]

            # F2.7: background / text colour sampled once per page image
            bg_rgb: tuple[int, int, int] | None = None
            if img_path is not None:
                if not bg_img_attempted:
                    bg_img, bg_img_owned = _load_rgb_image(img_path)
                    bg_img_attempted = True
                if bg_img is not None:
                    bg_css, txt_css, bg_rgb = _sample_bg_with_rgb(bg_img, bbox)
                else:
                    bg_css, txt_css = "white", "#1a1a2e"
            else:
                bg_css, txt_css = "white", "#1a1a2e"

            # Extend vertical clearance to cover detached upper/lower glyph ink
            # (e.g. Devanagari anusvara dots, chandrabindu, reph, tall matra loops)
            # up to 0.45 * line_h_ref within the neighbor-clamped envelope.
            if (
                is_translated
                and not is_full_page_ocr
                and bg_img is not None
                and bg_rgb is not None
                and width > 0
                and height > 0
            ):
                try:
                    iw, ih = bg_img.size
                    pix = bg_img.load()
                    if pix is not None and iw > 0 and ih > 0:
                        bg_r, bg_g, bg_b = bg_rgb
                        sx0 = max(0, min(iw - 1, int(x0 * iw / width) - 2))
                        sx1 = max(sx0, min(iw - 1, int(x1 * iw / width) + 2))
                        span_cols = max(1, sx1 - sx0 + 1)

                        def _row_has_glyph_ink(py_row: int) -> bool:
                            hits = 0
                            for px_col in range(sx0, sx1 + 1):
                                pr, pg, pb = cast(
                                    "tuple[int, int, int]", pix[px_col, py_row]
                                )
                                if (
                                    max(
                                        abs(pr - bg_r),
                                        abs(pg - bg_g),
                                        abs(pb - bg_b),
                                    )
                                    > 28
                                ):
                                    hits += 1
                            if hits == 0:
                                return False
                            if hits > 0.85 * span_cols:
                                lx_o = max(0, sx0 - 16)
                                rx_o = min(iw - 1, sx1 + 16)
                                l_rgb = cast("tuple[int, int, int]", pix[lx_o, py_row])
                                r_rgb = cast("tuple[int, int, int]", pix[rx_o, py_row])
                                l_hit = lx_o < sx0 and (
                                    max(
                                        abs(l_rgb[0] - bg_r),
                                        abs(l_rgb[1] - bg_g),
                                        abs(l_rgb[2] - bg_b),
                                    )
                                    > 28
                                )
                                r_hit = rx_o > sx1 and (
                                    max(
                                        abs(r_rgb[0] - bg_r),
                                        abs(r_rgb[1] - bg_g),
                                        abs(r_rgb[2] - bg_b),
                                    )
                                    > 28
                                )
                                if l_hit or r_hit:
                                    return False
                            return True

                        min_y0 = item["min_safe_y0"]
                        top_lim = max(0, min(ih - 1, int(min_y0 * ih / height)))
                        base_top = max(
                            0, min(ih - 1, int(item["base_y0"] * ih / height))
                        )
                        for py in range(top_lim, base_top):
                            if _row_has_glyph_ink(py):
                                ink_y0 = (py * height / ih) - 2.0
                                y0 = max(min_y0, min(y0, ink_y0))
                                item["y0"] = y0
                                break

                        max_y1 = item["max_safe_y1"]
                        bot_lim = max(0, min(ih - 1, int(max_y1 * ih / height)))
                        base_bot = max(
                            0, min(ih - 1, int(item["base_y1"] * ih / height))
                        )
                        for py in range(bot_lim, base_bot, -1):
                            if _row_has_glyph_ink(py):
                                ink_y1 = ((py + 1) * height / ih) + 2.0
                                y1 = min(max_y1, max(y1, ink_y1))
                                item["y1"] = y1
                                break
                except Exception:
                    pass

            padded_h = y1 - y0

            if is_full_page_ocr:
                font_cqw = 2.0
                box_padding = "3% 4%"
            elif s.get("font_px") is not None and width > 0:
                raw_font_px = float(s["font_px"])
                if method in {"Dual-Pass OCR", "AI OCR (Segment)"}:
                    # Tesseract hOCR x_size measures full ascender-to-descender line
                    # height (~1.16x CSS em); scale to visual em height so translated
                    # text matches the source glyph size without overflowing the box.
                    eff_font_px = raw_font_px * 0.86
                    if is_single_line and padded_h > 0:
                        eff_font_px = min(eff_font_px, padded_h * 0.92)
                else:
                    eff_font_px = raw_font_px
                font_cqw = (eff_font_px / width) * 100
            else:
                if is_translated:
                    font_cqw = height_cand
                else:
                    font_cqw = min(height_cand, width_cand)
                if width > 0:
                    eff_font_px = (font_cqw / 100.0) * width

            # Pass 2: horizontal breathing room for single-line translated boxes
            disp_is_rtl = _is_rtl_text(display_text)
            orig_is_rtl = _is_rtl_text(original_text)
            text_align = "right" if disp_is_rtl else "left"
            justify_css = "flex-end" if disp_is_rtl else "flex-start"

            if is_translated and is_single_line and not is_full_page_ocr and width > 0:
                left_bound = min(x0, 0.03 * width)
                right_bound = max(x1, 0.97 * width)
                for j, other in enumerate(renderable):
                    if j == idx or other["is_full_page_ocr"]:
                        continue
                    if min(y1, other["y1"]) <= max(y0, other["y0"]):
                        continue
                    ox0, ox1 = other["raw_x0"], other["raw_x1"]
                    if ox1 <= x0:
                        left_bound = max(left_bound, min(x0, ox1 + 2.0))
                    elif ox0 >= x1:
                        right_bound = min(right_bound, max(x1, ox0 - 2.0))
                    else:
                        left_bound = x0
                        right_bound = x1

                # Detect decorative frames, table borders, or seals in bg_img
                # so horizontal expansion never paints across vertical borders.
                if bg_img is not None and bg_rgb is not None and height > 0:
                    try:
                        iw, ih = bg_img.size
                        pix = bg_img.load()
                        if pix is not None and iw > 0 and ih > 0:
                            bg_r, bg_g, bg_b = bg_rgb
                            sy0 = max(0, min(ih - 1, int(y0 * ih / height)))
                            sy1 = max(sy0, min(ih - 1, int(y1 * ih / height)))
                            start_l = min(iw - 1, int(x0 * iw / width) - 5)
                            stop_l = max(0, int(left_bound * iw / width))
                            for px in range(start_l, stop_l - 1, -1):
                                hits = 0
                                for py in range(sy0, sy1 + 1):
                                    pr, pg, pb = cast(
                                        "tuple[int, int, int]", pix[px, py]
                                    )
                                    if (
                                        max(
                                            abs(pr - bg_r),
                                            abs(pg - bg_g),
                                            abs(pb - bg_b),
                                        )
                                        > 28
                                    ):
                                        hits += 1
                                        if hits >= 2:
                                            break
                                if hits >= 2:
                                    bx = px * width / iw
                                    left_bound = max(left_bound, min(x0, bx + 8.0))
                                    break

                            start_r = max(0, int(x1 * iw / width) + 5)
                            stop_r = min(iw - 1, int(right_bound * iw / width))
                            for px in range(start_r, stop_r + 1):
                                hits = 0
                                for py in range(sy0, sy1 + 1):
                                    pr, pg, pb = cast(
                                        "tuple[int, int, int]", pix[px, py]
                                    )
                                    if (
                                        max(
                                            abs(pr - bg_r),
                                            abs(pg - bg_g),
                                            abs(pb - bg_b),
                                        )
                                        > 28
                                    ):
                                        hits += 1
                                        if hits >= 2:
                                            break
                                if hits >= 2:
                                    bx = px * width / iw
                                    right_bound = min(right_bound, max(x1, bx - 8.0))
                                    break
                    except Exception:
                        pass

                orig_cx = (x0 + x1) / 2.0
                span_w = max(1.0, right_bound - left_bound)
                span_cx = (left_bound + right_bound) / 2.0
                page_centered = (
                    item["raw_w"] < 0.75 * width
                    and abs(orig_cx - width / 2.0) <= 0.08 * width
                )
                span_centered = (
                    item["raw_w"] < 0.75 * span_w
                    and abs(orig_cx - span_cx) <= 0.08 * span_w
                    and min(x0 - left_bound, right_bound - x1) >= 0.08 * span_w
                )
                is_centered_box = page_centered or span_centered

                orig_em = max(0.5, _estimate_text_em_width(original_text))
                disp_em = _estimate_text_em_width(display_text)
                disp_est_w = disp_em * (eff_font_px or 0.0)
                prop_w = (
                    item["raw_w"] * (disp_em / orig_em) * 1.08
                    if disp_em > orig_em
                    else item["raw_w"]
                )
                target_w = max(prop_w, disp_est_w)
                extra_needed = max(0.0, target_w - item["raw_w"])

                if is_centered_box:
                    text_align = "center"
                    justify_css = "center"
                    if extra_needed > 0:
                        sym = min(
                            extra_needed / 2.0,
                            max(0.0, x0 - left_bound),
                            max(0.0, right_bound - x1),
                        )
                        x0 -= sym
                        x1 += sym
                elif extra_needed > 0:
                    left_room = max(0.0, x0 - left_bound)
                    right_room = max(0.0, right_bound - x1)
                    prefer_left = (disp_is_rtl or orig_is_rtl) and (
                        orig_is_rtl or left_room > right_room
                    )
                    if prefer_left:
                        take_l = min(extra_needed, left_room)
                        x0 -= take_l
                        rem = extra_needed - take_l
                        if rem > 0 and right_room > 0:
                            x1 += min(rem, right_room)
                    else:
                        take_r = min(extra_needed, right_room)
                        x1 += take_r
                        rem = extra_needed - take_r
                        if rem > 0 and (
                            orig_is_rtl or left_room > 2.0 * max(1.0, right_room)
                        ):
                            x0 -= min(rem, left_room)

            left_p = (x0 / width) * 100 if width > 0 else 0.0
            top_p = (y0 / height) * 100 if height > 0 else 0.0
            width_p = ((x1 - x0) / width) * 100 if width > 0 else 0.0
            height_p = ((y1 - y0) / height) * 100 if height > 0 else 0.0

            font_size_expr = f"{font_cqw:.4f}cqw"

            # F2.4: translations always wrap (client fitBox tries nowrap first on single-line)
            white_space = (
                "normal"
                if (is_translated or is_full_page_ocr)
                else (
                    "normal" if (height_p / aspect_ratio) > 1.8 * font_cqw else "nowrap"
                )
            )

            escaped_title = _html.escape(original_text, quote=True)
            escaped_body = _html.escape(display_text)

            if is_translated:
                halo = "" if is_full_page_ocr else f" box-shadow: 0 0 0 2px {bg_css};"
                box_style = f"background: {bg_css}; color: {txt_css};{halo}"
            else:
                # F2.8: untranslated segments — visible dashed outline with original text
                box_style = (
                    "background: rgba(255,255,200,0.7); "
                    "border: 1px dashed #e53e3e; "
                    "color: #744210;"
                )

            if is_full_page_ocr:
                line_height_css = "1.35"
            elif is_single_line:
                line_height_css = "1.15"
            else:
                lh_px = s.get("line_height_px")
                if not lh_px and line_h_ref > 0 and item["raw_h"] > 0:
                    est_lines = max(2, round(item["raw_h"] / line_h_ref))
                    lh_px = item["raw_h"] / est_lines
                if lh_px and eff_font_px and eff_font_px > 0:
                    lh_ratio = max(1.15, min(1.50, float(lh_px) / eff_font_px))
                    line_height_css = f"{lh_ratio:.2f}"
                else:
                    line_height_css = "1.24"

            single_attr = (
                ' data-single-line="1"'
                if (is_single_line and not is_full_page_ocr)
                else ""
            )
            parts.append(
                '  <div class="translated-box" style="'
                f"position: absolute; left: {left_p:.4f}%; top: {top_p:.4f}%; "
                f"width: {width_p:.4f}%; height: {height_p:.4f}%; "
                f"{box_style} "
                f"overflow: hidden; font-size: {font_size_expr}; "
                f"display: flex; align-items: flex-start; justify-content: {justify_css}; "
                f"text-align: {text_align}; padding: {box_padding}; box-sizing: border-box; "
                f"line-height: {line_height_css}; white-space: {white_space}; "
                f'font-family: {_FONT_STACK}; z-index: 10;"{single_attr} '
                f'title="{escaped_title}" dir="auto">'
                '<span class="translated-span" style="display: block; width: 100%; margin: auto 0;">'
                f"{escaped_body}</span></div>"
            )
    finally:
        if bg_img_owned and bg_img is not None:
            try:
                bg_img.close()
            except Exception:
                pass

    # F2.8: per-page untranslated count note
    if untranslated > 0:
        noun = "segment" if untranslated == 1 else "segments"
        note_txt = _html.escape(f"{untranslated} {noun} untranslated")
        parts.append(
            '  <div class="untranslated-note" style="position:absolute;bottom:4px;right:4px;'
            "background:rgba(255,200,0,0.85);padding:2px 6px;border-radius:3px;"
            f'font-size:11px;color:#333;">{note_txt}</div>'
        )

    parts.append("</div>")
    return "\n".join(parts)
