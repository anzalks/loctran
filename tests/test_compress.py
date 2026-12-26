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
            _convert_image_to_pdf,
            _encode_single_page_pdf,
            _normalized_pdf_dpi,
            merge_and_compress_files,
        )

        # Save a detailed photo at lower JPEG quality (Q=50) so Q=95 PDF > 1.25x original
        raw_photo = self._make_detailed_photo(tmp_path / "seed_photo.jpg", 640, 480)
        low_q_jpg = tmp_path / "already_compressed.jpg"
        with PILImage.open(raw_photo) as src_im:
            rgb_im = src_im.convert("RGB")
            try:
                rgb_im.save(str(low_q_jpg), "JPEG", quality=50, optimize=True)
            finally:
                rgb_im.close()

        orig_jpg_bytes = low_q_jpg.stat().st_size
        with PILImage.open(low_q_jpg) as reloaded:
            reloaded_rgb = reloaded.convert("RGB")
            try:
                base_dpi = _normalized_pdf_dpi(reloaded_rgb.width, reloaded_rgb.height)
                q95_pdf = _encode_single_page_pdf(reloaded_rgb, base_dpi, 95)
                q88_pdf = _encode_single_page_pdf(reloaded_rgb, base_dpi, 88)
            finally:
                reloaded_rgb.close()

        assert len(q95_pdf) > orig_jpg_bytes * 1.25
        assert len(q88_pdf) < len(q95_pdf)

        generous_target = 2 * 1024 * 1024
        out_single = tmp_path / "anti_inflate_single.pdf"
        res_s = _convert_image_to_pdf(
            str(low_q_jpg), str(out_single), target_size=generous_target
        )
        assert res_s["target_met"] is True
        assert out_single.stat().st_size == len(q88_pdf)
        assert out_single.stat().st_size < len(q95_pdf)

        out_merged = tmp_path / "anti_inflate_merged.pdf"
        res_m = merge_and_compress_files(
            [str(low_q_jpg)], str(out_merged), target_size=generous_target
        )
        assert res_m["target_met"] is True
        assert out_merged.stat().st_size < len(q95_pdf)

        for candidate_pdf in (out_single, out_merged):
            doc = pdfium.PdfDocument(str(candidate_pdf))
            try:
                assert len(doc) == 1
                w_pt, h_pt = doc[0].get_size()
                assert max(w_pt, h_pt) <= 842.5
            finally:
                doc.close()
