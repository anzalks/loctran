# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Integration tests for extract.process_file.

All external I/O (pdfium, pdfplumber, Tesseract, Ollama, multiprocessing)
is replaced with lightweight fakes so the suite runs offline in CI.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from loctran.exceptions import DependencyError

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SAMPLE_TEXT = "Hello world.\n\nThis is a test paragraph."

_FAKE_SEGMENT = {
    "text": "Hello world",
    "bbox": [0, 0, 100, 20],
    "min_word_height": 12,
    "method": "Dual-Pass OCR",
}

_FAKE_PAGE_RESULT = {
    "slide_num": 1,
    "segments": [_FAKE_SEGMENT],
    "full_text": "Hello world",
    "image_path": None,  # will be set per-test
    "lang": "en",
}


def _make_txt(tmp_path: Path, content: str = _SAMPLE_TEXT) -> Path:
    p = tmp_path / "sample.txt"
    p.write_text(content, encoding="utf-8")
    return p


def _make_fake_pdf(tmp_path: Path) -> Path:
    """Write 8 bytes so the file exists; pdfium is mocked anyway."""
    p = tmp_path / "sample.pdf"
    p.write_bytes(b"%PDF-1.4")
    return p


def _make_fake_image(tmp_path: Path) -> Path:
    p = tmp_path / "sample.jpg"
    p.write_bytes(b"\xff\xd8\xff")  # minimal JPEG magic
    return p


# ---------------------------------------------------------------------------
# Tests: .txt fast-path
# ---------------------------------------------------------------------------


class TestProcessFileTxt:
    def test_txt_creates_output_dir(self, tmp_path):
        src = _make_txt(tmp_path)
        out = tmp_path / "outputs"

        with patch("loctran.extract.detect_langs") as mock_detect:
            mock_detect.return_value = [MagicMock(lang="en")]
            result = _call_process_file(src, out)

        assert result is not None
        assert (result / "input_data.json").exists()

    def test_txt_paragraphs_serialised(self, tmp_path):
        src = _make_txt(tmp_path)
        out = tmp_path / "outputs"

        with patch("loctran.extract.detect_langs") as mock_detect:
            mock_detect.return_value = [MagicMock(lang="en")]
            result = _call_process_file(src, out)

        data = json.loads((result / "input_data.json").read_text())
        assert isinstance(data, list)
        assert len(data) >= 1
        # Each item must expose required keys
        for item in data:
            assert "slide_num" in item
            assert "segments" in item
            assert item["segments"][0]["bbox"] is None  # txt has no bbox

    def test_txt_progress_callback_called(self, tmp_path):
        src = _make_txt(tmp_path)
        out = tmp_path / "outputs"
        calls: list[tuple] = []

        with patch("loctran.extract.detect_langs") as mock_detect:
            mock_detect.return_value = [MagicMock(lang="en")]
            _call_process_file(
                src, out, progress_callback=lambda m, p: calls.append((m, p))
            )

        assert any(p == 100 for _, p in calls), "Expected a 100% progress call"

    def test_txt_empty_file_returns_none(self, tmp_path):
        src = _make_txt(tmp_path, content="   \n   ")
        out = tmp_path / "outputs"

        with patch("loctran.extract.detect_langs"):
            result = _call_process_file(src, out)

        assert result is None


# ---------------------------------------------------------------------------
# Tests: PDF path (rasterise → multiprocessing → JSON)
# ---------------------------------------------------------------------------


class TestProcessFilePdf:
    def _patch_stack(self, tmp_path, image_paths):
        """Return a context-manager stack that stubs all heavy calls."""
        fake_result = dict(_FAKE_PAGE_RESULT)
        fake_result["image_path"] = str(image_paths[0]) if image_paths else None

        return {
            "loctran.extract._probe_pdf_digital_pages": MagicMock(
                return_value=(None, {})
            ),
            "loctran.extract.rasterize_pdf": MagicMock(
                return_value=[str(p) for p in image_paths]
            ),
            "loctran.extract.process_page": MagicMock(return_value=fake_result),
            "loctran.extract.detect_langs": MagicMock(
                return_value=[MagicMock(lang="en")]
            ),
            "loctran.extract._configure_tesseract_path": MagicMock(),
        }

    def test_pdf_creates_json(self, tmp_path):
        src = _make_fake_pdf(tmp_path)
        out = tmp_path / "outputs"
        img = tmp_path / "slide_1.jpg"
        img.write_bytes(b"\xff\xd8\xff")

        patches = self._patch_stack(tmp_path, [img])
        with _multi_patch(patches):
            result = _call_process_file(src, out)

        assert result is not None
        json_path = result / "input_data.json"
        assert json_path.exists()
        data = json.loads(json_path.read_text())
        assert len(data) >= 1

    def test_pdf_rasterisation_failure_returns_none(self, tmp_path):
        src = _make_fake_pdf(tmp_path)
        out = tmp_path / "outputs"

        with patch(
            "loctran.extract.rasterize_pdf", side_effect=RuntimeError("bad pdf")
        ):
            result = _call_process_file(src, out)

        assert result is None

    def test_pdf_progress_reaches_100(self, tmp_path):
        src = _make_fake_pdf(tmp_path)
        out = tmp_path / "outputs"
        img = tmp_path / "slide_1.jpg"
        img.write_bytes(b"\xff\xd8\xff")

        calls: list[tuple] = []
        patches = self._patch_stack(tmp_path, [img])
        with _multi_patch(patches):
            _call_process_file(
                src, out, progress_callback=lambda m, p: calls.append((m, p))
            )

        assert any(p == 100 for _, p in calls)


# ---------------------------------------------------------------------------
# Tests: image file path (.jpg)
# ---------------------------------------------------------------------------


class TestProcessFileImage:
    def test_image_copied_to_img_dir(self, tmp_path):
        src = _make_fake_image(tmp_path)
        out = tmp_path / "outputs"

        fake_result = dict(_FAKE_PAGE_RESULT)

        with _multi_patch(
            {
                "loctran.extract.process_page": MagicMock(return_value=fake_result),
                "loctran.extract.detect_langs": MagicMock(
                    return_value=[MagicMock(lang="en")]
                ),
                "loctran.extract._configure_tesseract_path": MagicMock(),
            }
        ):
            result = _call_process_file(src, out)

        assert result is not None
        img_dir = result / "images"
        assert img_dir.exists()
        assert any(img_dir.iterdir())


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _call_process_file(src: Path, out: Path, progress_callback=None):
    """Import extract fresh each call (avoids module-level side-effects)."""
    import loctran.extract as extract

    return extract.process_file(src, out, progress_callback=progress_callback)


def _multi_patch(mapping: dict):
    """Return a combined context manager for multiple patches."""
    from contextlib import ExitStack

    stack = ExitStack()
    try:
        for target, mock_obj in mapping.items():
            stack.enter_context(patch(target, mock_obj))
    except Exception:
        stack.close()
        raise
    return stack


# ---------------------------------------------------------------------------
# Section 4-A: additional tests
# ---------------------------------------------------------------------------


class TestRasterizePdf:
    def test_rasterize_returns_one_image_per_page(self, tmp_path):
        """rasterize_pdf must create one image file per page and return its paths."""
        # Build a stub pdfium document with 3 pages
        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_pil = MagicMock()
        fake_bitmap.to_pil.return_value = fake_pil
        fake_page.render.return_value = fake_bitmap

        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=3)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)

        with patch("loctran.extract._get_pdfium") as mock_pdfium:
            mock_pdfium.return_value = MagicMock(
                PdfDocument=MagicMock(return_value=fake_doc)
            )
            import loctran.extract as ext

            paths = ext.rasterize_pdf("dummy.pdf", tmp_path)

        assert len(paths) == 3
        for p in paths:
            assert p.endswith(".jpg")


class TestForceOcrSkipsDigitalPath:
    def test_force_ocr_does_not_probe_digital_text(self, tmp_path):
        """When force_ocr=True, process_file must skip digital probing and extraction."""
        src = _make_fake_pdf(tmp_path)
        out = tmp_path / "outputs"
        img = tmp_path / "slide_1.jpg"
        img.write_bytes(b"\xff\xd8\xff")

        fake_result = dict(_FAKE_PAGE_RESULT)
        fake_result["image_path"] = str(img)
        probe_mock = MagicMock()

        with _multi_patch(
            {
                "loctran.extract._probe_pdf_digital_pages": probe_mock,
                "loctran.extract.rasterize_pdf": MagicMock(return_value=[str(img)]),
                "loctran.extract.process_page": MagicMock(return_value=fake_result),
                "loctran.extract.detect_langs": MagicMock(
                    return_value=[MagicMock(lang="en")]
                ),
                "loctran.extract._configure_tesseract_path": MagicMock(),
            }
        ):
            import loctran.extract as ext

            ext.process_file(src, out, force_ocr=True)

        probe_mock.assert_not_called()

    def test_adaptive_dpi_probes_scale_2_for_digital_and_scale_4_for_scan(
        self, tmp_path
    ):
        """_probe_pdf_digital_pages selects scale=2 for dense digital pages and scale=4 for scans."""
        import loctran.extract as ext

        # Page 0: dense digital text (>50 chars, >=2% area coverage on 200x100 page)
        digital_text = "Hello world digital extraction test line one and two! " * 2
        p0_tp = MagicMock()
        p0_tp.get_text_range.return_value = digital_text
        p0_tp.count_chars.return_value = len(digital_text)
        p0_tp.get_charbox.side_effect = lambda idx, **kw: (
            float((idx % 30) * 6),
            70.0,
            float((idx % 30) * 6 + 5),
            82.0,
        )
        p0_tp.get_font_size.return_value = 12.0
        p0 = MagicMock()
        p0.get_size.return_value = (200.0, 100.0)
        p0.get_textpage.return_value = p0_tp

        # Page 1: scanned page with no text layer
        p1_tp = MagicMock()
        p1_tp.get_text_range.return_value = ""
        p1_tp.count_chars.return_value = 0
        p1 = MagicMock()
        p1.get_size.return_value = (200.0, 100.0)
        p1.get_textpage.return_value = p1_tp

        for p in (p0, p1):
            bm = MagicMock()
            bm.to_pil.return_value = MagicMock()
            p.render.return_value = bm

        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=2)
        fake_doc.__getitem__ = MagicMock(side_effect=lambda i: [p0, p1][i])

        with patch.object(
            ext, "_get_pdfium", return_value=MagicMock(PdfDocument=lambda _: fake_doc)
        ):
            scales, pre = ext._probe_pdf_digital_pages("dummy.pdf")
            assert scales == [2, 4]
            assert len(pre[0][3]) > 5
            assert pre[1][3] == []
            ext.rasterize_pdf("dummy.pdf", tmp_path, scales=scales)

        p0.render.assert_called_once_with(scale=2)
        p1.render.assert_called_once_with(scale=4)


class TestColumnGapSplitsSegments:
    def test_two_columns_produce_two_segments(self):
        """Words with a large horizontal gap should be split into separate segments."""
        import loctran.extract as ext

        # Two words far apart: column gap >> 3.5 * char_width
        fake_data_normal = {
            "text": ["Left", "Right"],
            "left": [0, 400],
            "top": [10, 10],
            "width": [30, 30],
            "height": [12, 12],
            "conf": [90, 90],
        }
        empty_data = {
            "text": [],
            "left": [],
            "top": [],
            "width": [],
            "height": [],
            "conf": [],
        }

        # Build a fake image that PIL.Image.open returns
        from PIL import Image as RealImage

        fake_img = RealImage.new("RGB", (800, 100), color=(255, 255, 255))

        def _fake_process(words, segs, image_path, use_ai, img, vision_model, **kw):
            text = " ".join(w["text"] for w in words)
            segs.append({"text": text, "bbox": [0, 0, 30, 12], "method": "OCR"})

        fake_pytess = MagicMock()
        # 3 responses: normal pass, PSM-11 sparse pass, inverted pass
        fake_pytess.image_to_data.side_effect = [
            fake_data_normal,
            empty_data,
            empty_data,
        ]
        fake_pytess.Output.DICT = "dict"

        with (
            patch(
                "loctran.extract._configure_tesseract_path", return_value=fake_pytess
            ),
            patch("loctran.extract._get_pillow_image", return_value=RealImage),
            patch(
                "loctran.extract.process_individual_segment", side_effect=_fake_process
            ),
            patch("loctran.extract._preprocess_image", side_effect=lambda im: im),
            patch("PIL.Image.open", return_value=fake_img),
        ):
            segs = ext.get_segments_hybrid("dummy.jpg", use_ai=False)

        assert len(segs) >= 2


# ---------------------------------------------------------------------------
# Tests: pure helper functions
# ---------------------------------------------------------------------------


class TestCleanOcrResponse:
    def test_removes_rule_headers(self):
        import loctran.extract as ext

        raw = "RULES:\nOutput ONLY the text.\nActual content here"
        cleaned = ext._clean_ocr_response(raw)
        assert "RULES:" not in cleaned
        assert "Actual content here" in cleaned

    def test_removes_backticks(self):
        import loctran.extract as ext

        cleaned = ext._clean_ocr_response("```hello```")
        assert "`" not in cleaned

    def test_preserves_normal_text(self):
        import loctran.extract as ext

        assert ext._clean_ocr_response("Hello world") == "Hello world"


class TestMergeWords:
    def _word(self, text, x0, x1, top, bottom, height):
        return {
            "text": text,
            "x0": x0,
            "x1": x1,
            "top": top,
            "bottom": bottom,
            "height": height,
        }

    def test_merges_single_word(self):
        import loctran.extract as ext

        words = [self._word("Hello", 10, 50, 5, 20, 15)]
        result = ext.merge_words(words, 1.0, 1.0, 1000.0)
        assert result["text"] == "Hello"
        assert "bbox" in result

    def test_merges_multiple_words(self):
        import loctran.extract as ext

        words = [
            self._word("Hello", 0, 40, 5, 18, 13),
            self._word("world", 50, 90, 5, 18, 13),
        ]
        result = ext.merge_words(words, 1.0, 1.0, 1000.0)
        assert result["text"] == "Hello world"

    def test_applies_scale(self):
        import loctran.extract as ext

        words = [self._word("A", 10, 20, 5, 15, 10)]
        result = ext.merge_words(words, 2.0, 3.0, 1000.0)
        # x should be 10 * 2.0 = 20
        assert result["bbox"][0] == pytest.approx(10 * 2.0)

    def test_outlier_height_clamped(self):
        import loctran.extract as ext

        # One giant word with height 200 while all others are 12 → should clamp
        words = [
            self._word("A", 0, 10, 5, 17, 12),
            self._word("B", 15, 25, 5, 17, 12),
            self._word("C", 30, 40, 5, 205, 200),  # outlier
        ]
        result = ext.merge_words(words, 1.0, 1.0, 1000.0)
        # Should not crash and height should be reduced
        assert result["bbox"][3] < 200


class TestMergeParagraphSegments:
    def _seg(self, text, x, y, w, h, wh=None, cw=None):
        s = {
            "text": text,
            "bbox": [x, y, w, h],
            "min_word_height": wh or h,
            "method": "Tesseract",
        }
        if cw is not None:
            s["char_width"] = cw
        return s

    def test_adjacent_lines_merge(self):
        import loctran.extract as ext

        segs = [
            self._seg("Hello world", 10, 10, 200, 20, wh=18),
            self._seg("this is line two", 10, 32, 200, 20, wh=18),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 1
        assert "Hello world" in result[0]["text"]
        assert "this is line two" in result[0]["text"]
        assert result[0]["bbox"][3] > 30

    def test_different_font_sizes_stay_separate(self):
        import loctran.extract as ext

        segs = [
            self._seg("Big Title", 10, 10, 200, 40, wh=38),
            self._seg("small body text", 10, 55, 200, 15, wh=13),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 2

    def test_distant_lines_stay_separate(self):
        import loctran.extract as ext

        segs = [
            self._seg("Line one", 10, 10, 200, 20, wh=18),
            self._seg("Line far below", 10, 200, 200, 20, wh=18),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 2

    def test_different_columns_stay_separate(self):
        import loctran.extract as ext

        segs = [
            self._seg("Left col", 10, 10, 100, 20, wh=18),
            self._seg("Right col", 400, 12, 100, 20, wh=18),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 2

    def test_three_lines_merge(self):
        import loctran.extract as ext

        segs = [
            self._seg("Line 1", 10, 10, 200, 18, wh=16),
            self._seg("Line 2", 10, 30, 200, 18, wh=16),
            self._seg("Line 3", 10, 50, 200, 18, wh=16),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 1
        assert "Line 1 Line 2 Line 3" == result[0]["text"]

    def test_char_width_averaged(self):
        import loctran.extract as ext

        segs = [
            self._seg("A", 10, 10, 200, 18, wh=16, cw=8.0),
            self._seg("B", 10, 30, 200, 18, wh=16, cw=10.0),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert result[0]["char_width"] == pytest.approx(9.0)

    def test_no_bbox_segments_preserved(self):
        import loctran.extract as ext

        segs = [
            {
                "text": "no bbox",
                "bbox": None,
                "min_word_height": None,
                "method": "AI OCR (Page)",
            },
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 1
        assert result[0]["text"] == "no bbox"

    def test_single_segment_unchanged(self):
        import loctran.extract as ext

        segs = [self._seg("Solo", 10, 10, 200, 20, wh=18)]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 1


class TestProcessTextFile:
    def test_creates_input_data_json(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "doc.txt"
        txt.write_text("Hello world.\n\nSecond paragraph.", encoding="utf-8")
        doc_dir = tmp_path / "doc"
        doc_dir.mkdir()
        with patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]):
            result = ext._process_text_file(txt, doc_dir)
        assert result is not None
        import json

        data = json.loads((doc_dir / "input_data.json").read_text())
        assert len(data) == 2
        assert data[0]["segments"][0]["text"] == "Hello world."

    def test_empty_file_returns_none(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "empty.txt"
        txt.write_text("", encoding="utf-8")
        doc_dir = tmp_path / "empty_out"
        doc_dir.mkdir()
        with patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]):
            result = ext._process_text_file(txt, doc_dir)
        assert result is None

    def test_fires_progress_callback(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "cb.txt"
        txt.write_text("Some text content.\n\nAnother paragraph.", encoding="utf-8")
        doc_dir = tmp_path / "cb_out"
        doc_dir.mkdir()
        calls = []
        with patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]):
            ext._process_text_file(
                txt,
                doc_dir,
                progress_callback=lambda msg, pct: calls.append((msg, pct)),
            )
        assert len(calls) >= 2


class TestHybridAndProcessPageCoverage:
    def test_get_segments_hybrid_returns_segments(self, tmp_path):
        from PIL import Image

        import loctran.extract as ext

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (200, 100), color="white").save(image_path)

        fake_data = {
            "text": ["Hello", "world"],
            "left": [10, 100],
            "top": [20, 20],
            "width": [50, 50],
            "height": [20, 20],
            "conf": [90, 85],
        }
        empty_data = {
            "text": [],
            "left": [],
            "top": [],
            "width": [],
            "height": [],
            "conf": [],
        }

        fake_tesseract = MagicMock()
        fake_tesseract.Output.DICT = "dict"
        # 3 responses: normal pass, PSM-11 sparse pass, inverted pass
        fake_tesseract.image_to_data.side_effect = [fake_data, empty_data, empty_data]

        with (
            patch(
                "loctran.extract._configure_tesseract_path",
                return_value=fake_tesseract,
            ),
            patch("loctran.extract._get_pillow_image", return_value=Image),
            patch("loctran.extract._preprocess_image", side_effect=lambda im: im),
        ):
            segments = ext.get_segments_hybrid(str(image_path), use_ai=False)

        assert len(segments) > 0
        assert all("text" in s and "bbox" in s for s in segments)

    def test_process_page_falls_back_without_vision_model(self, tmp_path):
        from PIL import Image

        import loctran.extract as ext

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (100, 100), "white").save(image_path)
        fake_segments = [{"text": "translated", "bbox": [0, 0, 20, 10]}]

        with patch(
            "loctran.extract.get_segments_hybrid", return_value=fake_segments
        ) as mocked:
            result = ext.process_page(
                ("dummy.pdf", str(image_path), 0, True, True, None, "auto")
            )

        mocked.assert_called_once_with(
            str(image_path), use_ai=True, vision_model=None, source_lang="auto"
        )
        assert result is not None
        assert result["segments"] == fake_segments
        assert "translated" in result["full_text"]

    def test_process_page_uses_digital_path_when_text_layer_exists(self, tmp_path):
        from PIL import Image

        import loctran.extract as ext

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (200, 100), "white").save(image_path)

        text = "Hello world native pdfium digital extraction works cleanly here!"
        fake_tp = MagicMock()
        fake_tp.get_text_range.return_value = text
        fake_tp.count_chars.return_value = len(text)
        fake_tp.get_charbox.side_effect = lambda idx, **kw: (
            float((idx % 32) * 3),
            28.0,
            float((idx % 32) * 3 + 2.6),
            40.0,
        )
        fake_tp.get_font_size.return_value = 12.0

        fake_page = MagicMock()
        fake_page.get_size.return_value = (100.0, 50.0)
        fake_page.get_textpage.return_value = fake_tp

        fake_doc = MagicMock()
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)
        fake_pdfium = MagicMock(PdfDocument=MagicMock(return_value=fake_doc))

        with (
            patch("loctran.extract._get_pdfium", return_value=fake_pdfium),
            patch("loctran.extract._get_pillow_image", return_value=Image),
        ):
            result = ext.process_page(
                ("dummy.pdf", str(image_path), 0, False, False, "glm-ocr:latest")
            )

        assert result["segments"]
        assert result["segments"][0]["method"] == "Digital"
        assert result["segments"][0]["font_px"] == pytest.approx(24.0)


class TestDependencyChecks:
    def test_check_dependencies_true_when_tesseract_exists(self):
        import loctran.extract as ext

        fake_tesseract = MagicMock()
        fake_tesseract.pytesseract.tesseract_cmd = "/usr/bin/tesseract"

        with (
            patch(
                "loctran.extract._configure_tesseract_path", return_value=fake_tesseract
            ),
            patch("loctran.extract.shutil.which", return_value="/usr/bin/tesseract"),
        ):
            assert ext.check_dependencies() is True

    def test_check_dependencies_false_when_missing(self):
        import loctran.extract as ext

        fake_tesseract = MagicMock()
        fake_tesseract.pytesseract.tesseract_cmd = "/missing/tesseract"

        with (
            patch(
                "loctran.extract._configure_tesseract_path", return_value=fake_tesseract
            ),
            patch("loctran.extract.shutil.which", return_value=None),
            patch("loctran.extract.os.path.exists", return_value=False),
        ):
            assert ext.check_dependencies() is False


class TestExtractMain:
    def test_main_calls_process_file_for_input_file(self, tmp_path):
        import loctran.extract as ext

        source = tmp_path / "doc.pdf"
        source.write_bytes(b"%PDF-1.4")

        with (
            patch("sys.argv", ["extract", str(source)]),
            patch("loctran.extract.check_dependencies", return_value=True),
            patch("loctran.extract.process_file") as process_file_mock,
        ):
            ext.main()

        process_file_mock.assert_called_once()

    def test_main_returns_when_no_supported_files(self, tmp_path):
        import loctran.extract as ext

        source = tmp_path / "doc.unsupported"
        source.write_text("x", encoding="utf-8")

        with (
            patch("sys.argv", ["extract", str(source)]),
            patch("loctran.extract.check_dependencies", return_value=True),
            patch("loctran.extract.process_file") as process_file_mock,
        ):
            ext.main()

        process_file_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Tests: lazy-loader error cases
# ---------------------------------------------------------------------------


class TestLazyLoaders:
    def test_get_pytesseract_raises_when_missing(self):
        import sys

        import loctran.extract as ext

        with patch.dict(sys.modules, {"pytesseract": None}):
            with pytest.raises(DependencyError, match="pytesseract"):
                ext._get_pytesseract()

    def test_get_pdfplumber_raises_when_missing(self):
        import sys

        import loctran.extract as ext

        with patch.dict(sys.modules, {"pdfplumber": None}):
            with pytest.raises(DependencyError, match="pdfplumber"):
                ext._get_pdfplumber()

    def test_get_pdfium_raises_when_missing(self):
        import sys

        import loctran.extract as ext

        with patch.dict(sys.modules, {"pypdfium2": None}):
            with pytest.raises(DependencyError, match="pypdfium2"):
                ext._get_pdfium()

    def test_missing_dependency_error_message(self):
        import loctran.extract as ext

        err = ext._missing_dependency_error("somelib", "extra")
        assert "somelib" in str(err)
        assert "extra" in str(err)


# ---------------------------------------------------------------------------
# Tests: ocr_with_ollama
# ---------------------------------------------------------------------------


class TestOcrWithOllama:
    def test_returns_text_on_success(self):
        import loctran.extract as ext

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Hello World"}}
        with patch("loctran.extract._get_ollama_client", return_value=mock_client):
            result = ext.ocr_with_ollama("dummy.jpg")
        assert result == "Hello World"

    def test_returns_none_on_exception(self):
        import loctran.extract as ext

        with patch(
            "loctran.extract._get_ollama_client",
            side_effect=RuntimeError("no ollama"),
        ):
            result = ext.ocr_with_ollama("dummy.jpg")
        assert result is None

    def test_returns_empty_string_for_noise(self):
        """Text that matches the noise regex should return empty string."""
        import loctran.extract as ext

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "|||"}}
        with patch("loctran.extract._get_ollama_client", return_value=mock_client):
            result = ext.ocr_with_ollama("dummy.jpg")
        assert result == ""


# ---------------------------------------------------------------------------
# Tests: process_file with txt input
# ---------------------------------------------------------------------------


class TestProcessFileTxtDuplicate:
    def test_text_file_creates_output(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "doc.txt"
        txt.write_text("Hello world.\n\nSecond paragraph.", encoding="utf-8")
        out_dir = tmp_path / "output"
        out_dir.mkdir()
        with patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]):
            result = ext.process_file(txt, out_dir)
        assert result is not None
        assert (result / "input_data.json").exists()


class TestProcessFileGuardsAndCancellation:
    def test_directory_input_guard_returns_none(self, tmp_path):
        import loctran.extract as ext

        dir_input = tmp_path / "some_folder"
        dir_input.mkdir()
        out_dir = tmp_path / "outputs"
        assert ext.process_file(dir_input, out_dir) is None
        assert ext.process_file(tmp_path / "nonexistent.pdf", out_dir) is None

    def test_cancel_before_start_returns_none(self, tmp_path):
        import loctran.extract as ext

        src = _make_fake_pdf(tmp_path)
        out_dir = tmp_path / "outputs"
        with patch("loctran.extract.rasterize_pdf") as mock_raster:
            result = ext.process_file(src, out_dir, cancel_check=lambda: True)
        assert result is None
        mock_raster.assert_not_called()

    def test_cancel_mid_run_with_progress_terminates_pool(self, tmp_path):
        import loctran.extract as ext

        src = _make_fake_pdf(tmp_path)
        out_dir = tmp_path / "outputs"
        img1 = tmp_path / "slide_1.jpg"
        img2 = tmp_path / "slide_2.jpg"
        img1.write_bytes(b"\xff\xd8\xff")
        img2.write_bytes(b"\xff\xd8\xff")

        # First check (before start) -> False; second check (inside ThreadPoolExecutor loop) -> True
        checks = iter([False, True])

        with (
            patch("loctran.extract._probe_pdf_digital_pages", return_value=(None, {})),
            patch(
                "loctran.extract.rasterize_pdf",
                return_value=[str(img1), str(img2)],
            ),
            patch(
                "loctran.extract.process_page",
                return_value=dict(_FAKE_PAGE_RESULT),
            ),
        ):
            result = ext.process_file(
                src,
                out_dir,
                progress_callback=lambda m, p: None,
                cancel_check=lambda: next(checks, True),
            )

        assert result is None
        assert not (out_dir / "sample" / "input_data.json").exists()

    def test_cancel_mid_run_without_progress_terminates_pool(self, tmp_path):
        import loctran.extract as ext

        src = _make_fake_pdf(tmp_path)
        out_dir = tmp_path / "outputs"
        img1 = tmp_path / "slide_1.jpg"
        img1.write_bytes(b"\xff\xd8\xff")

        checks = iter([False, True])

        with (
            patch("loctran.extract._probe_pdf_digital_pages", return_value=(None, {})),
            patch("loctran.extract.rasterize_pdf", return_value=[str(img1)]),
            patch(
                "loctran.extract.process_page",
                return_value=dict(_FAKE_PAGE_RESULT),
            ),
        ):
            result = ext.process_file(
                src,
                out_dir,
                cancel_check=lambda: next(checks, True),
            )

        assert result is None


class TestProcessFilesMerged:
    def test_merges_pdf_image_and_txt_in_order_with_collision_and_guards(
        self, tmp_path
    ):
        import json
        from PIL import Image

        import loctran.extract as ext
        from loctran.extraction import process_files_merged as reexported_pfm

        assert reexported_pfm is ext.process_files_merged

        pdf_in = tmp_path / "part1.pdf"
        pdf_in.write_bytes(b"%PDF-1.4\n" + b"0" * 64)
        png_in = tmp_path / "part2.png"
        Image.new("RGB", (80, 60), "white").save(png_in)
        txt_in = tmp_path / "part3.txt"
        txt_in.write_text("First text block.\n\nSecond text block.", encoding="utf-8")

        fake_slide = tmp_path / "fake_raster_1.jpg"
        Image.new("RGB", (100, 80), "white").save(fake_slide)

        def _fake_rasterize(_pdf, img_dir, **_kw):
            dst = Path(img_dir) / "slide_1.jpg"
            dst.write_bytes(fake_slide.read_bytes())
            return [str(dst)]

        def _fake_process_page(task):
            return {
                "slide_num": task[2] + 1,
                "segments": [
                    {"text": f"Seg from {Path(task[0]).name}", "bbox": [1, 2, 30, 10]}
                ],
                "full_text": f"Seg from {Path(task[0]).name}",
                "image_path": task[1],
                "lang": "en",
            }

        out_base = tmp_path / "merged_outputs"
        progress_events: list[tuple[str, int]] = []

        with (
            patch.object(ext, "_probe_pdf_digital_pages", return_value=(None, {})),
            patch.object(ext, "rasterize_pdf", side_effect=_fake_rasterize),
            patch.object(ext, "process_page", side_effect=_fake_process_page),
        ):
            doc_dir = reexported_pfm(
                [pdf_in, png_in, txt_in],
                out_base,
                merged_name="combined_pack",
                progress_callback=lambda m, p: progress_events.append((m, p)),
            )
            assert doc_dir is not None
            assert doc_dir == out_base / "combined_pack"
            assert progress_events and progress_events[-1][1] == 100

            slides = json.loads(
                (doc_dir / "input_data.json").read_text(encoding="utf-8")
            )
            assert len(slides) == 4
            assert [s["slide_num"] for s in slides] == [1, 2, 3, 4]
            assert [s["page"] for s in slides] == [1, 2, 3, 4]
            assert [s["source_file"] for s in slides] == [
                "part1.pdf",
                "part2.png",
                "part3.txt",
                "part3.txt",
            ]
            assert Path(slides[0]["image_path"]).name == "slide_1.jpg"
            assert Path(slides[0]["image_path"]).is_file()
            assert Path(slides[1]["image_path"]).name == "slide_2.png"
            assert Path(slides[1]["image_path"]).is_file()
            assert slides[2]["image_path"] is None
            assert slides[3]["image_path"] is None

            # Second & third runs into non-empty target directory append sequential _2, _3
            doc_dir_2 = reexported_pfm(
                [txt_in],
                out_base,
                merged_name="combined_pack",
            )
            doc_dir_3 = reexported_pfm(
                [txt_in],
                out_base,
                merged_name="combined_pack",
            )
            assert doc_dir_2 is not None and doc_dir_2.name == "combined_pack_2"
            assert doc_dir_3 is not None and doc_dir_3.name == "combined_pack_3"

            # source_names overrides UUID-prefixed staged filenames & strips traversal
            staged_a = tmp_path / "e286ff24-1111_alpha.txt"
            staged_b = tmp_path / "884f5adb-2222_bravo.txt"
            staged_a.write_text("Alpha paragraph.", encoding="utf-8")
            staged_b.write_text("Bravo paragraph.", encoding="utf-8")
            named_dir = reexported_pfm(
                [staged_a, staged_b],
                out_base,
                source_names=["../clean_alpha.txt", "clean_bravo.txt"],
            )
            assert named_dir is not None
            assert named_dir.name == "clean_alpha_merged"
            named_slides = json.loads(
                (named_dir / "input_data.json").read_text(encoding="utf-8")
            )
            assert [s["source_file"] for s in named_slides] == [
                "clean_alpha.txt",
                "clean_bravo.txt",
            ]
            assert (
                reexported_pfm(
                    [staged_a, staged_b], out_base, source_names=["only_one.txt"]
                )
                is None
            )

        # Guard & cancellation branches
        assert reexported_pfm([], out_base) is None
        assert reexported_pfm([tmp_path / "missing.pdf"], out_base) is None
        bad_ext = tmp_path / "unsupported.docx"
        bad_ext.write_bytes(b"PK")
        assert reexported_pfm([bad_ext], out_base) is None
        assert reexported_pfm([txt_in], out_base, cancel_check=lambda: True) is None

        empty_txt = tmp_path / "empty.txt"
        empty_txt.write_text("   \n\n  ", encoding="utf-8")
        assert reexported_pfm([empty_txt], out_base) is None
