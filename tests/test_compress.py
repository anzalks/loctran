# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for loctran.server.compress."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _minimal_pdf(path: Path) -> Path:
    """Write a PDF-like file large enough to exceed typical target sizes."""
    path.write_bytes(b"%PDF-1.4\n" + b"0" * 2048)
    return path


# ---------------------------------------------------------------------------
# Tests: parse_size
# ---------------------------------------------------------------------------


class TestParseSize:
    @pytest.mark.parametrize(
        "text,expected",
        [
            ("1KB", 1024),
            ("1 KB", 1024),
            ("1.5 MB", int(1.5 * 1024**2)),
            ("2GB", 2 * 1024**3),
            ("512", 512),
            ("512B", 512),
        ],
    )
    def test_parses_correctly(self, text, expected):
        from loctran.server.compress import parse_size

        assert parse_size(text) == expected

    def test_invalid_raises(self):
        from loctran.server.compress import parse_size

        with pytest.raises(ValueError):
            parse_size("not_a_size")


# ---------------------------------------------------------------------------
# Tests: compress_pdf_safe
# ---------------------------------------------------------------------------


class TestCompressPdfSafe:
    def test_skips_if_already_small(self, tmp_path):
        """If input is already smaller than target, output should equal input."""
        src = tmp_path / "small.pdf"
        src.write_bytes(b"%PDF-1.4\n" + b"x" * 100)  # 109 bytes
        dst = tmp_path / "out.pdf"

        from loctran.server.compress import compress_pdf_safe

        result = compress_pdf_safe(str(src), str(dst), target_size=1024 * 1024)

        assert result["original_size"] == result["compressed_size"]
        assert dst.read_bytes() == src.read_bytes()

    def test_compress_reduces_size(self, tmp_path):
        """A large fake PDF rasterised to tiny images should be smaller afterwards."""
        src = _minimal_pdf(tmp_path / "large.pdf")
        dst = tmp_path / "out.pdf"
        original_size = src.stat().st_size

        # Stub pdfium to return a tiny image

        from PIL import Image as PILImage

        tiny = PILImage.new("RGB", (4, 4), color=(255, 255, 255))

        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_bitmap.to_pil.return_value = tiny
        fake_page.render.return_value = fake_bitmap

        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=1)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)
        fake_doc.__iter__ = MagicMock(return_value=iter([]))

        with patch("loctran.server.compress.pdfium.PdfDocument", return_value=fake_doc):
            from loctran.server.compress import compress_pdf_safe

            result = compress_pdf_safe(str(src), str(dst), target_size=50)

        assert result["compressed_size"] <= original_size
        assert result["compressed_size"] <= original_size

    def test_compress_hoists_page_render_once_per_scale(self, tmp_path):
        """compress_pdf_safe renders each PDF page once per scale (3 renders, not 9)."""
        from PIL import Image as PILImage

        src = _minimal_pdf(tmp_path / "hoist.pdf")
        dst = tmp_path / "hoist_out.pdf"

        tiny = PILImage.new("RGB", (8, 8), color=(180, 180, 180))
        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_bitmap.to_pil.return_value = tiny
        fake_page.render.return_value = fake_bitmap

        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=1)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)

        with patch("loctran.server.compress.pdfium.PdfDocument", return_value=fake_doc):
            from loctran.server.compress import compress_pdf_safe

            # target_size=1 forces evaluating all 3 scales x 3 qualities (9 combos)
            compress_pdf_safe(str(src), str(dst), target_size=1)

        assert fake_page.render.call_count == 3


# ---------------------------------------------------------------------------
# Tests: format_size
# ---------------------------------------------------------------------------


class TestFormatSize:
    def test_bytes(self):
        from loctran.server.compress import format_size

        assert "B" in format_size(512)

    def test_kilobytes(self):
        from loctran.server.compress import format_size

        result = format_size(2048)
        assert "KB" in result

    def test_megabytes(self):
        from loctran.server.compress import format_size

        result = format_size(2 * 1024 * 1024)
        assert "MB" in result

    def test_gigabytes(self):
        from loctran.server.compress import format_size

        result = format_size(2 * 1024**3)
        assert "GB" in result


# ---------------------------------------------------------------------------
# Tests: compress_image_to_size
# ---------------------------------------------------------------------------


class TestCompressImageToSize:
    def test_compresses_image(self, tmp_path):
        from PIL import Image as PILImage

        src = tmp_path / "img.jpg"
        img = PILImage.new("RGB", (100, 100), color=(128, 64, 32))
        img.save(str(src), "JPEG")
        dst = tmp_path / "out.jpg"

        from loctran.server.compress import compress_image_to_size

        result = compress_image_to_size(str(src), str(dst), target_size=1024 * 1024)
        assert dst.exists()
        assert "original_size" in result
        assert "compressed_size" in result

    def test_rgba_converted_to_rgb(self, tmp_path):
        from PIL import Image as PILImage

        src = tmp_path / "img.png"
        img = PILImage.new("RGBA", (50, 50), color=(128, 64, 32, 200))
        img.save(str(src), "PNG")
        dst = tmp_path / "out.jpg"

        from loctran.server.compress import compress_image_to_size

        result = compress_image_to_size(str(src), str(dst), target_size=1024 * 1024)
        assert dst.exists()
        assert "original_size" in result


# ---------------------------------------------------------------------------
# Tests: compress_file dispatch
# ---------------------------------------------------------------------------


class TestCompressFile:
    def test_dispatches_pdf_to_pdf(self, tmp_path):
        src = tmp_path / "in.pdf"
        src.write_bytes(b"%PDF-1.4\n" + b"x" * 100)
        dst = tmp_path / "out.pdf"

        from loctran.server.compress import compress_file

        result = compress_file(str(src), str(dst), target_size=1024 * 1024)
        # Already small — should copy unchanged
        assert result["original_size"] == result["compressed_size"]

    def test_dispatches_image_to_image(self, tmp_path):
        from PIL import Image as PILImage

        src = tmp_path / "photo.jpg"
        PILImage.new("RGB", (60, 60), color=(0, 128, 255)).save(str(src), "JPEG")
        dst = tmp_path / "out.jpg"
        from loctran.server.compress import compress_file

        result = compress_file(str(src), str(dst), target_size=1024 * 1024)
        assert dst.exists()
        assert "original_size" in result

    def test_dispatches_pdf_to_image(self, tmp_path):
        """A pdf->jpg dispatch should call compress_image_to_size."""
        from PIL import Image as PILImage

        src = tmp_path / "in.pdf"
        src.write_bytes(b"%PDF-1.4\n" + b"x" * 100)
        dst = tmp_path / "out.jpg"

        tiny = PILImage.new("RGB", (4, 4), color=(128, 128, 128))
        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_bitmap.to_pil.return_value = tiny
        fake_page.render.return_value = fake_bitmap
        fake_doc = MagicMock()
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)
        fake_doc.__len__ = MagicMock(return_value=1)

        with patch("loctran.server.compress.pdfium.PdfDocument", return_value=fake_doc):
            from loctran.server.compress import compress_file

            res = compress_file(str(src), str(dst), target_size=1024 * 1024)
        assert dst.exists()
        assert res["output_path"] == str(dst)

    def test_multipage_pdf_to_png_produces_zip(self, tmp_path):
        """Multi-page PDF -> PNG creates {stem}_pages.zip and returns its output_path."""
        import zipfile
        from PIL import Image as PILImage

        src = tmp_path / "multi.pdf"
        src.write_bytes(b"%PDF-1.4\n" + b"x" * 200)
        dst = tmp_path / "multi_compressed.png"

        tiny = PILImage.new("RGB", (6, 6), color=(64, 128, 192))
        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_bitmap.to_pil.return_value = tiny
        fake_page.render.return_value = fake_bitmap
        fake_doc = MagicMock()
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)
        fake_doc.__len__ = MagicMock(return_value=2)

        with patch("loctran.server.compress.pdfium.PdfDocument", return_value=fake_doc):
            from loctran.server.compress import compress_file

            res = compress_file(str(src), str(dst), target_size=1024 * 1024)

        expected_zip = tmp_path / "multi_compressed_pages.zip"
        assert res["output_path"] == str(expected_zip)
        assert expected_zip.exists()
        with zipfile.ZipFile(expected_zip, "r") as zf:
            assert sorted(zf.namelist()) == [
                "multi_compressed_p001.png",
                "multi_compressed_p002.png",
            ]


class TestFormatSizeTB:
    def test_terabytes(self):
        from loctran.server.compress import format_size

        result = format_size(2 * 1024**4)
        assert "TB" in result


class TestParseSizeB:
    def test_bare_B_suffix(self):
        from loctran.server.compress import parse_size

        assert parse_size("512B") == 512

    def test_invalid_B_value(self):
        from loctran.server.compress import parse_size

        with pytest.raises(ValueError):
            parse_size("xyzB")


class TestCompressPdfSafeTargetHit:
    def test_compression_that_fits_target(self, tmp_path):
        """When compressed size fits inside target_size, the early-return path is taken."""
        src = tmp_path / "large.pdf"
        src.write_bytes(b"%PDF-1.4\n" + b"0" * 2048)
        dst = tmp_path / "out.pdf"

        from PIL import Image as PILImage

        tiny = PILImage.new("RGB", (4, 4), color=(200, 200, 200))
        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_bitmap.to_pil.return_value = tiny
        fake_page.render.return_value = fake_bitmap
        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=1)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)

        # Use a very large target so the first attempt fits
        with patch("loctran.server.compress.pdfium.PdfDocument", return_value=fake_doc):
            from loctran.server.compress import compress_pdf_safe

            result = compress_pdf_safe(
                str(src), str(dst), target_size=100 * 1024 * 1024
            )
        assert dst.exists()
        assert "compressed_size" in result


class TestImageToPdf:
    """F6.1: compress_file with image input and .pdf output produces a real PDF."""

    def test_jpg_to_pdf_produces_pdf_bytes(self, tmp_path):
        from PIL import Image as PILImage

        from loctran.server.compress import compress_file

        src = tmp_path / "in.jpg"
        PILImage.new("RGB", (8, 8), color=(200, 100, 50)).save(str(src))
        dst = tmp_path / "out.pdf"
        result = compress_file(str(src), str(dst), target_size=1024 * 1024)
        assert dst.exists()
        assert dst.read_bytes()[:4] == b"%PDF"
        assert "original_size" in result
        assert result["target_met"] is True


class TestPngOutputStaysPng:
    """F6.2: compress_image_to_size saves PNG bytes when output extension is .png."""

    def test_png_output_has_png_signature(self, tmp_path):
        from PIL import Image as PILImage

        from loctran.server.compress import compress_image_to_size

        src = tmp_path / "in.png"
        PILImage.new("RGBA", (16, 16), color=(0, 128, 255, 200)).save(str(src))
        dst = tmp_path / "out.png"
        result = compress_image_to_size(str(src), str(dst), target_size=1024 * 1024)
        assert dst.exists()
        assert dst.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert "original_size" in result


class TestBestEffortFallbackCopiesOriginal:
    """F6.4: original is copied unchanged when every compression attempt enlarges it."""

    def test_already_tiny_image_returns_original_on_hopeless_target(self, tmp_path):
        from PIL import Image as PILImage

        from loctran.server.compress import compress_image_to_size

        src = tmp_path / "tiny.jpg"
        PILImage.new("RGB", (1, 1), color=(0, 0, 0)).save(str(src), "JPEG")
        original_content = src.read_bytes()
        dst = tmp_path / "out.jpg"
        result = compress_image_to_size(str(src), str(dst), target_size=1)
        assert dst.exists()
        # When compressed size >= original size, original is copied verbatim
        if result.get("best_effort") is False and not result.get("target_met"):
            assert dst.read_bytes() == original_content
        assert "original_size" in result
        assert "compressed_size" in result


class TestMultiFileBatchAndMergeCompression:
    @staticmethod
    def _make_real_pdf(path: Path, size: tuple[int, int] = (120, 160)) -> Path:
        from PIL import Image as PILImage

        im = PILImage.new("RGB", size, color=(210, 220, 230))
        im.save(str(path), "PDF", resolution=72.0)
        im.close()
        return path

    @staticmethod
    def _make_noisy_png(path: Path, w: int = 320, h: int = 320) -> Path:
        from PIL import Image as PILImage

        raw = bytes(((i * 73 + 19) % 256) for i in range(w * h * 3))
        im = PILImage.frombytes("RGB", (w, h), raw)
        im.save(str(path), "PNG")
        im.close()
        return path

    def test_convert_image_to_pdf_target_size_and_exif_transpose(self, tmp_path):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import _convert_image_to_pdf, compress_file

        # 1. EXIF Orientation=6 (240x100 stored -> 100x240 upright) + lossless target_met
        src_exif = tmp_path / "rotated.jpg"
        im = PILImage.new("RGB", (240, 100), color=(90, 130, 170))
        exif = im.getexif()
        exif[0x0112] = 6
        im.save(str(src_exif), "JPEG", exif=exif.tobytes())
        im.close()

        out_upright = tmp_path / "upright.pdf"
        res_ok = _convert_image_to_pdf(
            str(src_exif), str(out_upright), target_size=5 * 1024 * 1024
        )
        assert res_ok["target_met"] is True
        assert res_ok["best_effort"] is False
        doc = pdfium.PdfDocument(str(out_upright))
        try:
            pw, ph = doc[0].get_size()
            assert pw < ph
        finally:
            doc.close()

        # Palette transparency image -> white-composited RGB PDF
        pal_png = tmp_path / "pal.png"
        pal = PILImage.new("P", (32, 32))
        pal.putpalette([i % 256 for i in range(768)])
        pal.info["transparency"] = 0
        pal.save(str(pal_png), "PNG")
        pal.close()
        out_pal = tmp_path / "pal.pdf"
        assert compress_file(str(pal_png), str(out_pal), 1024 * 1024)["target_met"]

        # 2. Target-size JPEG/scale search hits intermediate byte budget
        noisy = self._make_noisy_png(tmp_path / "noisy.png", 260, 260)
        unconstrained = tmp_path / "unconstrained.pdf"
        res_full = _convert_image_to_pdf(str(noisy), str(unconstrained), None)
        mid_budget = int(res_full["compressed_size"] * 0.45)

        out_budget = tmp_path / "budget.pdf"
        res_mid = compress_file(str(noisy), str(out_budget), target_size=mid_budget)
        assert res_mid["target_met"] is True
        assert res_mid["best_effort"] is False
        assert res_mid["compressed_size"] <= mid_budget
        assert out_budget.stat().st_size <= mid_budget

        # 3. Hopeless 1-byte target falls back to smallest candidate (best_effort=True)
        out_best = tmp_path / "best_effort.pdf"
        res_best = _convert_image_to_pdf(str(noisy), str(out_best), target_size=1)
        assert res_best["target_met"] is False
        assert res_best["best_effort"] is True
        assert out_best.read_bytes()[:4] == b"%PDF"

        # 4. Unsupported .txt rejected by compress_file
        bad_txt = tmp_path / "notes.txt"
        bad_txt.write_text("hello", encoding="utf-8")
        with pytest.raises(ValueError, match="Unsupported format"):
            compress_file(str(bad_txt), str(tmp_path / "notes.pdf"), 1024)

    def test_merge_and_compress_files_mixed_order_formats_and_errors(self, tmp_path):
        import zipfile
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import merge_and_compress_files

        p1 = self._make_real_pdf(tmp_path / "first.pdf", (110, 150))
        p2 = tmp_path / "second.png"
        PILImage.new("RGBA", (210, 170), (40, 90, 140, 180)).save(str(p2), "PNG")
        p3 = tmp_path / "third.jpg"
        PILImage.new("RGB", (310, 190), (200, 160, 120)).save(str(p3), "JPEG")

        # 1. Lossless merge <= target_size preserves exact page count & order
        merged_pdf = tmp_path / "out" / "merged_lossless.pdf"
        res = merge_and_compress_files(
            [str(p1), str(p2), str(p3)],
            str(merged_pdf),
            target_size=10 * 1024 * 1024,
        )
        assert res["target_met"] is True
        assert res["best_effort"] is False
        assert res["merged_count"] == 3
        assert res["original_size"] == (
            p1.stat().st_size + p2.stat().st_size + p3.stat().st_size
        )
        doc = pdfium.PdfDocument(str(merged_pdf))
        try:
            assert len(doc) == 3
            widths = [round(doc[i].get_size()[0]) for i in range(3)]
            assert widths == [110, 210, 310]
        finally:
            doc.close()

        # 2. Compressed merge > target_size shrinks via compress_pdf_safe & cleans temp file
        n1 = self._make_noisy_png(tmp_path / "n1.png", 240, 240)
        n2 = self._make_noisy_png(tmp_path / "n2.png", 240, 240)
        comp_out = tmp_path / "out" / "merged_comp.pdf"
        res_comp = merge_and_compress_files(
            [str(n1), str(n2)], str(comp_out), target_size=35_000
        )
        assert comp_out.is_file()
        assert res_comp["merged_count"] == 2
        assert res_comp["compressed_size"] == comp_out.stat().st_size
        assert list((tmp_path / "out").glob(".loctran_merge_*")) == []

        # 3. Merged export to .png produces multi-page ZIP
        png_out = tmp_path / "out" / "merged_export.png"
        res_png = merge_and_compress_files(
            [str(p1), str(p2)], str(png_out), target_size=5 * 1024 * 1024
        )
        assert res_png["merged_count"] == 2
        zip_out = Path(res_png["output_path"])
        assert zip_out.name == "merged_export_pages.zip"
        with zipfile.ZipFile(zip_out, "r") as zf:
            assert len(zf.namelist()) == 2

        # 4. Validation & cooperative cancellation
        with pytest.raises(ValueError, match="No input files"):
            merge_and_compress_files([], str(merged_pdf), 1024)

        txt = tmp_path / "bad.txt"
        txt.write_text("nope", encoding="utf-8")
        with pytest.raises(ValueError, match="Unsupported format"):
            merge_and_compress_files([str(p1), str(txt)], str(merged_pdf), 1024)

        calls = [0]

        def cancel_after_first() -> bool:
            calls[0] += 1
            return calls[0] >= 2

        with pytest.raises(InterruptedError, match="Cancelled"):
            merge_and_compress_files(
                [str(p1), str(p2)],
                str(tmp_path / "out" / "cancelled.pdf"),
                1024 * 1024,
                cancel_check=cancel_after_first,
            )
        assert list((tmp_path / "out").glob(".loctran_merge_*")) == []

    def test_batch_compress_files_single_multi_dedup_progress_and_cancel(
        self, tmp_path
    ):
        import zipfile
        from PIL import Image as PILImage

        from loctran.server.compress import batch_compress_files

        with pytest.raises(ValueError, match="No input files"):
            batch_compress_files([], str(tmp_path / "empty_out"), "pdf", 1024)

        f1 = tmp_path / "src1" / "scan.jpg"
        f2 = tmp_path / "src2" / "scan.jpg"
        f3 = self._make_real_pdf(tmp_path / "report.pdf", (100, 100))
        f1.parent.mkdir()
        f2.parent.mkdir()
        PILImage.new("RGB", (80, 80), (100, 150, 200)).save(str(f1), "JPEG")
        PILImage.new("RGB", (90, 90), (200, 120, 80)).save(str(f2), "JPEG")

        # 1. Single-file mode returns direct output dict (no batch zip)
        single_dir = tmp_path / "single_out"
        res_single = batch_compress_files(
            [(str(f1), "scan.jpg")], str(single_dir), "pdf", 1024 * 1024
        )
        assert res_single["count"] == 1
        assert Path(res_single["output_path"]).name == "scan_compressed.pdf"
        assert len(res_single["output_files"]) == 1

        # 2. Multi-file mode with duplicate basenames creates _2 suffix + ZIP + keeps unpacked
        batch_dir = tmp_path / "batch_out"
        progress_log: list[tuple[str, int]] = []
        res_batch = batch_compress_files(
            [
                (str(f1), "scan.jpg"),
                (str(f2), "scan.jpg"),
                (str(f3), "report.pdf"),
            ],
            str(batch_dir),
            "pdf",
            1024 * 1024,
            zip_stem="q4_pack",
            progress_cb=lambda msg, pct: progress_log.append((msg, pct)),
        )
        assert res_batch["count"] == 3
        assert len(progress_log) == 3
        zip_path = Path(res_batch["output_path"])
        assert zip_path.name == "q4_pack_converted_batch.zip"
        assert zip_path.is_file()
        assert res_batch["zip_size"] == zip_path.stat().st_size

        # Both unpacked files and ZIP entries exist with deduplicated names
        expected_names = {
            "scan_compressed.pdf",
            "scan_2_compressed.pdf",
            "report_compressed.pdf",
        }
        for name in expected_names:
            assert (batch_dir / name).is_file()
        with zipfile.ZipFile(zip_path, "r") as zf:
            assert set(zf.namelist()) == expected_names

        # 3. Cooperative cancellation raises InterruptedError
        with pytest.raises(InterruptedError, match="Cancelled"):
            batch_compress_files(
                [(str(f1), "scan.jpg"), (str(f2), "scan.jpg")],
                str(tmp_path / "cancel_out"),
                ".pdf",
                1024 * 1024,
                cancel_check=lambda: True,
            )


class TestSotaQualityAndStreamingCompression:
    @staticmethod
    def _make_detailed_photo(path: Path, w: int = 480, h: int = 360) -> Path:
        from PIL import Image as PILImage, ImageDraw

        raw = bytearray(w * h * 3)
        idx = 0
        for y in range(h):
            for x in range(w):
                raw[idx] = (x * 5 + y * 3 + ((x ^ y) & 0x3F)) & 0xFF
                raw[idx + 1] = (x * 3 + y * 7 + ((x * y) & 0x1F)) & 0xFF
                raw[idx + 2] = (x * 11 + y * 2 + ((x + y * 5) & 0x3F)) & 0xFF
                idx += 3
        im = PILImage.frombytes("RGB", (w, h), bytes(raw))
        draw = ImageDraw.Draw(im)
        for k in range(10, min(w, h) // 2 - 4, 24):
            draw.rectangle((k, k, w - k, h - k), outline=(255, 255, 255), width=2)
        fmt = "PNG" if path.suffix.lower() == ".png" else "JPEG"
        im.save(str(path), fmt)
        im.close()
        return path

    def test_normalized_pdf_geometry_and_max_render_pixels_clamping(self, tmp_path):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import (
            _convert_image_to_pdf,
            _safe_render_scale,
            _to_upright_png_source,
            _to_upright_rgb,
            merge_and_compress_files,
        )

        # 1. High-resolution 2400x1800 image embeds into <= 842 pt normalized PDF page
        hi_img = tmp_path / "camera_scan.jpg"
        PILImage.new("RGB", (2400, 1800), (230, 235, 240)).save(
            str(hi_img), "JPEG", quality=85
        )

        single_pdf = tmp_path / "norm_single.pdf"
        _convert_image_to_pdf(
            str(hi_img), str(single_pdf), target_size=10 * 1024 * 1024
        )
        merged_pdf = tmp_path / "norm_merged.pdf"
        merge_and_compress_files(
            [str(hi_img)], str(merged_pdf), target_size=10 * 1024 * 1024
        )

        for pdf_p in (single_pdf, merged_pdf):
            doc = pdfium.PdfDocument(str(pdf_p))
            try:
                pw, ph = doc[0].get_size()
                assert max(pw, ph) == pytest.approx(842.0, abs=1.5)
                assert (pw / ph) == pytest.approx(2400.0 / 1800.0, abs=0.02)
            finally:
                doc.close()

        # 2. MAX_RENDER_PIXELS clamping on RGB, PNG alpha, and PDFium render scale
        big_rgba = PILImage.new("RGBA", (800, 600), (40, 80, 160, 200))
        try:
            capped_rgb = _to_upright_rgb(big_rgba, max_pixels=60_000)
            capped_png = _to_upright_png_source(big_rgba, max_pixels=60_000)
            try:
                assert capped_rgb.width * capped_rgb.height <= 61_500
                assert capped_png.width * capped_png.height <= 61_500
                assert capped_png.mode == "RGBA"
            finally:
                capped_rgb.close()
                capped_png.close()
        finally:
            big_rgba.close()

        huge_page = MagicMock()
        huge_page.get_size.return_value = (1200.0, 1600.0)
        clamped_s = _safe_render_scale(huge_page, 3.0, max_pixels=480_000)
        assert clamped_s < 1.0
        assert (1200.0 * clamped_s) * (1600.0 * clamped_s) <= 480_001

    def test_binary_searched_quality_png_quantization_and_multipage_image_budget(
        self, tmp_path
    ):
        import zipfile
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import (
            _convert_image_to_pdf,
            _convert_pdf_to_images,
            compress_image_to_size,
        )

        photo = self._make_detailed_photo(tmp_path / "detail.png", 520, 390)

        # 1. Binary-searched JPEG & single-pass PDF utilize >= 78% of intermediate budget
        jpg_q95 = tmp_path / "q95.jpg"
        res_j95 = compress_image_to_size(str(photo), str(jpg_q95), 10 * 1024 * 1024)
        jpg_budget = int(res_j95["compressed_size"] * 0.55)
        jpg_fit = tmp_path / "fit.jpg"
        res_jfit = compress_image_to_size(str(photo), str(jpg_fit), jpg_budget)
        assert res_jfit["target_met"] is True
        assert res_jfit["compressed_size"] <= jpg_budget
        assert res_jfit["compressed_size"] >= int(jpg_budget * 0.78)

        pdf_q95 = tmp_path / "q95.pdf"
        res_p95 = _convert_image_to_pdf(str(photo), str(pdf_q95), None)
        pdf_budget = int(res_p95["compressed_size"] * 0.55)
        pdf_fit = tmp_path / "fit.pdf"
        res_pfit = _convert_image_to_pdf(str(photo), str(pdf_fit), pdf_budget)
        assert res_pfit["target_met"] is True
        assert res_pfit["compressed_size"] <= pdf_budget
        assert res_pfit["compressed_size"] >= int(pdf_budget * 0.78)

        # 2. Adaptive PNG palette quantization (RGBA FASTOCTREE + RGB MEDIANCUT)
        rgba_src = tmp_path / "ui_capture.png"
        rgba_im = PILImage.open(photo).convert("RGBA")
        rgba_im.putalpha(220)
        rgba_im.save(str(rgba_src), "PNG", compress_level=1)
        rgba_im.close()

        png_budget = int(rgba_src.stat().st_size * 0.42)
        png_fit = tmp_path / "quantized.png"
        res_png = compress_image_to_size(str(rgba_src), str(png_fit), png_budget)
        assert res_png["target_met"] is True
        assert png_fit.stat().st_size <= png_budget
        assert png_fit.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        # 3. Multi-page _convert_pdf_to_images distributes per-page budget cleanly
        multi_pdf = tmp_path / "three_pages.pdf"
        dest_doc = pdfium.PdfDocument.new()
        try:
            for _ in range(3):
                one_pdf = _convert_image_to_pdf(
                    str(photo), str(tmp_path / "tmp_p.pdf"), None
                )
                src_d = pdfium.PdfDocument(one_pdf["output_path"])
                try:
                    dest_doc.import_pages(src_d)
                finally:
                    src_d.close()
            dest_doc.save(str(multi_pdf))
        finally:
            dest_doc.close()

        zip_target = 90_000
        res_mimg = _convert_pdf_to_images(
            str(multi_pdf), str(tmp_path / "pages_out.jpg"), zip_target
        )
        zip_p = Path(res_mimg["output_path"])
        assert zip_p.is_file()
        assert res_mimg["compressed_size"] <= zip_target
        assert res_mimg["target_met"] is True
        with zipfile.ZipFile(zip_p, "r") as zf:
            assert len(zf.namelist()) == 3
        assert list(tmp_path.glob(".loctran_p*")) == []

    def test_streaming_pdf_selective_vector_preservation_and_zip_increments(
        self, tmp_path
    ):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import (
            _extract_single_page_lossless_size,
            batch_compress_files,
            compress_pdf_safe,
            merge_and_compress_files,
        )

        # Build a mixed document: Page 0 is a tiny <3 KB page; Page 1 is a heavy photo page
        tiny_img = tmp_path / "tiny_vec_like.png"
        PILImage.new("RGB", (40, 40), (255, 255, 255)).save(str(tiny_img), "PNG")
        heavy_photo = self._make_detailed_photo(tmp_path / "heavy_scan.png", 640, 480)

        uncompressed_merged = tmp_path / "mixed_raw.pdf"
        merge_and_compress_files(
            [str(tiny_img), str(heavy_photo)],
            str(uncompressed_merged),
            target_size=20 * 1024 * 1024,
        )
        raw_sz = uncompressed_merged.stat().st_size
        budget = int(raw_sz * 0.45)

        streamed_out = tmp_path / "mixed_streamed.pdf"
        res_stream = compress_pdf_safe(
            str(uncompressed_merged), str(streamed_out), target_size=budget
        )
        assert res_stream["target_met"] is True
        assert streamed_out.stat().st_size <= budget

        out_doc = pdfium.PdfDocument(str(streamed_out))
        try:
            assert len(out_doc) == 2
            # Page 0 remained compact (< 8 KB) while Page 1 compressed into budget
            assert _extract_single_page_lossless_size(out_doc, 0) < 8_000
        finally:
            out_doc.close()

        # Zero leftover disk candidate files (.loctran_*)
        assert list(tmp_path.glob(".loctran_*")) == []

        # Hopeless 1-byte target on real 7-page PDF exercises >6-page sampling & best_effort
        seven_pdf = tmp_path / "seven_raw.pdf"
        merge_and_compress_files(
            [str(heavy_photo)] * 7, str(seven_pdf), target_size=50 * 1024 * 1024
        )
        res_best_pdf = compress_pdf_safe(
            str(seven_pdf), str(tmp_path / "seven_best.pdf"), target_size=1
        )
        assert res_best_pdf["target_met"] is False
        assert res_best_pdf["best_effort"] is True
        assert list(tmp_path.glob(".loctran_*")) == []

        # batch_compress_files exact_zip_stem=True and _2/_3 non-overwriting ZIP safety
        z_dir = tmp_path / "zip_increments"
        items = [(str(tiny_img), "a.png"), (str(heavy_photo), "b.png")]

        r_ex1 = batch_compress_files(
            items,
            str(z_dir),
            "pdf",
            1024 * 1024,
            zip_stem="ClientBundle",
            exact_zip_stem=True,
        )
        r_ex2 = batch_compress_files(
            items,
            str(z_dir),
            "pdf",
            1024 * 1024,
            zip_stem="ClientBundle",
            exact_zip_stem=True,
        )
        assert Path(r_ex1["output_path"]).name == "ClientBundle.zip"
        assert Path(r_ex2["output_path"]).name == "ClientBundle_2.zip"
        assert Path(r_ex1["output_path"]).is_file()
        assert Path(r_ex2["output_path"]).is_file()

        r_def1 = batch_compress_files(
            items,
            str(z_dir),
            "pdf",
            1024 * 1024,
            zip_stem="Series",
            exact_zip_stem=False,
        )
        r_def2 = batch_compress_files(
            items,
            str(z_dir),
            "pdf",
            1024 * 1024,
            zip_stem="Series",
            exact_zip_stem=False,
        )
        assert Path(r_def1["output_path"]).name == "Series_converted_batch.zip"
        assert Path(r_def2["output_path"]).name == "Series_converted_batch_2.zip"

    def test_png_lanczos_scales_lossless_repack_and_mode_conversions(self, tmp_path):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import (
            _quantize_for_png,
            _to_upright_png_source,
            _to_upright_rgb,
            compress_image_to_size,
            compress_pdf_safe,
        )

        # 1. Mode conversions (L, LA, P+transparency, CMYK quantization)
        gray_im = PILImage.new("L", (40, 40), 120)
        la_im = PILImage.new("LA", (40, 40), (120, 200))
        pal_im = PILImage.new("P", (40, 40))
        pal_im.putpalette([i % 256 for i in range(768)])
        pal_im.info["transparency"] = 0
        cmyk_im = PILImage.new("CMYK", (40, 40), (10, 20, 30, 5))
        try:
            u_rgb = _to_upright_rgb(gray_im)
            u_la = _to_upright_png_source(la_im)
            u_pal = _to_upright_png_source(pal_im)
            q_cmyk = _quantize_for_png(cmyk_im, 128)
            try:
                assert u_rgb.mode == "RGB"
                assert u_la.mode == "RGBA"
                assert u_pal.mode == "RGBA"
                assert q_cmyk.mode == "P"
            finally:
                u_rgb.close()
                u_la.close()
                u_pal.close()
                q_cmyk.close()
        finally:
            gray_im.close()
            la_im.close()
            pal_im.close()
            cmyk_im.close()

        # 2. PNG multi-scale Lanczos + hopeless target_size=1 search
        photo_jpg = self._make_detailed_photo(tmp_path / "src_photo.jpg", 220, 180)
        hopeless_png = tmp_path / "hopeless.png"
        res_hp = compress_image_to_size(
            str(photo_jpg), str(hopeless_png), target_size=1
        )
        assert res_hp["target_met"] is False
        assert res_hp["best_effort"] is True
        assert hopeless_png.is_file()

        # Already-small PNG with hopeless 1-byte target hits F6.4 original-returned guard
        tiny_png = tmp_path / "tiny1x1.png"
        PILImage.new("RGB", (1, 1), (0, 0, 0)).save(str(tiny_png), "PNG")
        res_tp = compress_image_to_size(
            str(tiny_png), str(tmp_path / "tiny1x1_out.png"), target_size=1
        )
        assert res_tp["target_met"] is False

        # 3. Clean-xref lossless vector repack strips trailing PDF bloat without rasterizing
        bloated_pdf = tmp_path / "bloated.pdf"
        one_doc = pdfium.PdfDocument.new()
        try:
            one_doc.new_page(200, 200)
            one_doc.save(str(bloated_pdf))
        finally:
            one_doc.close()
        clean_len = bloated_pdf.stat().st_size
        with open(bloated_pdf, "ab") as bf:
            bf.write(b"\n%" + b"0" * 40_000)

        repacked_out = tmp_path / "repacked.pdf"
        res_repack = compress_pdf_safe(
            str(bloated_pdf), str(repacked_out), target_size=clean_len + 2048
        )
        assert res_repack["target_met"] is True
        assert res_repack.get("info") == "Lossless vector repack"

        # 4. Tiny blank vector PDF that cannot shrink below original_size returns original (F6.4)
        compact_pdf = tmp_path / "compact_vec.pdf"
        cdoc = pdfium.PdfDocument.new()
        try:
            cdoc.new_page(200, 200)
            cdoc.save(str(compact_pdf))
        finally:
            cdoc.close()
        res_f64 = compress_pdf_safe(
            str(compact_pdf), str(tmp_path / "compact_out.pdf"), target_size=10
        )
        assert res_f64["target_met"] is False
        assert res_f64["best_effort"] is False

        # 5. Zero-page PDF & RGBA page render branches handled gracefully
        from loctran.server.compress import _render_page_rgb

        class _ZeroDoc:
            def __len__(self) -> int:
                return 0

            def close(self) -> None:
                pass

        zero_pdf = tmp_path / "zero_pages.pdf"
        zero_pdf.write_bytes(b"%PDF-1.4\n" + b"0" * 1024)
        with (
            patch(
                "loctran.server.compress.pdfium.PdfDocument",
                lambda *_a, **_kw: _ZeroDoc(),
            ),
            patch("loctran.server.compress._is_real_pdfium_doc", return_value=True),
        ):
            res_zero = compress_pdf_safe(
                str(zero_pdf), str(tmp_path / "zero_out.pdf"), target_size=100
            )
        assert res_zero["target_met"] is False

        class _RgbaBmp:
            def to_pil(self):
                return PILImage.new("RGBA", (30, 30), (50, 100, 150, 200))

            def close(self) -> None:
                pass

        class _RgbaPage:
            def get_size(self):
                return (30.0, 30.0)

            def render(self, scale=1.0):
                return _RgbaBmp()

        rendered_im, eff_dpi = _render_page_rgb([_RgbaPage()], 0, 144)
        try:
            assert rendered_im.mode == "RGB"
            assert eff_dpi == pytest.approx(144.0)
        finally:
            rendered_im.close()

    def test_indexed_flate_pdf_for_low_color_diagram_png(self, tmp_path):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage
        from PIL import ImageDraw

        from loctran.server.compress import (
            _build_indexed_flate_pdf,
            _convert_image_to_pdf,
            _encode_single_page_pdf,
            _normalized_pdf_dpi,
            merge_and_compress_files,
        )

        # Defensive invalid-DPI guard
        probe_im = PILImage.new("RGB", (8, 8), (255, 255, 255))
        try:
            assert _build_indexed_flate_pdf(probe_im, 0.0) is None
        finally:
            probe_im.close()

        # Build a sharp 6-color technical diagram PNG (<= 256 colors, flat fills)
        diag_png = tmp_path / "diagram_spec.png"
        diag_im = PILImage.new("RGB", (640, 480), (255, 255, 255))
        try:
            draw = ImageDraw.Draw(diag_im)
            # Top dark-navy header bar (verifies upright top-to-bottom PDF placement)
            draw.rectangle((0, 0, 639, 56), fill=(20, 35, 65))
            # Diagram boxes and connectors
            draw.rectangle(
                (60, 110, 270, 230), fill=(110, 70, 210), outline=(40, 40, 40), width=3
            )
            draw.rectangle(
                (370, 110, 580, 230), fill=(20, 145, 130), outline=(40, 40, 40), width=3
            )
            draw.rectangle(
                (190, 300, 450, 410), fill=(235, 170, 40), outline=(40, 40, 40), width=3
            )
            for x in range(80, 580, 40):
                draw.line((x, 250, x, 285), fill=(40, 40, 40), width=2)
            assert diag_im.getcolors(maxcolors=256) is not None
            diag_im.save(str(diag_png), "PNG", optimize=True)

            base_dpi = _normalized_pdf_dpi(640, 480)
            q95_ref = _encode_single_page_pdf(diag_im, base_dpi, 95)
        finally:
            diag_im.close()

        out_pdf = tmp_path / "diagram_single.pdf"
        res_single = _convert_image_to_pdf(
            str(diag_png), str(out_pdf), target_size=500_000
        )
        assert res_single["target_met"] is True
        raw_single = out_pdf.read_bytes()
        assert b"/FlateDecode" in raw_single
        assert b"/Indexed" in raw_single
        assert out_pdf.stat().st_size < len(q95_ref)

        merged_pdf = tmp_path / "diagram_merged.pdf"
        res_merged = merge_and_compress_files(
            [str(diag_png)], str(merged_pdf), target_size=500_000
        )
        assert res_merged["target_met"] is True
        assert merged_pdf.stat().st_size < len(q95_ref)

        for candidate_pdf in (out_pdf, merged_pdf):
            doc = pdfium.PdfDocument(str(candidate_pdf))
            try:
                assert len(doc) == 1
                w_pt, h_pt = doc[0].get_size()
                assert max(w_pt, h_pt) <= 842.5
                assert w_pt == pytest.approx(640.0, abs=1.0)
                assert h_pt == pytest.approx(480.0, abs=1.0)
                bmp = doc[0].render(scale=1.0)
                pil_p = bmp.to_pil()
                try:
                    # Top header is dark navy, bottom background is white -> upright!
                    top_r, top_g, top_b = pil_p.convert("RGB").getpixel((320, 20))
                    bot_r, bot_g, bot_b = pil_p.convert("RGB").getpixel((320, 460))
                    assert top_r < 50 and top_g < 65 and top_b < 95
                    assert bot_r > 240 and bot_g > 240 and bot_b > 240
                finally:
                    pil_p.close()
                    bmp.close()
            finally:
                doc.close()

    def test_jpg_anti_inflation_guard_uses_q88_when_q95_bloats(self, tmp_path):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import (
            _build_raw_jpeg_pdf,
            _convert_image_to_pdf,
            _encode_single_page_pdf,
            _normalized_pdf_dpi,
            _try_direct_jpeg_pdf,
            merge_and_compress_files,
        )

        assert _build_raw_jpeg_pdf(b"", 10, 10, "RGB", 72.0) is None
        assert _build_raw_jpeg_pdf(b"\xff\xd8\xff\xd9", 10, 10, "CMYK", 72.0) is None

        # 1. Upright lower-Q RGB & grayscale JPEGs wrap directly in /Filter /DCTDecode
        # with zero re-encoding loss and zero Q=95 bloat
        raw_photo = self._make_detailed_photo(tmp_path / "seed_photo.jpg", 640, 480)
        low_q_jpg = tmp_path / "already_compressed.jpg"
        gray_jpg = tmp_path / "already_compressed_gray.jpg"
        with PILImage.open(raw_photo) as src_im:
            rgb_im = src_im.convert("RGB")
            gray_im = src_im.convert("L")
            try:
                rgb_im.save(str(low_q_jpg), "JPEG", quality=50, optimize=True)
                gray_im.save(str(gray_jpg), "JPEG", quality=55, optimize=True)
            finally:
                rgb_im.close()
                gray_im.close()

        orig_jpg_bytes = low_q_jpg.stat().st_size
        raw_jpg_stream = low_q_jpg.read_bytes()
        with PILImage.open(low_q_jpg) as reloaded:
            reloaded_rgb = reloaded.convert("RGB")
            try:
                base_dpi = _normalized_pdf_dpi(reloaded_rgb.width, reloaded_rgb.height)
                q95_pdf = _encode_single_page_pdf(reloaded_rgb, base_dpi, 95)
            finally:
                reloaded_rgb.close()

        assert len(q95_pdf) > orig_jpg_bytes * 1.25

        generous_target = 2 * 1024 * 1024
        out_single = tmp_path / "direct_dct_single.pdf"
        res_s = _convert_image_to_pdf(
            str(low_q_jpg), str(out_single), target_size=generous_target
        )
        assert res_s["target_met"] is True
        single_bytes = out_single.read_bytes()
        assert b"/Filter /DCTDecode" in single_bytes
        assert raw_jpg_stream in single_bytes
        assert out_single.stat().st_size < orig_jpg_bytes + 1024
        assert out_single.stat().st_size < len(q95_pdf)

        out_gray = tmp_path / "direct_dct_gray.pdf"
        res_g = _convert_image_to_pdf(
            str(gray_jpg), str(out_gray), target_size=generous_target
        )
        assert res_g["target_met"] is True
        gray_pdf_bytes = out_gray.read_bytes()
        assert b"/ColorSpace /DeviceGray" in gray_pdf_bytes
        assert gray_jpg.read_bytes() in gray_pdf_bytes

        out_merged = tmp_path / "direct_dct_merged.pdf"
        res_m = merge_and_compress_files(
            [str(low_q_jpg)], str(out_merged), target_size=generous_target
        )
        assert res_m["target_met"] is True
        assert out_merged.stat().st_size < orig_jpg_bytes + 2048
        assert out_merged.stat().st_size < len(q95_pdf)

        # 2. EXIF-rotated JPEG (Orientation=6) bypasses direct raw wrap and triggers
        # Pillow upright transpose + Q=88 vs Q=95 anti-inflation guard
        rotated_jpg = tmp_path / "rotated_exif6.jpg"
        with PILImage.open(low_q_jpg) as base_im:
            exif = base_im.getexif()
            exif[274] = 6  # 90 deg CW orientation tag
            base_im.save(
                str(rotated_jpg), "JPEG", quality=50, optimize=True, exif=exif.tobytes()
            )

        assert _try_direct_jpeg_pdf(rotated_jpg) is None
        rot_orig_bytes = rotated_jpg.stat().st_size
        with PILImage.open(rotated_jpg) as rot_raw:
            from PIL import ImageOps

            upright_rot = ImageOps.exif_transpose(rot_raw).convert("RGB")
            try:
                rot_dpi = _normalized_pdf_dpi(upright_rot.width, upright_rot.height)
                rot_q95 = _encode_single_page_pdf(upright_rot, rot_dpi, 95)
                rot_q88 = _encode_single_page_pdf(upright_rot, rot_dpi, 88)
            finally:
                upright_rot.close()

        assert len(rot_q95) > rot_orig_bytes * 1.25
        assert len(rot_q88) < len(rot_q95)

        out_rot_pdf = tmp_path / "rotated_anti_inflate.pdf"
        res_rot = _convert_image_to_pdf(
            str(rotated_jpg), str(out_rot_pdf), target_size=generous_target
        )
        assert res_rot["target_met"] is True
        assert out_rot_pdf.stat().st_size == len(rot_q88)
        assert out_rot_pdf.stat().st_size < len(rot_q95)

        for candidate_pdf, expected_landscape in (
            (out_single, True),
            (out_gray, True),
            (out_merged, True),
            (out_rot_pdf, False),
        ):
            doc = pdfium.PdfDocument(str(candidate_pdf))
            try:
                assert len(doc) == 1
                w_pt, h_pt = doc[0].get_size()
                assert max(w_pt, h_pt) <= 842.5
                assert (w_pt > h_pt) is expected_landscape
            finally:
                doc.close()

    def test_quality_first_hard_ceiling_utilization_and_lossless_paths(self, tmp_path):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server.compress import (
            _build_rgb_flate_pdf,
            _convert_image_to_pdf,
            _encode_jpeg_bytes,
            _encode_single_page_pdf,
            compress_image_to_size,
            compress_pdf_safe,
            merge_and_compress_files,
        )

        # 1. Studio 4:4:4 chroma (subsampling=0 -> 0x11) at Q >= 88 vs 4:2:0 (0x22) at Q < 88
        def _jpeg_luma_sampling_factor(jpg_data: bytes) -> int:
            idx = 2
            while idx + 4 < len(jpg_data):
                if jpg_data[idx] != 0xFF:
                    idx += 1
                    continue
                marker = jpg_data[idx + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    # SOF segment: [len_hi, len_lo, precision, h_hi, h_lo, w_hi, w_lo, ncomp, id1, samp1, ...]
                    return jpg_data[idx + 11]
                if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
                    idx += 2
                else:
                    seg_len = (jpg_data[idx + 2] << 8) | jpg_data[idx + 3]
                    idx += 2 + seg_len
            raise AssertionError("No SOF marker found in JPEG stream")

        chroma_probe = PILImage.new("RGB", (64, 64), (200, 40, 90))
        try:
            assert _build_rgb_flate_pdf(chroma_probe, 0.0) is None
            jpg_q92 = _encode_jpeg_bytes(chroma_probe, 92)
            jpg_q80 = _encode_jpeg_bytes(chroma_probe, 80)
            assert _jpeg_luma_sampling_factor(jpg_q92) == 0x11  # 1x1 = 4:4:4
            assert _jpeg_luma_sampling_factor(jpg_q80) == 0x22  # 2x2 = 4:2:0
        finally:
            chroma_probe.close()

        # Helper: deterministic >256-color rich RGB image with smooth gradients + fine detail
        def _make_rich_rgb_image(w: int, h: int, seed_shift: int = 0) -> PILImage.Image:
            buf = bytearray(w * h * 3)
            pos = 0
            for y in range(h):
                ym = (y * 7 + seed_shift) & 255
                for x in range(w):
                    noise = ((x * 131 + y * 97 + seed_shift * 53) ^ (x * y)) & 63
                    buf[pos] = ((x * 255) // max(1, w) ^ noise) & 255
                    buf[pos + 1] = ((y * 255) // max(1, h) ^ (noise >> 1)) & 255
                    buf[pos + 2] = ((ym + x // 2) ^ noise) & 255
                    pos += 3
            return PILImage.frombytes("RGB", (w, h), bytes(buf))

        # 2. Lossless /DeviceRGB /FlateDecode PNG-to-PDF (>256 colors) when within budget
        rich_png = tmp_path / "truecolor_chart.png"
        rich_im = _make_rich_rgb_image(360, 260, seed_shift=3)
        try:
            assert rich_im.getcolors(maxcolors=256) is None
            rich_im.save(str(rich_png), "PNG", compress_level=6)
        finally:
            rich_im.close()

        rgb_flate_pdf = tmp_path / "truecolor_lossless.pdf"
        res_flate = _convert_image_to_pdf(
            str(rich_png), str(rgb_flate_pdf), target_size=2 * 1024 * 1024
        )
        assert res_flate["target_met"] is True
        raw_rgb_pdf = rgb_flate_pdf.read_bytes()
        assert b"/ColorSpace /DeviceRGB" in raw_rgb_pdf
        assert b"/Filter /FlateDecode" in raw_rgb_pdf
        assert b"/DCTDecode" not in raw_rgb_pdf

        merged_flate_pdf = tmp_path / "truecolor_merged.pdf"
        res_m_flate = merge_and_compress_files(
            [str(rich_png)], str(merged_flate_pdf), target_size=2 * 1024 * 1024
        )
        assert res_m_flate["target_met"] is True
        assert merged_flate_pdf.stat().st_size <= 2 * 1024 * 1024

        # 3. True-color 24-bit scale search (0.72x..0.98x) before 8-bit palette on >256-color PNG
        photo_png = tmp_path / "photo_truecolor.png"
        photo_im = _make_rich_rgb_image(520, 400, seed_shift=11)
        try:
            photo_im.save(str(photo_png), "PNG", compress_level=6)
        finally:
            photo_im.close()

        orig_png_sz = photo_png.stat().st_size
        png_ceiling = int(orig_png_sz * 0.76)
        scaled_tc_png = tmp_path / "photo_truecolor_scaled.png"
        res_tc = compress_image_to_size(
            str(photo_png), str(scaled_tc_png), target_size=png_ceiling
        )
        assert res_tc["target_met"] is True
        tc_sz = scaled_tc_png.stat().st_size
        assert tc_sz <= png_ceiling
        assert tc_sz >= int(png_ceiling * 0.85)
        with PILImage.open(scaled_tc_png) as out_tc_im:
            assert out_tc_im.mode == "RGB"  # 24-bit preserved, NOT 8-bit 'P' palette!
            assert out_tc_im.getcolors(maxcolors=256) is None

        # 4. Multi-page PDF hard-ceiling utilization: greedy lossless page promotion &
        # bracketed on-disk binary search (never drops to ~40% of ceiling!)
        five_page_pdf = tmp_path / "five_page_flate.pdf"
        page_flate_sizes: list[int] = []
        page_q98_sizes: list[int] = []
        src_doc = pdfium.PdfDocument.new()
        try:
            for p_i in range(5):
                p_im = _make_rich_rgb_image(720, 540, seed_shift=20 + p_i * 17)
                try:
                    # 300 DPI -> 172.8 x 129.6 pt page so 300 DPI render is 720x540 (fast!)
                    p_flate = _build_rgb_flate_pdf(p_im, 300.0, compress_level=1)
                    assert p_flate is not None
                    p_q98 = _encode_single_page_pdf(p_im, 300.0, 98)
                    page_flate_sizes.append(len(p_flate))
                    page_q98_sizes.append(len(p_q98))
                    one_p = pdfium.PdfDocument(p_flate)
                    try:
                        src_doc.import_pages(one_p)
                    finally:
                        one_p.close()
                finally:
                    p_im.close()
            src_doc.save(str(five_page_pdf))
        finally:
            src_doc.close()

        avg_flate = sum(page_flate_sizes) / 5.0
        avg_q98 = sum(page_q98_sizes) / 5.0
        assert avg_flate > avg_q98 * 1.4

        # 4a. Greedy Lossless Page Promotion when 300 DPI, Q98 leaves >8% headroom
        promo_ceiling = int(sum(page_q98_sizes) + 2.45 * (avg_flate - avg_q98))
        assert five_page_pdf.stat().st_size > promo_ceiling
        out_promo = tmp_path / "five_page_promoted.pdf"
        res_promo = compress_pdf_safe(
            str(five_page_pdf), str(out_promo), target_size=promo_ceiling
        )
        assert res_promo["target_met"] is True
        assert out_promo.stat().st_size <= promo_ceiling
        assert out_promo.stat().st_size >= int(promo_ceiling * 0.86)
        assert "pages lossless)" in res_promo.get("info", "")

        # 4b. Bracketed on-disk binary search when 300 DPI, Q98 exceeds ceiling:
        # packs tightly into 88..100% of ceiling instead of dropping by >50%
        bracket_ceiling = int(sum(page_q98_sizes) * 0.55)
        out_bracket = tmp_path / "five_page_bracketed.pdf"
        res_bracket = compress_pdf_safe(
            str(five_page_pdf), str(out_bracket), target_size=bracket_ceiling
        )
        assert res_bracket["target_met"] is True
        assert out_bracket.stat().st_size <= bracket_ceiling
        assert out_bracket.stat().st_size >= int(bracket_ceiling * 0.88)

        # 5. Estimator under-shoot / over-shoot & 4:2:2 chroma bridge in compress_pdf_safe:
        # exercises downward on-disk bracketing + binary search, upward refinement, and 4:2:2 bridge
        with patch(
            "loctran.server.compress._estimate_sample_pdf_size",
            return_value=int(bracket_ceiling * 0.70),
        ):
            out_down = tmp_path / "five_page_down_bracket.pdf"
            res_down = compress_pdf_safe(
                str(five_page_pdf), str(out_down), target_size=bracket_ceiling
            )
        assert res_down["target_met"] is True
        assert out_down.stat().st_size <= bracket_ceiling
        assert out_down.stat().st_size >= int(bracket_ceiling * 0.88)

        up_target = int(sum(page_q98_sizes) * 0.95)
        with patch(
            "loctran.server.compress._estimate_sample_pdf_size",
            side_effect=lambda *_a: 1000 if _a[3] <= 40 else up_target * 2,
        ):
            out_up = tmp_path / "five_page_up_refine.pdf"
            res_up = compress_pdf_safe(
                str(five_page_pdf), str(out_up), target_size=up_target
            )
        assert res_up["target_met"] is True
        assert out_up.stat().st_size <= up_target

        # 4:2:2 PDF chroma bridge when fit_q == 87 and fit_sz < 0.90 * target_size
        from loctran.server.compress import _stream_assemble_pdf_to_disk

        out_q87_probe = tmp_path / "q87_probe.pdf"
        fdoc = pdfium.PdfDocument(str(five_page_pdf))
        try:
            q87_disk_sz = _stream_assemble_pdf_to_disk(
                fdoc, 5, {0, 1, 2, 3, 4}, page_flate_sizes, 300, 87, out_q87_probe
            )
        finally:
            fdoc.close()
        bridge_pdf_target = int(q87_disk_sz / 0.84)
        if bridge_pdf_target < five_page_pdf.stat().st_size:
            with patch(
                "loctran.server.compress._estimate_sample_pdf_size",
                side_effect=lambda *_a: (
                    int(bridge_pdf_target * 0.96)
                    if _a[3] <= 87
                    else bridge_pdf_target * 2
                ),
            ):
                out_422_pdf = tmp_path / "five_page_422_bridge.pdf"
                res_422 = compress_pdf_safe(
                    str(five_page_pdf),
                    str(out_422_pdf),
                    target_size=bridge_pdf_target,
                )
            assert res_422["target_met"] is True
            assert out_422_pdf.stat().st_size <= bridge_pdf_target

        # 6. Tight-budget JPG->PDF (direct_jpeg_pdf > target_size + 4:2:2 bridge + micro-budget Flate),
        # 4:2:2 JPG->JPG chroma bridge, and merge_and_compress_files -> compress_pdf_safe path
        hi_jpg = tmp_path / "high_detail.jpg"
        bridge_im = _make_rich_rgb_image(540, 420, seed_shift=77)
        try:
            bridge_im.save(str(hi_jpg), "JPEG", quality=98, subsampling=0)
            q87_jpg = _encode_jpeg_bytes(bridge_im, 87)
            q88_jpg = _encode_jpeg_bytes(bridge_im, 88)
            q87_pdf = _encode_single_page_pdf(bridge_im, 72.0, 87)
            q88_pdf = _encode_single_page_pdf(bridge_im, 72.0, 88)
        finally:
            bridge_im.close()

        if len(q88_jpg) > int(len(q87_jpg) * 1.12):
            bridge_jpg_budget = min(len(q88_jpg) - 1, int(len(q87_jpg) * 1.12))
            if bridge_jpg_budget > len(q87_jpg):
                out_b_jpg = tmp_path / "bridged_422.jpg"
                res_bj = compress_image_to_size(
                    str(hi_jpg), str(out_b_jpg), target_size=bridge_jpg_budget
                )
                assert res_bj["target_met"] is True
                assert out_b_jpg.stat().st_size <= bridge_jpg_budget

        pdf_tight_budget = (
            min(len(q88_pdf) - 1, int(len(q87_pdf) * 1.12))
            if len(q88_pdf) > int(len(q87_pdf) * 1.12)
            else int(hi_jpg.stat().st_size * 0.45)
        )
        out_tight_pdf = tmp_path / "tight_jpg_to_pdf.pdf"
        res_tp = _convert_image_to_pdf(
            str(hi_jpg), str(out_tight_pdf), target_size=pdf_tight_budget
        )
        assert res_tp["target_met"] is True
        assert out_tight_pdf.stat().st_size <= pdf_tight_budget

        out_micro_pdf = tmp_path / "micro_budget.pdf"
        res_micro = _convert_image_to_pdf(
            str(hi_jpg), str(out_micro_pdf), target_size=1800
        )
        assert res_micro["target_met"] is True
        assert out_micro_pdf.stat().st_size <= 1800
        assert "Flate" in res_micro.get("info", "")

        merged_over_budget = tmp_path / "merged_compressed_ceiling.pdf"
        merge_budget = int((rich_png.stat().st_size + photo_png.stat().st_size) * 0.45)
        res_mc = merge_and_compress_files(
            [str(rich_png), str(photo_png)],
            str(merged_over_budget),
            target_size=merge_budget,
        )
        assert res_mc["target_met"] is True
        assert res_mc["merged_count"] == 2
        assert merged_over_budget.stat().st_size <= merge_budget

    def test_continuous_two_band_quality_ladder_and_high_dpi_flate_escalation(
        self, tmp_path
    ):
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        import loctran.server.compress as comp_mod
        from loctran.server.compress import (
            MAX_HIGH_CEILING_PIXELS,
            MAX_SINGLE_IMAGE_PIXELS,
            _build_rgb_flate_pdf,
            _convert_image_to_pdf,
            _encode_jpeg_bytes,
            _encode_single_page_pdf,
            _single_image_pixel_cap,
            compress_image_to_size,
            compress_pdf_safe,
        )

        # 0. 26 MP high-ceiling pixel cap helper
        assert MAX_HIGH_CEILING_PIXELS == 26_000_000
        assert _single_image_pixel_cap(None) == MAX_HIGH_CEILING_PIXELS
        assert _single_image_pixel_cap(10 * 1024 * 1024) == MAX_HIGH_CEILING_PIXELS
        assert _single_image_pixel_cap(2 * 1024 * 1024) == MAX_SINGLE_IMAGE_PIXELS

        def _jpeg_luma_sampling(jpg_data: bytes) -> int:
            idx = 2
            while idx + 4 < len(jpg_data):
                if jpg_data[idx] != 0xFF:
                    idx += 1
                    continue
                marker = jpg_data[idx + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    return jpg_data[idx + 11]
                if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
                    idx += 2
                else:
                    seg_len = (jpg_data[idx + 2] << 8) | jpg_data[idx + 3]
                    idx += 2 + seg_len
            raise AssertionError("No SOF marker found")

        def _make_chroma_textured_rgb(
            w: int, h: int, seed_shift: int = 0
        ) -> PILImage.Image:
            buf = bytearray(w * h * 3)
            pos = 0
            for y in range(h):
                for x in range(w):
                    n = ((x * 149 + y * 107 + seed_shift * 61) ^ (x * y)) & 95
                    buf[pos] = ((x * 255) // max(1, w) ^ n) & 255
                    buf[pos + 1] = ((y * 255) // max(1, h) ^ (95 - n)) & 255
                    buf[pos + 2] = (((x + y) * 3) ^ (n >> 1)) & 255
                    pos += 3
            return PILImage.frombytes("RGB", (w, h), bytes(buf))

        # 1. Continuous Two-Band Ladder across JPG, Image->PDF, and multi-page PDF:
        # budget set at 96% of Q=88 (4:4:4) must stay in Band 1 (4:4:4, Q in 68..87)
        # near >=90% of ceiling instead of dropping ~2x to Q=87 (4:2:0)!
        cliff_src_jpg = tmp_path / "cliff_source_q100.jpg"
        cliff_im = _make_chroma_textured_rgb(600, 450, seed_shift=5)
        try:
            cliff_im.save(str(cliff_src_jpg), "JPEG", quality=100, subsampling=0)
            q88_444_jpg = _encode_jpeg_bytes(cliff_im, 88, subsampling_override=0)
            q87_420_jpg = _encode_jpeg_bytes(cliff_im, 87, subsampling_override=2)
            q68_444_jpg = _encode_jpeg_bytes(cliff_im, 68, subsampling_override=0)
            q88_444_pdf = _encode_single_page_pdf(
                cliff_im, 72.0, 88, subsampling_override=0
            )
            q68_444_pdf = _encode_single_page_pdf(
                cliff_im, 72.0, 68, subsampling_override=0
            )
        finally:
            cliff_im.close()

        assert len(q88_444_jpg) > len(q87_420_jpg) * 1.45

        jpg_cliff_ceiling = int(len(q88_444_jpg) * 0.96)
        out_cliff_jpg = tmp_path / "no_cliff_out.jpg"
        res_cj = compress_image_to_size(
            str(cliff_src_jpg), str(out_cliff_jpg), target_size=jpg_cliff_ceiling
        )
        assert res_cj["target_met"] is True
        assert out_cliff_jpg.stat().st_size <= jpg_cliff_ceiling
        assert out_cliff_jpg.stat().st_size >= int(jpg_cliff_ceiling * 0.90)
        assert _jpeg_luma_sampling(out_cliff_jpg.read_bytes()) == 0x11  # 4:4:4 kept!

        # Band 2 (4:2:0) JPEG fallback when budget < Band 1 Q=68 floor
        jpg_b2_ceiling = int(len(q68_444_jpg) * 0.72)
        out_b2_jpg = tmp_path / "band2_out.jpg"
        res_b2j = compress_image_to_size(
            str(cliff_src_jpg), str(out_b2_jpg), target_size=jpg_b2_ceiling
        )
        assert res_b2j["target_met"] is True
        assert out_b2_jpg.stat().st_size <= jpg_b2_ceiling
        assert _jpeg_luma_sampling(out_b2_jpg.read_bytes()) == 0x22  # 4:2:0 Band 2

        # Single Image->PDF across the former Q88/Q87 cliff + Band 2 fallback
        pdf_cliff_ceiling = int(len(q88_444_pdf) * 0.96)
        out_cliff_pdf = tmp_path / "no_cliff_single.pdf"
        res_cp = _convert_image_to_pdf(
            str(cliff_src_jpg), str(out_cliff_pdf), target_size=pdf_cliff_ceiling
        )
        assert res_cp["target_met"] is True
        assert out_cliff_pdf.stat().st_size <= pdf_cliff_ceiling
        assert out_cliff_pdf.stat().st_size >= int(pdf_cliff_ceiling * 0.90)
        assert "(4:4:4)" in res_cp.get("info", "")

        pdf_b2_ceiling = int(len(q68_444_pdf) * 0.72)
        out_b2_pdf = tmp_path / "band2_single.pdf"
        res_b2p = _convert_image_to_pdf(
            str(cliff_src_jpg), str(out_b2_pdf), target_size=pdf_b2_ceiling
        )
        assert res_b2p["target_met"] is True
        assert out_b2_pdf.stat().st_size <= pdf_b2_ceiling
        assert "(4:2:0)" in res_b2p.get("info", "")

        # Multi-page PDF across the former Q88/Q87 cliff + Band 2 + Skipped-DPI on-disk recovery
        three_page_pdf = tmp_path / "three_page_cliff.pdf"
        q88_3p_sum = 0
        q68_3p_sum = 0
        q98_3p_sum = 0
        doc3 = pdfium.PdfDocument.new()
        try:
            for p_i in range(3):
                im3 = _make_chroma_textured_rgb(600, 450, seed_shift=15 + p_i * 19)
                try:
                    fl3 = _build_rgb_flate_pdf(im3, 300.0, compress_level=1)
                    assert fl3 is not None
                    q88_3p_sum += len(
                        _encode_single_page_pdf(im3, 300.0, 88, subsampling_override=0)
                    )
                    q68_3p_sum += len(
                        _encode_single_page_pdf(im3, 300.0, 68, subsampling_override=0)
                    )
                    q98_3p_sum += len(
                        _encode_single_page_pdf(im3, 300.0, 98, subsampling_override=0)
                    )
                    p_doc = pdfium.PdfDocument(fl3)
                    try:
                        doc3.import_pages(p_doc)
                    finally:
                        p_doc.close()
                finally:
                    im3.close()
            doc3.save(str(three_page_pdf))
        finally:
            doc3.close()

        multi_cliff_ceiling = int(q88_3p_sum * 0.96)
        out_mc_pdf = tmp_path / "multi_no_cliff.pdf"
        res_mcp = compress_pdf_safe(
            str(three_page_pdf), str(out_mc_pdf), target_size=multi_cliff_ceiling
        )
        assert res_mcp["target_met"] is True
        assert out_mc_pdf.stat().st_size <= multi_cliff_ceiling
        assert out_mc_pdf.stat().st_size >= int(multi_cliff_ceiling * 0.90)
        assert "(4:4:4)" in res_mcp.get("info", "")

        multi_b2_ceiling = int(q68_3p_sum * 0.70)
        out_mb2_pdf = tmp_path / "multi_band2.pdf"
        res_mb2 = compress_pdf_safe(
            str(three_page_pdf), str(out_mb2_pdf), target_size=multi_b2_ceiling
        )
        assert res_mb2["target_met"] is True
        assert out_mb2_pdf.stat().st_size <= multi_b2_ceiling
        assert "(4:2:0)" in res_mb2.get("info", "")

        # 2. Skipped-DPI on-disk verification: if sample estimator falsely skips 300 DPI
        # and 240 DPI Q=100 (4:4:4) lands < 90% of budget, recovers 300 DPI on disk!
        skip_recovery_ceiling = min(
            three_page_pdf.stat().st_size - 2048,
            int(q98_3p_sum * 1.03),
        )
        real_est = comp_mod._estimate_sample_pdf_size
        skip_calls = {"n": 0}

        def _fake_skip_300_once(*args, **kwargs):
            dpi_arg = args[2]
            if dpi_arg == 300 and skip_calls["n"] < 2:
                skip_calls["n"] += 1
                return int(skip_recovery_ceiling * 2.0)
            return real_est(*args, **kwargs)

        with patch.object(
            comp_mod, "_estimate_sample_pdf_size", side_effect=_fake_skip_300_once
        ):
            out_rec_300 = tmp_path / "recovered_300_dpi.pdf"
            res_rec = compress_pdf_safe(
                str(three_page_pdf),
                str(out_rec_300),
                target_size=skip_recovery_ceiling,
            )
        assert res_rec["target_met"] is True
        assert out_rec_300.stat().st_size <= skip_recovery_ceiling
        assert "300 DPI" in res_rec.get("info", "")

        # 3. High-DPI (420 / 540 DPI) Band 1 escalation when 1-page 540-DPI PDF at
        # 300 DPI Q=100 (4:4:4) saturates < 90% of ceiling
        hi_dpi_pdf = tmp_path / "one_page_540dpi.pdf"
        im_540 = _make_chroma_textured_rgb(900, 675, seed_shift=91)
        try:
            # 900x675 at 540 DPI -> 120x90 pt page (300 DPI renders 500x375; 420 DPI renders 700x525)
            fl_540 = _build_rgb_flate_pdf(im_540, 540.0, compress_level=0)
            assert fl_540 is not None
            hi_dpi_pdf.write_bytes(fl_540)
            im_300_preview = im_540.resize((500, 375), PILImage.Resampling.LANCZOS)
            try:
                sz_300_q100 = len(
                    _encode_single_page_pdf(
                        im_300_preview, 300.0, 100, subsampling_override=0
                    )
                )
            finally:
                im_300_preview.close()
        finally:
            im_540.close()

        esc_ceiling = int(sz_300_q100 / 0.62)
        assert hi_dpi_pdf.stat().st_size > esc_ceiling
        out_esc_dpi = tmp_path / "escalated_hi_dpi.pdf"
        res_esc = compress_pdf_safe(
            str(hi_dpi_pdf), str(out_esc_dpi), target_size=esc_ceiling
        )
        assert res_esc["target_met"] is True
        assert out_esc_dpi.stat().st_size <= esc_ceiling
        assert out_esc_dpi.stat().st_size > sz_300_q100
        assert "420 DPI" in res_esc.get("info", "") or "540 DPI" in res_esc.get(
            "info", ""
        )

        # 4. Lossless /FlateDecode escalation on smooth PDF (540 DPI Q100 < 90%) AND
        # scaled lossless /FlateDecode (0.75x..0.98x) in _convert_image_to_pdf
        def _make_smooth_gradient_rgb(w: int, h: int) -> PILImage.Image:
            buf = bytearray(w * h * 3)
            pos = 0
            for y in range(h):
                for x in range(w):
                    # >256 distinct colors, smooth enough that JPEG Q100 << Lossless Flate
                    buf[pos] = (x * 255) // max(1, w)
                    buf[pos + 1] = (y * 255) // max(1, h)
                    buf[pos + 2] = ((x + y) * 127) // max(1, w + h)
                    pos += 3
            return PILImage.frombytes("RGB", (w, h), bytes(buf))

        smooth_pdf_in = tmp_path / "smooth_540_uncompressed.pdf"
        sm_im = _make_smooth_gradient_rgb(720, 540)
        try:
            # compress_level=0 stores raw ~1.17 MB Flate stream; re-compressed Flate is tiny!
            raw_uncomp_pdf = _build_rgb_flate_pdf(sm_im, 540.0, compress_level=0)
            assert raw_uncomp_pdf is not None
            smooth_pdf_in.write_bytes(raw_uncomp_pdf)
            recomp_flate_540 = _build_rgb_flate_pdf(sm_im, 540.0, compress_level=6)
            assert recomp_flate_540 is not None
            q100_sm_540 = _encode_single_page_pdf(
                sm_im, 540.0, 100, subsampling_override=0
            )
        finally:
            sm_im.close()

        # When recompressed Flate > Q100 and both fit < target_size (while original > target_size),
        # _stream_assemble_flate_pdf_to_disk upgrades the output to Lossless Flate!
        fl_pdf_ceiling = max(len(recomp_flate_540), len(q100_sm_540)) * 2 + 20_000
        if fl_pdf_ceiling < smooth_pdf_in.stat().st_size:
            out_fl_esc = tmp_path / "smooth_escalated_flate.pdf"
            res_fl_esc = compress_pdf_safe(
                str(smooth_pdf_in), str(out_fl_esc), target_size=fl_pdf_ceiling
            )
            assert res_fl_esc["target_met"] is True
            assert out_fl_esc.stat().st_size <= fl_pdf_ceiling
            if len(recomp_flate_540) > len(q100_sm_540):
                assert "Lossless Flate" in res_fl_esc.get("info", "")

        # Scaled lossless Flate (0.75x..0.98x) in _convert_image_to_pdf when 1.0x Flate > budget
        # and 1.0x Q=100 (4:4:4) DCT < 0.90 * budget
        banded_png = tmp_path / "banded_gradient.png"
        b_im = PILImage.new("RGB", (640, 480))
        try:
            b_buf = bytearray(640 * 480 * 3)
            p = 0
            for y in range(480):
                for x in range(640):
                    # Sharp high-frequency horizontal pixel stripes with >256 colors:
                    # Flate compresses poorly enough at 1.0x (> Q100), or well enough at 0.85x;
                    # let's calibrate directly from actual 1.0x Flate vs Q100 sizes!
                    stripe = 40 if ((x + y) & 3) == 0 else 0
                    b_buf[p] = min(255, ((x * 255) // 640) + stripe)
                    b_buf[p + 1] = min(255, ((y * 255) // 480) + (stripe >> 1))
                    b_buf[p + 2] = ((x ^ y) & 31) * 4
                    p += 3
            b_im = PILImage.frombytes("RGB", (640, 480), bytes(b_buf))
            b_im.save(str(banded_png), "PNG", compress_level=6)
            fl_100 = _build_rgb_flate_pdf(b_im, 72.0)
            assert fl_100 is not None
            dct_100 = _encode_single_page_pdf(b_im, 72.0, 100, subsampling_override=0)
            im_075 = b_im.resize((480, 360), PILImage.Resampling.LANCZOS)
            try:
                fl_075 = _build_rgb_flate_pdf(im_075, 72.0 * 0.75)
                assert fl_075 is not None
            finally:
                im_075.close()
        finally:
            b_im.close()

        if len(fl_100) > len(dct_100) * 1.15 and len(fl_075) < len(fl_100):
            sfl_target = max(
                len(fl_075) + 512,
                min(len(fl_100) - 512, int(len(dct_100) / 0.82)),
            )
            if len(fl_075) <= sfl_target < len(fl_100) and len(dct_100) < int(
                sfl_target * 0.90
            ):
                out_sfl = tmp_path / "scaled_lossless_flate.pdf"
                res_sfl = _convert_image_to_pdf(
                    str(banded_png), str(out_sfl), target_size=sfl_target
                )
                assert res_sfl["target_met"] is True
                assert out_sfl.stat().st_size <= sfl_target
                assert "Lossless Flate" in res_sfl.get("info", "")
