"""Additional tests for loctran/extract.py to cover uncovered lines."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from loctran.exceptions import DependencyError


# ---------------------------------------------------------------------------
# Lazy-loader success & error paths
# ---------------------------------------------------------------------------


class TestLazyLoaderSuccess:
    def test_get_pytesseract_returns_module(self):
        import loctran.extract as ext

        fake = MagicMock()
        with patch.dict(sys.modules, {"pytesseract": fake}):
            result = ext._get_pytesseract()
        assert result is fake

    def test_get_pdfplumber_returns_module(self):
        import loctran.extract as ext

        fake = MagicMock()
        with patch.dict(sys.modules, {"pdfplumber": fake}):
            result = ext._get_pdfplumber()
        assert result is fake

    def test_get_ollama_returns_module(self):
        import loctran.extract as ext

        fake = MagicMock()
        with patch.dict(sys.modules, {"ollama": fake}):
            result = ext._get_ollama()
        assert result is fake

    def test_get_ollama_raises_when_missing(self):
        import loctran.extract as ext

        with patch.dict(sys.modules, {"ollama": None}):
            with pytest.raises(DependencyError, match="ollama"):
                ext._get_ollama()

    def test_get_cv2_raises_when_missing(self):
        import loctran.extract as ext

        with patch.dict(sys.modules, {"cv2": None}):
            with pytest.raises(DependencyError, match="opencv"):
                ext._get_cv2()

    def test_get_pillow_image_returns_module(self):
        import loctran.extract as ext

        result = ext._get_pillow_image()
        from PIL import Image

        assert result is Image

    def test_get_pillow_image_raises_when_missing(self):
        import loctran.extract as ext

        with patch.dict(sys.modules, {"PIL": None, "PIL.Image": None}):
            with pytest.raises(DependencyError, match="Pillow"):
                ext._get_pillow_image()


class TestGetOllamaClient:
    def test_returns_client_with_default_timeout(self):
        import loctran.extract as ext

        fake_ollama = MagicMock()
        with patch.object(ext, "_get_ollama", return_value=fake_ollama):
            ext._get_ollama_client()
        fake_ollama.Client.assert_called_once()

    def test_custom_timeout(self):
        import loctran.extract as ext

        fake_ollama = MagicMock()
        with patch.object(ext, "_get_ollama", return_value=fake_ollama):
            ext._get_ollama_client(timeout=30)
        fake_ollama.Client.assert_called_once_with(timeout=30)


# ---------------------------------------------------------------------------
# _configure_tesseract_path
# ---------------------------------------------------------------------------


class TestConfigureTesseractPath:
    def test_uses_shutil_which(self):
        import loctran.extract as ext

        fake_pytess = MagicMock()
        with (
            patch.object(ext, "_get_pytesseract", return_value=fake_pytess),
            patch("loctran.extract.shutil.which", return_value="/usr/bin/tesseract"),
        ):
            result = ext._configure_tesseract_path()
        assert fake_pytess.pytesseract.tesseract_cmd == "/usr/bin/tesseract"
        assert result is fake_pytess

    def test_falls_back_to_known_paths(self):
        import loctran.extract as ext

        fake_pytess = MagicMock()
        with (
            patch.object(ext, "_get_pytesseract", return_value=fake_pytess),
            patch("loctran.extract.shutil.which", return_value=None),
            patch(
                "loctran.extract.os.path.exists",
                side_effect=lambda p: p == "/opt/homebrew/bin/tesseract",
            ),
        ):
            result = ext._configure_tesseract_path()
        assert fake_pytess.pytesseract.tesseract_cmd == "/opt/homebrew/bin/tesseract"
        assert result is fake_pytess


# ---------------------------------------------------------------------------
# _get_tesseract_langs / _iso_to_tesseract_lang
# ---------------------------------------------------------------------------


class TestGetTesseractLangs:
    def test_returns_langs(self):
        import loctran.extract as ext

        fake_pytess = MagicMock()
        fake_pytess.get_languages.return_value = ["eng", "fra", "deu"]
        with patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess):
            result = ext._get_tesseract_langs()
        assert result == {"eng", "fra", "deu"}

    def test_returns_eng_on_exception(self):
        import loctran.extract as ext

        with patch.object(
            ext, "_configure_tesseract_path", side_effect=RuntimeError("oops")
        ):
            result = ext._get_tesseract_langs()
        assert result == {"eng"}


class TestIsoToTesseractLang:
    def test_direct_match(self):
        import loctran.extract as ext

        assert ext._iso_to_tesseract_lang("fr") == "fra"
        assert ext._iso_to_tesseract_lang("ja") == "jpn"
        assert ext._iso_to_tesseract_lang("fa") == "fas"
        assert ext._iso_to_tesseract_lang("id") == "ind"
        assert ext._iso_to_tesseract_lang("en") == "eng"

    def test_display_language_names(self):
        import loctran.extract as ext

        assert ext._iso_to_tesseract_lang("French") == "fra"
        assert ext._iso_to_tesseract_lang("Japanese") == "jpn"
        assert ext._iso_to_tesseract_lang("Chinese (Simplified)") == "chi_sim"
        assert ext._iso_to_tesseract_lang("Chinese (Traditional)") == "chi_tra"
        assert ext._iso_to_tesseract_lang("Persian") == "fas"
        assert ext._iso_to_tesseract_lang("Indonesian") == "ind"
        assert ext._iso_to_tesseract_lang("  French  ") == "fra"

    def test_tesseract_codes_passthrough(self):
        import loctran.extract as ext

        assert ext._iso_to_tesseract_lang("fra") == "fra"
        assert ext._iso_to_tesseract_lang("jpn") == "jpn"
        assert ext._iso_to_tesseract_lang("chi_sim") == "chi_sim"
        assert ext._iso_to_tesseract_lang("chi_tra") == "chi_tra"
        assert ext._iso_to_tesseract_lang("fas") == "fas"
        assert ext._iso_to_tesseract_lang("ind") == "ind"

    def test_prefix_match(self):
        import loctran.extract as ext

        assert ext._iso_to_tesseract_lang("zh-CN") == "chi_sim"

    def test_no_match_returns_none(self):
        import loctran.extract as ext

        assert ext._iso_to_tesseract_lang("xx") is None
        assert ext._iso_to_tesseract_lang("Klingon") is None
        assert ext._iso_to_tesseract_lang("") is None
        assert ext._iso_to_tesseract_lang("   ") is None

    def test_normalized(self):
        import loctran.extract as ext

        assert ext._iso_to_tesseract_lang("ZH_TW") == "chi_tra"


# ---------------------------------------------------------------------------
# rasterize_pdf error paths
# ---------------------------------------------------------------------------


class TestRasterizePdfErrors:
    def test_password_protected(self, tmp_path):
        import loctran.extract as ext

        from loctran.exceptions import ExtractionError

        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.side_effect = RuntimeError("password required")

        with patch.object(ext, "_get_pdfium", return_value=fake_pdfium):
            with pytest.raises(ExtractionError, match="password"):
                ext.rasterize_pdf("dummy.pdf", tmp_path)

    def test_zero_pages(self, tmp_path):
        import loctran.extract as ext

        from loctran.exceptions import ExtractionError

        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=0)
        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.return_value = fake_doc

        with patch.object(ext, "_get_pdfium", return_value=fake_pdfium):
            with pytest.raises(ExtractionError, match="no pages"):
                ext.rasterize_pdf("dummy.pdf", tmp_path)

    def test_large_pdf_warns(self, tmp_path):
        import loctran.extract as ext

        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_pil = MagicMock()
        fake_bitmap.to_pil.return_value = fake_pil
        fake_page.render.return_value = fake_bitmap

        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=301)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)

        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.return_value = fake_doc

        with (
            patch.object(ext, "_get_pdfium", return_value=fake_pdfium),
            patch("loctran.extract.logger") as mock_logger,
        ):
            paths = ext.rasterize_pdf("dummy.pdf", tmp_path)
        mock_logger.warning.assert_called()
        assert len(paths) == 301

    def test_open_failure_wrapped(self, tmp_path):
        import loctran.extract as ext

        from loctran.exceptions import ExtractionError

        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.side_effect = TypeError("unexpected")

        with patch.object(ext, "_get_pdfium", return_value=fake_pdfium):
            with pytest.raises(ExtractionError, match="Failed to open PDF"):
                ext.rasterize_pdf("dummy.pdf", tmp_path)

    def test_render_failure_wrapped(self, tmp_path):
        import loctran.extract as ext

        from loctran.exceptions import ExtractionError

        fake_page = MagicMock()
        fake_page.render.side_effect = RuntimeError("render fail")
        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=1)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)
        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.return_value = fake_doc

        with patch.object(ext, "_get_pdfium", return_value=fake_pdfium):
            with pytest.raises(ExtractionError, match="Failed to rasterize"):
                ext.rasterize_pdf("dummy.pdf", tmp_path)


# ---------------------------------------------------------------------------
# ocr_with_ollama edge cases
# ---------------------------------------------------------------------------


class TestOcrWithOllamaEdge:
    def test_returns_none_when_no_message_key(self):
        import loctran.extract as ext

        mock_client = MagicMock()
        mock_client.chat.return_value = {"other_key": "stuff"}
        with patch("loctran.extract._get_ollama_client", return_value=mock_client):
            result = ext.ocr_with_ollama("dummy.jpg")
        assert result is None


# ---------------------------------------------------------------------------
# _preprocess_image
# ---------------------------------------------------------------------------


class TestPreprocessImage:
    def test_returns_original_on_convert_error(self):
        import loctran.extract as ext

        bad_img = MagicMock()
        bad_img.convert.side_effect = RuntimeError("corrupt bitmap")
        assert ext._preprocess_image(bad_img) is bad_img

    def test_pure_pillow_adaptive_threshold_produces_binary_l_image(self):
        import loctran.extract as ext

        from PIL import Image, ImageDraw

        img = Image.new("RGB", (120, 60), color=(250, 250, 250))
        draw = ImageDraw.Draw(img)
        draw.rectangle([40, 20, 80, 40], fill=(15, 15, 15))

        with patch.object(
            ext, "_get_cv2", side_effect=AssertionError("cv2 must not be used")
        ):
            result = ext._preprocess_image(img)

        assert result.mode == "L"
        assert result.getpixel((5, 5)) == 255
        assert result.getpixel((60, 30)) == 0


# ---------------------------------------------------------------------------
# _merge_paragraph_segments edge cases
# ---------------------------------------------------------------------------


class TestMergeParagraphEdgeCases:
    def _seg(self, text, x, y, w, h, wh=None, cw=None, ai=False):
        s = {
            "text": text,
            "bbox": [x, y, w, h],
            "min_word_height": wh or h,
            "method": "Tesseract",
        }
        if cw is not None:
            s["char_width"] = cw
        if ai:
            s["ai_ocr_fallback"] = True
        return s

    def test_zero_height_prevents_merge(self):
        import loctran.extract as ext

        segs = [
            self._seg("A", 10, 10, 200, 0, wh=0),
            self._seg("B", 10, 12, 200, 18, wh=16),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 2

    def test_zero_width_prevents_merge(self):
        import loctran.extract as ext

        segs = [
            self._seg("A", 10, 10, 0, 18, wh=16),
            self._seg("B", 10, 30, 200, 18, wh=16),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 2

    def test_one_sided_char_width_preserved(self):
        import loctran.extract as ext

        segs = [
            self._seg("A", 10, 10, 200, 18, wh=16, cw=8.0),
            self._seg("B", 10, 30, 200, 18, wh=16),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 1
        assert result[0]["char_width"] == 8.0

    def test_ai_ocr_fallback_propagated(self):
        import loctran.extract as ext

        segs = [
            self._seg("A", 10, 10, 200, 18, wh=16, ai=True),
            self._seg("B", 10, 30, 200, 18, wh=16),
        ]
        result = ext._merge_paragraph_segments(segs)
        assert len(result) == 1
        assert result[0].get("ai_ocr_fallback") is True


# ---------------------------------------------------------------------------
# _median_char_width
# ---------------------------------------------------------------------------


class TestMedianCharWidth:
    def test_empty_returns_none(self):
        import loctran.extract as ext

        assert ext._median_char_width([]) is None

    def test_returns_median(self):
        import loctran.extract as ext

        words = [
            {"text": "ab", "width": 20},
            {"text": "cde", "width": 30},
            {"text": "f", "width": 8},
        ]
        result = ext._median_char_width(words)
        assert result == 10.0


# ---------------------------------------------------------------------------
# process_individual_segment
# ---------------------------------------------------------------------------


class TestProcessIndividualSegment:
    def _word(self, text, left, top, width, height, conf=90):
        return {
            "text": text,
            "left": left,
            "top": top,
            "width": width,
            "height": height,
            "conf": conf,
        }

    def test_empty_word_list_noop(self):
        import loctran.extract as ext

        segments = []
        ext.process_individual_segment([], segments, "img.jpg", False, None)
        assert segments == []

    def test_basic_segment_created(self):
        import loctran.extract as ext

        segments = []
        words = [self._word("Hello", 10, 20, 50, 15)]
        ext.process_individual_segment(words, segments, "img.jpg", False, None)
        assert len(segments) == 1
        assert segments[0]["text"] == "Hello"
        assert segments[0]["method"] == "Dual-Pass OCR"

    def test_outlier_height_clamped(self):
        import loctran.extract as ext

        segments = []
        words = [
            self._word("A", 10, 20, 30, 15),
            self._word("B", 50, 20, 30, 15),
            self._word("C", 90, 20, 30, 200),
        ]
        ext.process_individual_segment(words, segments, "img.jpg", False, None)
        assert len(segments) == 1
        assert segments[0]["bbox"][3] < 200

    def _fake_tempfile(self, tmp_path):
        """Return a mock NamedTemporaryFile whose .name is a real path."""
        tmp_file = tmp_path / "crop.jpg"
        tmp_file.write_bytes(b"\xff\xd8\xff")
        mock_tf = MagicMock()
        mock_tf.__enter__ = lambda s: s
        mock_tf.__exit__ = lambda *a: False
        type(mock_tf).name = property(lambda s: str(tmp_file))
        return mock_tf

    def test_ai_ocr_replaces_text(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        img = Image.new("RGB", (200, 100), "white")
        segments = []
        words = [self._word("garbled", 10, 20, 50, 30)]

        with (
            patch(
                "loctran.extract.ocr_with_ollama",
                return_value="Clean text",
            ),
            patch(
                "loctran.extract.tempfile.NamedTemporaryFile",
                return_value=self._fake_tempfile(tmp_path),
            ),
        ):
            ext.process_individual_segment(
                words, segments, "img.jpg", True, img, "glm-ocr"
            )

        assert len(segments) == 1
        assert segments[0]["text"] == "Clean text"
        assert segments[0]["method"] == "AI OCR (Segment)"

    def test_ai_ocr_fallback_when_returns_none(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        img = Image.new("RGB", (200, 100), "white")
        segments = []
        words = [self._word("garbled", 10, 20, 50, 30)]

        with (
            patch("loctran.extract.ocr_with_ollama", return_value=None),
            patch(
                "loctran.extract.tempfile.NamedTemporaryFile",
                return_value=self._fake_tempfile(tmp_path),
            ),
        ):
            ext.process_individual_segment(
                words, segments, "img.jpg", True, img, "glm-ocr"
            )

        assert len(segments) == 1
        assert segments[0].get("ai_ocr_fallback") is True

    def test_ai_ocr_exception_sets_fallback(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        img = Image.new("RGB", (200, 100), "white")
        segments = []
        words = [self._word("text", 10, 20, 50, 30)]

        with (
            patch(
                "loctran.extract.ocr_with_ollama",
                side_effect=RuntimeError("fail"),
            ),
            patch(
                "loctran.extract.tempfile.NamedTemporaryFile",
                return_value=self._fake_tempfile(tmp_path),
            ),
        ):
            ext.process_individual_segment(
                words, segments, "img.jpg", True, img, "glm-ocr"
            )

        assert len(segments) == 1
        assert segments[0].get("ai_ocr_fallback") is True

    def test_measured_char_width_set(self):
        import loctran.extract as ext

        segments = []
        words = [self._word("Hello", 10, 20, 50, 15)]
        ext.process_individual_segment(
            words, segments, "img.jpg", False, None, measured_char_width=7.5
        )
        assert segments[0]["char_width"] == 7.5

    def test_no_word_heights_fallback(self):
        import loctran.extract as ext

        segments = []
        words = [self._word("x", 10, 20, 50, 0)]
        ext.process_individual_segment(words, segments, "img.jpg", False, None)
        assert len(segments) == 1

    def test_low_conf_uses_full_wordlist_for_geometry(self):
        import loctran.extract as ext

        segments = []
        words = [self._word("x", 10, 20, 50, 15, conf=10)]
        ext.process_individual_segment(words, segments, "img.jpg", False, None)
        assert len(segments) == 1


# ---------------------------------------------------------------------------
# _bbox_iou_exceeds
# ---------------------------------------------------------------------------


class TestBboxIouExceeds:
    def test_overlapping_boxes(self):
        import loctran.extract as ext

        a = [0, 0, 100, 100]
        b = [50, 50, 100, 100]
        assert ext._bbox_iou_exceeds(a, b, 0.1) is True

    def test_non_overlapping_boxes(self):
        import loctran.extract as ext

        a = [0, 0, 50, 50]
        b = [100, 100, 50, 50]
        assert ext._bbox_iou_exceeds(a, b, 0.1) is False

    def test_threshold_check(self):
        import loctran.extract as ext

        a = [0, 0, 100, 100]
        b = [90, 90, 100, 100]
        assert ext._bbox_iou_exceeds(a, b, 0.5) is False


# ---------------------------------------------------------------------------
# get_segments_hybrid deeper branches
# ---------------------------------------------------------------------------


class TestGetSegmentsHybridBranches:
    def _make_data(self, texts, lefts, tops, widths, heights, confs):
        return {
            "text": texts,
            "left": lefts,
            "top": tops,
            "width": widths,
            "height": heights,
            "conf": confs,
        }

    def _empty_data(self):
        return self._make_data([], [], [], [], [], [])

    def _img(self, tmp_path, w=200, h=100):
        from PIL import Image

        p = tmp_path / "page.jpg"
        Image.new("RGB", (w, h), "white").save(p)
        return str(p)

    def test_source_lang_maps_to_tesseract(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        data = self._make_data(["Bonjour"], [10], [20], [50], [15], [90])
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            self._empty_data(),
            self._empty_data(),
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng", "fra"}),
            patch.object(ext, "_preprocess_image", side_effect=lambda im: im),
        ):
            segs = ext.get_segments_hybrid(ip, source_lang="fr")

        assert len(segs) >= 1

    def test_source_lang_not_installed_warns(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        data = self._make_data(["Hello"], [10], [20], [50], [15], [90])
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            self._empty_data(),
            self._empty_data(),
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng"}),
            patch("loctran.extract.logger") as mock_logger,
        ):
            ext.get_segments_hybrid(ip, source_lang="fr")
        mock_logger.warning.assert_called()

    def test_sparse_pass_triggered_for_few_words(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        data = self._make_data(["Hi"], [10], [20], [50], [15], [90])
        sparse_data = self._make_data(["Extra"], [100], [20], [50], [15], [85])
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            sparse_data,
            self._empty_data(),
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_preprocess_image", side_effect=lambda im: im),
        ):
            segs = ext.get_segments_hybrid(ip, use_ai=False)

        assert len(segs) >= 1

    def test_inverted_pass_skipped_when_dense(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        texts = [f"word{i}" for i in range(35)]
        data = self._make_data(
            texts,
            [10 * i for i in range(35)],
            [20] * 35,
            [40] * 35,
            [15] * 35,
            [90] * 35,
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [data]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
        ):
            ext.get_segments_hybrid(ip, use_ai=False)

        assert fake_pytess.image_to_data.call_count == 1

    def test_rotation_detection_reruns_ocr(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        few_data = self._make_data(["Hi"], [10], [20], [50], [15], [90])
        rotated_data = self._make_data(
            ["Rotated", "text"],
            [10, 80],
            [20, 20],
            [50, 50],
            [15, 15],
            [90, 85],
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_osd.return_value = {"rotate": 90}
        fake_pytess.image_to_data.side_effect = [
            few_data,
            rotated_data,
            self._empty_data(),
            self._empty_data(),
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
        ):
            ext.get_segments_hybrid(ip, use_ai=False)

        fake_pytess.image_to_osd.assert_called_once()

    def test_auto_detect_reruns_with_detected_lang(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        texts = [f"mot{i}" for i in range(15)]
        data = self._make_data(
            texts,
            [10 * i for i in range(15)],
            [20] * 15,
            [40] * 15,
            [15] * 15,
            [90] * 15,
        )
        rerun_data = self._make_data(
            ["Bonjour", "monde"],
            [10, 80],
            [20, 20],
            [50, 50],
            [15, 15],
            [90, 85],
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [data, rerun_data]

        mock_detect = MagicMock()
        mock_detect.return_value = [MagicMock(lang="fr")]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch("loctran.extract.detect_langs", mock_detect),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng", "fra"}),
        ):
            ext.get_segments_hybrid(ip, source_lang="auto")

        assert fake_pytess.image_to_data.call_count >= 2

    def test_unrecognised_source_lang_falls_back_to_auto_detect(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        texts = [f"mot{i}" for i in range(35)]
        data = self._make_data(
            texts,
            [10 * i for i in range(35)],
            [20] * 35,
            [40] * 35,
            [15] * 35,
            [90] * 35,
        )
        rerun_data = self._make_data(
            ["Bonjour", "monde"],
            [10, 80],
            [20, 20],
            [50, 50],
            [15, 15],
            [90, 85],
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            rerun_data,
            self._empty_data(),
        ]

        mock_detect = MagicMock()
        mock_detect.return_value = [MagicMock(lang="fr")]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch("loctran.extract.detect_langs", mock_detect),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng", "fra"}),
            patch("loctran.extract.logger") as mock_logger,
        ):
            segs = ext.get_segments_hybrid(ip, source_lang="Klingon")

        mock_logger.warning.assert_called()
        mock_detect.assert_called_once()
        assert fake_pytess.image_to_data.call_count >= 2
        rerun_langs = [
            c.kwargs.get("lang") for c in fake_pytess.image_to_data.call_args_list
        ]
        assert "fra+eng" in rerun_langs
        assert any("Bonjour" in s["text"] for s in segs)

    def test_single_pass_hocr_parses_words_and_font_px_without_second_call(
        self, tmp_path
    ):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path, w=400, h=120)
        word_spans = "".join(
            f"<span class='ocrx_word' title='bbox {10 + i * 10} 20 {18 + i * 10} 40; x_wconf 94'>w{i}</span> "
            for i in range(32)
        )
        hocr_xml = (
            "<div class='ocr_page'>"
            f"<span class='ocr_line' title='bbox 10 20 340 40; x_size 21.5'>{word_spans}</span>"
            "</div>"
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_pdf_or_hocr.return_value = hocr_xml.encode("utf-8")

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_hocr_line_sizes") as spy_second_hocr,
        ):
            segs = ext.get_segments_hybrid(ip, source_lang="en")

        assert len(segs) == 1
        assert segs[0]["font_px"] == 21.5
        fake_pytess.image_to_data.assert_not_called()
        spy_second_hocr.assert_not_called()

    def test_auto_detects_devanagari_via_osd_and_reruns_bilingual_hin_eng(
        self, tmp_path
    ):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path, w=400, h=120)
        # Initial eng pass yields low-confidence Latin gibberish on Devanagari glyphs
        low_conf_eng = self._make_data(
            [f"clc{i}" for i in range(12)],
            [10 + i * 25 for i in range(12)],
            [20] * 12,
            [20] * 12,
            [18] * 12,
            [42] * 12,
        )
        bilingual_hocr = (
            "<div class='ocr_page'>"
            "<span class='ocr_line' title='bbox 10 20 320 44; x_size 24.0'>"
            "<span class='ocrx_word' title='bbox 10 20 90 44; x_wconf 93'>विद्या</span> "
            "<span class='ocrx_word' title='bbox 96 20 180 44; x_wconf 95'>वाचस्पति</span> "
            "<span class='ocrx_word' title='bbox 190 20 320 44; x_wconf 96'>NISC</span>"
            "</span></div>"
        )

        seen_langs: list[str | None] = []

        def fake_hocr(img_obj, lang=None, extension="hocr"):
            seen_langs.append(lang)
            if lang == "hin+eng":
                return bilingual_hocr
            return b""

        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_pdf_or_hocr.side_effect = fake_hocr
        fake_pytess.image_to_data.return_value = low_conf_eng
        fake_pytess.image_to_osd.return_value = {
            "rotate": 0,
            "script": "Devanagari",
        }

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(
                ext, "_get_tesseract_langs", return_value={"eng", "hin", "fra"}
            ),
        ):
            segs = ext.get_segments_hybrid(ip, source_lang="auto")

        assert "hin+eng" in seen_langs
        joined = " ".join(s["text"] for s in segs)
        assert "विद्या" in joined and "NISC" in joined

    def test_bilingual_low_conf_crop_osd_detects_devanagari_when_full_page_votes_latin(
        self, tmp_path
    ):
        import loctran.extract as ext

        from PIL import Image, ImageDraw

        # Draw dark ink in both Hindi bands (y=45..67, y=320..342) AND interleaved
        # English band (x=50..520, y=190..212) to verify high_ws white-masking (#62/#63)
        page_im = Image.new("RGB", (600, 400), (255, 255, 255))
        draw = ImageDraw.Draw(page_im)
        draw.rectangle([60, 45, 330, 67], fill=(15, 15, 15))
        draw.rectangle([50, 190, 520, 212], fill=(15, 15, 15))
        draw.rectangle([60, 320, 330, 342], fill=(15, 15, 15))
        ip_path = tmp_path / "interleaved_bilingual.png"
        page_im.save(ip_path)
        ip = str(ip_path)

        # Mixed bilingual page: 8 high-conf English words sandwiched vertically between
        # 8 low-conf Hindi-as-ASCII gibberish words across top and bottom bands.
        texts = (
            [f"gib{i}" for i in range(4)]
            + [
                "NATIONAL",
                "INSTITUTE",
                "OF",
                "ADVANCED",
                "RESEARCH",
                "DOCTOR",
                "OF",
                "PHILOSOPHY",
            ]
            + [f" low{i}" for i in range(4)]
        )
        lefts = (
            [60 + i * 70 for i in range(4)]
            + [50 + i * 60 for i in range(8)]
            + [60 + i * 70 for i in range(4)]
        )
        tops = [45] * 4 + [190] * 8 + [320] * 4
        widths = [55] * 4 + [50] * 8 + [55] * 4
        heights = [22] * 16
        confs = [38] * 4 + [94] * 8 + [41] * 4
        mixed_eng_pass = self._make_data(texts, lefts, tops, widths, heights, confs)

        bilingual_hocr = (
            "<div class='ocr_page'>"
            "<span class='ocr_line' title='bbox 50 40 520 70; x_size 26.0'>"
            "<span class='ocrx_word' title='bbox 50 40 160 70; x_wconf 94'>राष्ट्रीय</span> "
            "<span class='ocrx_word' title='bbox 170 40 320 70; x_wconf 95'>विज्ञान</span> "
            "<span class='ocrx_word' title='bbox 330 40 520 70; x_wconf 93'>अनुसंधान</span>"
            "</span>"
            "<span class='ocr_line' title='bbox 50 185 540 215; x_size 24.0'>"
            "<span class='ocrx_word' title='bbox 50 185 260 215; x_wconf 96'>DOCTOR</span> "
            "<span class='ocrx_word' title='bbox 270 185 540 215; x_wconf 97'>PHILOSOPHY</span>"
            "</span></div>"
        )

        seen_langs: list[str | None] = []
        seen_osd_sizes: list[tuple[int, int]] = []
        seen_configs: list[str | None] = []
        masked_probe_verified = False

        def fake_hocr(img_obj, lang=None, extension="hocr"):
            seen_langs.append(lang)
            if lang == "hin+eng":
                return bilingual_hocr
            return b""

        def fake_osd(img_obj, config=None, output_type=None):
            nonlocal masked_probe_verified
            seen_osd_sizes.append(img_obj.size)
            seen_configs.append(config)
            # First probe is masked.crop((lx0, ly0, lx1, ly1)) where lx0=36, ly0=21:
            # verify interleaved English ink at page (80, 200) -> crop (44, 179) was
            # masked white (255,255,255) while Hindi ink at page (80, 55) -> crop (44, 34) stayed dark!
            if img_obj.size == (313, 345):
                eng_px = img_obj.getpixel((80 - 36, 200 - 21))
                hin_px = img_obj.getpixel((80 - 36, 55 - 21))
                if eng_px == (255, 255, 255) and hin_px == (15, 15, 15):
                    masked_probe_verified = True
                    return "Rotate: 0\nScript: Devanagari\nScript confidence: 36.67\n"
            return {"rotate": 0, "script": "Latin"}

        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_pdf_or_hocr.side_effect = fake_hocr
        fake_pytess.image_to_data.return_value = mixed_eng_pass
        fake_pytess.image_to_osd.side_effect = fake_osd

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(
                ext, "_get_tesseract_langs", return_value={"eng", "hin", "fra"}
            ),
        ):
            segs = ext.get_segments_hybrid(ip, source_lang="auto")

        # Masked low-confidence crop was probed FIRST with min_characters_to_try=10
        assert seen_osd_sizes and seen_osd_sizes[0] == (313, 345)
        assert masked_probe_verified is True
        assert seen_configs[0] == "-c min_characters_to_try=10"
        assert "hin+eng" in seen_langs
        joined = " ".join(s["text"] for s in segs)
        assert "विज्ञान" in joined and "PHILOSOPHY" in joined

    def test_auto_detect_lang_not_installed_warns(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        texts = [f"word{i}" for i in range(15)]
        data = self._make_data(
            texts,
            [10 * i for i in range(15)],
            [20] * 15,
            [40] * 15,
            [15] * 15,
            [90] * 15,
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            self._empty_data(),
        ]

        mock_detect = MagicMock()
        mock_detect.return_value = [MagicMock(lang="ja")]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch("loctran.extract.detect_langs", mock_detect),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng"}),
            patch("loctran.extract.logger") as mock_logger,
        ):
            ext.get_segments_hybrid(ip, source_lang="auto")

        mock_logger.warning.assert_called()

    def test_exception_returns_empty_segments(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = RuntimeError("bad OCR")

        with (
            patch.object(
                ext,
                "_configure_tesseract_path",
                return_value=fake_pytess,
            ),
            patch.object(ext, "_get_pillow_image", return_value=Image),
        ):
            segs = ext.get_segments_hybrid(ip)

        assert segs == []

    def test_dedup_by_iou(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        data = self._make_data(
            ["Hello", "Hello"],
            [10, 12],
            [20, 21],
            [50, 50],
            [15, 15],
            [90, 85],
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            self._empty_data(),
            self._empty_data(),
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_preprocess_image", side_effect=lambda im: im),
        ):
            segs = ext.get_segments_hybrid(ip, use_ai=False)

        assert len(segs) == 1

    def test_inverted_low_conf_filtered(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        ip = self._img(tmp_path)
        normal_data = self._make_data(["Hello"], [10], [20], [50], [15], [90])
        inv_data = self._make_data(["noise"], [200], [20], [50], [15], [30])
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            normal_data,
            self._empty_data(),
            inv_data,
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
        ):
            segs = ext.get_segments_hybrid(ip, use_ai=False)

        texts = " ".join(s["text"] for s in segs)
        assert "noise" not in texts

    def test_junk_char_filter(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        img_path = self._img(tmp_path, 400, 100)
        data = self._make_data(
            ["Hello", "|", "world"],
            [10, 80, 100],
            [20, 20, 20],
            [50, 4, 50],
            [15, 15, 15],
            [90, 90, 90],
        )
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_data.side_effect = [
            data,
            self._empty_data(),
            self._empty_data(),
        ]

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
        ):
            segs = ext.get_segments_hybrid(img_path, use_ai=False)

        all_text = " ".join(s["text"] for s in segs)
        assert "|" not in all_text


# ---------------------------------------------------------------------------
# process_page branches
# ---------------------------------------------------------------------------


class TestProcessPageBranches:
    def test_6_element_tuple_uses_auto_lang(self):
        import loctran.extract as ext

        fake_segs = [{"text": "test", "bbox": [0, 0, 10, 10]}]
        with patch.object(ext, "get_segments_hybrid", return_value=fake_segs):
            result = ext.process_page(
                ("dummy.pdf", "img.jpg", 0, False, True, "glm-ocr")
            )
        assert result["segments"] == fake_segs

    def test_digital_sparse_falls_to_ocr_merge(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (200, 100), "white").save(image_path)

        words = [
            {
                "text": "tiny",
                "x0": 10,
                "x1": 14,
                "top": 10,
                "bottom": 12,
                "height": 2,
            },
        ]
        pre_digital = (1000.0, 1000.0, "x" * 60, words, [])
        ocr_segs = [{"text": "OCR text", "bbox": [100, 100, 50, 20]}]

        with (
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "get_segments_hybrid", return_value=ocr_segs),
        ):
            result = ext.process_page(
                (
                    "dummy.pdf",
                    str(image_path),
                    0,
                    False,
                    False,
                    "glm-ocr",
                    "auto",
                    pre_digital,
                )
            )

        assert any("OCR text" in s["text"] for s in result["segments"])

    def test_full_page_ai_ocr_fallback(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (200, 100), "white").save(image_path)

        with (
            patch.object(ext, "get_segments_hybrid", return_value=[]),
            patch.object(ext, "ocr_with_ollama", return_value="AI OCR text"),
        ):
            result = ext.process_page(
                ("dummy.pdf", str(image_path), 0, True, True, "glm-ocr", "auto")
            )

        assert len(result["segments"]) == 1
        assert result["segments"][0]["method"] == "AI OCR (Page)"

    def test_full_page_ai_ocr_fallback_fails(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (200, 100), "white").save(image_path)

        with (
            patch.object(ext, "get_segments_hybrid", return_value=[]),
            patch.object(ext, "ocr_with_ollama", side_effect=RuntimeError("fail")),
        ):
            result = ext.process_page(
                ("dummy.pdf", str(image_path), 0, True, True, "glm-ocr", "auto")
            )

        assert result["segments"] == []

    def test_digital_exception_falls_to_ocr(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (200, 100), "white").save(image_path)

        ocr_segs = [{"text": "fallback", "bbox": [0, 0, 50, 20]}]

        with (
            patch.object(ext, "_get_pdfium", side_effect=RuntimeError("bad pdfium")),
            patch.object(ext, "get_segments_hybrid", return_value=ocr_segs),
        ):
            result = ext.process_page(
                ("dummy.pdf", str(image_path), 0, False, False, "glm-ocr", "auto")
            )

        assert result["segments"] == ocr_segs

    def test_outer_exception_sets_error_text(self):
        import loctran.extract as ext

        with patch.object(
            ext,
            "get_segments_hybrid",
            side_effect=RuntimeError("total failure"),
        ):
            result = ext.process_page(
                ("dummy.pdf", "nonexistent.jpg", 0, False, True, "glm-ocr", "auto")
            )

        assert "Error" in result["full_text"]

    def test_digital_with_column_gap_splits(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (800, 400), "white").save(image_path)

        words = [
            {
                "text": "Left",
                "x0": 10,
                "x1": 60,
                "top": 10,
                "bottom": 50,
                "height": 40,
            },
            {
                "text": "Right",
                "x0": 400,
                "x1": 600,
                "top": 10,
                "bottom": 50,
                "height": 40,
            },
        ]
        pre_digital = (800.0, 400.0, "x" * 70, words, [])

        with patch.object(ext, "_get_pillow_image", return_value=Image):
            result = ext.process_page(
                (
                    "dummy.pdf",
                    str(image_path),
                    0,
                    False,
                    False,
                    "glm-ocr",
                    "auto",
                    pre_digital,
                )
            )

        assert len(result["segments"]) >= 2

    def test_digital_multiline(self, tmp_path):
        import loctran.extract as ext

        from PIL import Image

        image_path = tmp_path / "page.jpg"
        Image.new("RGB", (400, 200), "white").save(image_path)

        words = [
            {
                "text": "Line1",
                "x0": 10,
                "x1": 90,
                "top": 10,
                "bottom": 30,
                "height": 20,
            },
            {
                "text": "Line2",
                "x0": 10,
                "x1": 90,
                "top": 40,
                "bottom": 60,
                "height": 20,
            },
        ]
        pre_digital = (400.0, 200.0, "x" * 70, words, [])

        with patch.object(ext, "_get_pillow_image", return_value=Image):
            result = ext.process_page(
                (
                    "dummy.pdf",
                    str(image_path),
                    0,
                    False,
                    False,
                    "glm-ocr",
                    "auto",
                    pre_digital,
                )
            )

        assert len(result["segments"]) >= 1


# ---------------------------------------------------------------------------
# _process_text_file edge cases
# ---------------------------------------------------------------------------


class TestProcessTextFileEdge:
    def test_read_error_returns_none(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "bad.txt"
        txt.write_bytes(b"\x00\x01")
        doc_dir = tmp_path / "out"
        doc_dir.mkdir()
        with patch("builtins.open", side_effect=PermissionError("denied")):
            result = ext._process_text_file(
                txt, doc_dir, progress_callback=lambda m, p: None
            )
        assert result is None

    def test_single_paragraph_with_newlines_splits(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "one_block.txt"
        lines = "\n".join(f"Line {i}" for i in range(25))
        txt.write_text(lines, encoding="utf-8")
        doc_dir = tmp_path / "out"
        doc_dir.mkdir()
        with patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]):
            result = ext._process_text_file(txt, doc_dir)
        assert result is not None
        data = json.loads((doc_dir / "input_data.json").read_text())
        assert len(data) >= 2

    def test_langdetect_exception_uses_unknown(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "lang.txt"
        txt.write_text("Some text.\n\nAnother paragraph.", encoding="utf-8")
        doc_dir = tmp_path / "out"
        doc_dir.mkdir()
        with patch(
            "loctran.extract.detect_langs", side_effect=RuntimeError("no detect")
        ):
            result = ext._process_text_file(txt, doc_dir)
        assert result is not None
        data = json.loads((doc_dir / "input_data.json").read_text())
        assert data[0]["lang"] == "unknown"

    def test_empty_paragraphs_with_callback(self, tmp_path):
        import loctran.extract as ext

        txt = tmp_path / "empty.txt"
        txt.write_text("", encoding="utf-8")
        doc_dir = tmp_path / "out"
        doc_dir.mkdir()
        calls = []
        result = ext._process_text_file(
            txt, doc_dir, progress_callback=lambda m, p: calls.append((m, p))
        )
        assert result is None
        assert any("No text" in m for m, _ in calls)


# ---------------------------------------------------------------------------
# process_file additional branches
# ---------------------------------------------------------------------------


class TestProcessFileEdge:
    def test_image_file_no_callback(self, tmp_path):
        import loctran.extract as ext

        src = tmp_path / "photo.jpg"
        src.write_bytes(b"\xff\xd8\xff")
        out = tmp_path / "outputs"

        fake_result = {
            "slide_num": 1,
            "segments": [{"text": "test", "bbox": [0, 0, 10, 10]}],
            "full_text": "test",
            "image_path": None,
            "lang": "en",
        }
        with (
            patch("loctran.extract.process_page", return_value=fake_result),
            patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]),
        ):
            result = ext.process_file(src, out)

        assert result is not None

    def test_lang_detection_exception_sets_unknown(self, tmp_path):
        import loctran.extract as ext

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        out = tmp_path / "outputs"
        img1 = tmp_path / "slide_1.jpg"
        img2 = tmp_path / "slide_2.jpg"
        img1.write_bytes(b"\xff\xd8\xff")
        img2.write_bytes(b"\xff\xd8\xff")

        def fake_proc_page(task):
            return {
                "slide_num": task[2] + 1,
                "segments": [{"text": "test", "bbox": [0, 0, 10, 10]}],
                "full_text": "This is a long enough string for detection to run on it",
                "image_path": task[1],
                "lang": "unknown",
            }

        with (
            patch("loctran.extract._probe_pdf_digital_pages", return_value=(None, {})),
            patch(
                "loctran.extract.rasterize_pdf",
                return_value=[str(img1), str(img2)],
            ),
            patch("loctran.extract.process_page", side_effect=fake_proc_page),
            patch(
                "loctran.extract.detect_langs", side_effect=RuntimeError("no detect")
            ),
        ):
            result = ext.process_file(src, out, progress_callback=lambda _m, _p: None)

        assert result is not None
        data = json.loads((result / "input_data.json").read_text())
        assert len(data) == 2
        assert data[0]["lang"] == "unknown"

    def test_existing_dir_gets_timestamp_suffix(self, tmp_path):
        import loctran.extract as ext

        src = tmp_path / "doc.txt"
        src.write_text("Hello.\n\nWorld.", encoding="utf-8")
        out = tmp_path / "outputs"
        out.mkdir()
        existing = out / "doc"
        existing.mkdir()
        (existing / "old_file.txt").write_text("x")

        with patch("loctran.extract.detect_langs", return_value=[MagicMock(lang="en")]):
            result = ext.process_file(src, out)

        assert result is not None
        assert result != existing


# ---------------------------------------------------------------------------
# main() additional branches
# ---------------------------------------------------------------------------


class TestMainEdge:
    def test_main_with_output_arg(self, tmp_path):
        import loctran.extract as ext

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        out = tmp_path / "custom_out"

        with (
            patch("sys.argv", ["extract", str(src), "--output", str(out)]),
            patch("loctran.extract.check_dependencies", return_value=True),
            patch("loctran.extract.process_file") as mock_pf,
        ):
            ext.main()

        positional_args = mock_pf.call_args[0]
        assert Path(positional_args[1]) == out.resolve()

    def test_main_directory_input(self, tmp_path):
        import loctran.extract as ext

        pdf1 = tmp_path / "a.pdf"
        pdf1.write_bytes(b"%PDF-1.4")
        pdf2 = tmp_path / "b.pdf"
        pdf2.write_bytes(b"%PDF-1.4")

        with (
            patch("sys.argv", ["extract", str(tmp_path)]),
            patch("loctran.extract.check_dependencies", return_value=True),
            patch("loctran.extract.process_file") as mock_pf,
        ):
            ext.main()

        assert mock_pf.call_count == 2

    def test_main_aborts_when_deps_missing(self, tmp_path):
        import loctran.extract as ext

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")

        with (
            patch("sys.argv", ["extract", str(src)]),
            patch("loctran.extract.check_dependencies", return_value=False),
            patch("loctran.extract.process_file") as mock_pf,
        ):
            ext.main()

        mock_pf.assert_not_called()

    def test_main_with_source_lang(self, tmp_path):
        import loctran.extract as ext

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")

        with (
            patch(
                "sys.argv",
                ["extract", str(src), "--source-lang", "ja", "--force-ocr"],
            ),
            patch("loctran.extract.check_dependencies", return_value=True),
            patch("loctran.extract.process_file") as mock_pf,
        ):
            ext.main()

        call_kwargs = mock_pf.call_args
        assert call_kwargs[1]["source_lang"] == "ja"
        assert call_kwargs[1]["force_ocr"] is True


class TestPdfiumAndOsdFallbacks:
    def test_pdfium_page_size_and_font_size_fallbacks(self):
        from types import SimpleNamespace

        import loctran.extract as ext

        # get_width / get_height fallback & .width / .height fallback
        p_wh = SimpleNamespace(get_width=lambda: 595.0, get_height=lambda: 842.0)
        assert ext._get_pdfium_page_size(p_wh) == (595.0, 842.0)
        p_attr = SimpleNamespace(width=400, height=600)
        assert ext._get_pdfium_page_size(p_attr) == (400.0, 600.0)

        # _get_char_font_size via get_textobj().get_font_size() * matrix hypot(c, d)
        tobj = SimpleNamespace(
            get_font_size=lambda: 1.0,
            get_matrix=lambda: SimpleNamespace(c=0.0, d=14.0),
        )
        tp_obj = SimpleNamespace(get_textobj=lambda _idx: tobj)
        assert ext._get_char_font_size(tp_obj, 0) == pytest.approx(14.0)

        # _get_char_font_size via pdfium.raw.FPDFText_GetFontSize fallback
        fake_raw = SimpleNamespace(FPDFText_GetFontSize=lambda _tp, _idx: 11.5)
        with patch.object(
            ext, "_get_pdfium", return_value=SimpleNamespace(raw=fake_raw)
        ):
            assert ext._get_char_font_size(SimpleNamespace(), 0) == 11.5

    def test_extract_osd_info_string_output_and_few_words_osd_script_rerun(
        self, tmp_path
    ):
        from PIL import Image

        import loctran.extract as ext

        # String-format OSD fallback when Output.DICT raises TypeError
        fake_pt = MagicMock()
        fake_pt.Output.DICT = "dict"
        fake_pt.image_to_osd.side_effect = [
            TypeError("no dict"),
            "Page number: 0\nRotate: 180\nScript: Devanagari\n",
        ]
        angle, script = ext._extract_osd_info(fake_pt, "img")
        assert angle == 180
        assert script == "Devanagari"

        # Few-words (<10) initial pass triggers OSD script detection + hin+eng rerun
        ip = tmp_path / "few.jpg"
        Image.new("RGB", (300, 100), "white").save(ip)
        few_eng = {
            "text": ["clc"],
            "left": [10],
            "top": [20],
            "width": [30],
            "height": [18],
            "conf": [35],
        }
        hin_hocr = (
            "<div class='ocr_page'>"
            "<span class='ocr_line' title='bbox 10 20 200 42; x_size 20.0'>"
            "<span class='ocrx_word' title='bbox 10 20 90 42; x_wconf 95'>भारत</span> "
            "<span class='ocrx_word' title='bbox 100 20 200 42; x_wconf 94'>सरकार</span>"
            "</span></div>"
        )
        fake_pt2 = MagicMock()
        fake_pt2.Output.DICT = "dict"
        fake_pt2.image_to_pdf_or_hocr.side_effect = (
            lambda _im, lang=None, extension="hocr": (
                hin_hocr if lang == "hin+eng" else b""
            )
        )
        fake_pt2.image_to_data.return_value = few_eng
        fake_pt2.image_to_osd.return_value = "Rotate: 0\nScript: Devanagari\n"

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pt2),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng", "hin"}),
        ):
            segs = ext.get_segments_hybrid(str(ip), source_lang="auto")

        assert any("भारत" in s["text"] for s in segs)


class TestBrokenToUnicodeAndCrossScriptGuards:
    def test_has_corrupted_digital_encoding_all_three_signals_and_clean_negatives(self):
        import loctran.extract as ext

        # Signal A: replacement char \ufffd, raw (cid:...), C0/C1 controls, PUA in word
        assert ext._has_corrupted_digital_encoding(
            "राष्ट्रीय विज्ञान अनुसंधान सं\ufffdथान", []
        )
        assert ext._has_corrupted_digital_encoding(
            "Academic Council (cid:14) degree certificate", []
        )
        assert ext._has_corrupted_digital_encoding("bad\x01digital\x85layer", [])
        assert ext._has_corrupted_digital_encoding("सं\ue012थान प्रमाणपत्र", [])
        assert ext._has_corrupted_digital_encoding("\ue001 item \ue002", [])

        # Signal B: visual-order Indic pre-base matras / matra-after-matra / orphaned signs
        assert ext._has_corrupted_digital_encoding(
            "ि&1ा नािभकीय उEािध िकए िनधारRिरत", []
        )
        assert ext._has_corrupted_digital_encoding("िकए नािभकीय", [])

        # Signal C: intra-word non-Latin + ASCII letters, symbols, or sandwiched digits
        assert ext._has_corrupted_digital_encoding(
            "विKा पLिषद् शाMा नमूना को एतद् Pारा", []
        )
        assert ext._has_corrupted_digital_encoding("िव&ाान ए&ं )िण*त का रा+,ीय [दान", [])
        assert ext._has_corrupted_digital_encoding("समि&0&ि&1ालय ि&1ा", [])

        # Clean negatives: logical Unicode Devanagari (including nukta, anusvara,
        # candrabindu, visarga) + English + standalone Wingdings bullet \uf0b7
        clean_bilingual = (
            "राष्ट्रीय विज्ञान अनुसंधान संस्थान विद्या वाचस्पति की उपाधि प्रदान की जाती है। "
            "फ़ज़ल अतः चाँद NATIONAL INSTITUTE OF SCIENCE"
        )
        assert not ext._has_corrupted_digital_encoding(clean_bilingual, [])
        assert not ext._has_corrupted_digital_encoding(
            "\uf0b7 First slide bullet\n\uf0b7 Second slide bullet",
            [{"text": "\uf0b7"}, {"text": "First"}, {"text": "bullet"}],
        )

        # Canonically equivalent NFD two-part Indic vowels (Tamil, Malayalam, Bengali)
        # must NOT false-positive as matra-after-matra corruption (#72)
        import unicodedata

        nfd_tamil = unicodedata.normalize("NFD", "கொழும்பு பொறியியல் சொல் கோயில்")
        nfd_malayalam = unicodedata.normalize("NFD", "കൊച്ചി കോഴിക്കോട്")
        nfd_bengali = unicodedata.normalize("NFD", "কোলকাতা গৌরব")
        assert not ext._has_corrupted_digital_encoding(
            nfd_tamil, [{"text": w} for w in nfd_tamil.split()]
        )
        assert not ext._has_corrupted_digital_encoding(nfd_malayalam, [])
        assert not ext._has_corrupted_digital_encoding(nfd_bengali, [])

    def test_probe_and_process_page_discard_corrupted_digital_layer_for_ocr(
        self, tmp_path
    ):
        from PIL import Image

        import loctran.extract as ext

        pdf_file = tmp_path / "corrupted_cert.pdf"
        pdf_file.write_bytes(b"%PDF-1.4")
        img_file = tmp_path / "slide_1.jpg"
        Image.new("RGB", (800, 600), "white").save(img_file)

        corrupted_text = (
            "राष्ट्रीय विज्ञान अनुसंधान सं\ufffdथान NATIONAL INSTITUTE OF SCIENCE "
            "भारत सरकार का नािभकीय िव&ाान ए&ं )िण*त का रा+,ीय समि&0&ि&1ालय "
            "विKा पLिषद् शाMा नमूना की उEािध [दान की जाती है।"
        )
        corrupted_words = [
            {
                "text": "सं\ufffdथान",
                "x0": 50.0,
                "top": 40.0,
                "x1": 350.0,
                "bottom": 80.0,
                "height": 40.0,
            },
            {
                "text": "नािभकीय",
                "x0": 50.0,
                "top": 100.0,
                "x1": 450.0,
                "bottom": 140.0,
                "height": 40.0,
            },
        ]

        fake_page = MagicMock()
        fake_page.get_size.return_value = (600.0, 400.0)
        fake_doc = MagicMock()
        fake_doc.__len__.return_value = 1
        fake_doc.__getitem__.return_value = fake_page
        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.return_value = fake_doc

        clean_ocr_segs = [
            {
                "text": "राष्ट्रीय विज्ञान अनुसंधान संस्थान",
                "bbox": [100, 40, 600, 32],
                "min_word_height": 30,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "NATIONAL INSTITUTE OF SCIENCE",
                "bbox": [100, 80, 600, 28],
                "min_word_height": 26,
                "method": "Dual-Pass OCR",
            },
        ]

        with (
            patch.object(ext, "_get_pdfium", return_value=fake_pdfium),
            patch.object(
                ext,
                "_extract_digital_words_pdfium",
                return_value=(corrupted_text, corrupted_words, []),
            ),
            patch.object(
                ext, "get_segments_hybrid", return_value=clean_ocr_segs
            ) as spy_ocr,
        ):
            scales, pre_extracted = ext._probe_pdf_digital_pages(pdf_file)
            assert scales == [4]
            assert 0 not in pre_extracted

            slide = ext.process_page(
                (str(pdf_file), str(img_file), 0, False, False, "glm-ocr", "auto")
            )

        spy_ocr.assert_called_once()
        assert len(slide["segments"]) == 2
        assert "\ufffd" not in slide["full_text"]
        assert "िव&ाान" not in slide["full_text"]
        assert "राष्ट्रीय विज्ञान अनुसंधान संस्थान" in slide["full_text"]

    def test_cross_script_merge_guard_keeps_devanagari_and_english_lines_separate(self):
        import loctran.extract as ext

        assert ext._dominant_script_family("भारत सरकार") == "devanagari"
        assert ext._dominant_script_family("Nuclear Science") == "latin"
        assert ext._dominant_script_family("Русский язык") == "cyrillic"
        assert ext._dominant_script_family("اللغة العربية") == "arabic"
        assert ext._dominant_script_family("東京大学") == "cjk"
        assert ext._dominant_script_family("서울대학교") == "hangul"
        assert ext._dominant_script_family("বাংলা ভাষা") == "bengali"
        assert ext._dominant_script_family("ਪੰਜਾਬੀ ਭਾਸ਼ਾ") == "gurmukhi"
        assert ext._dominant_script_family("ગુજરાતી ભાષા") == "gujarati"
        assert ext._dominant_script_family("ଓଡ଼ିଆ ଭାଷା") == "oriya"
        assert ext._dominant_script_family("தமிழ் மொழி") == "tamil"
        assert ext._dominant_script_family("తెలుగు భాష") == "telugu"
        assert ext._dominant_script_family("ಕನ್ನಡ ಭಾಷೆ") == "kannada"
        assert ext._dominant_script_family("മലയാളം ഭാഷ") == "malayalam"
        assert ext._dominant_script_family("Ελληνική γλώσσα") == "greek"
        assert ext._dominant_script_family("השפה העברית") == "hebrew"
        assert ext._dominant_script_family("ภาษาไทย") == "thai"
        assert ext._dominant_script_family("ქართული") is None
        assert ext._dominant_script_family("A") is None

        # Uncovered raster image & outlined-glyph path detection + dark-image preproc
        from PIL import Image
        from types import SimpleNamespace

        dark_im = Image.new("RGB", (60, 60), (15, 15, 15))
        assert ext._is_dark_background_image(dark_im) is True
        assert ext._preprocess_image(dark_im) is not None

        class PdfImage:
            def get_bounds(self):
                return (20.0, 20.0, 220.0, 120.0)

        class PdfPathObject:
            def __init__(self, idx: int) -> None:
                self._x = float(10 + (idx % 10) * 12)
                self._y = float(20 + (idx // 10) * 18)

            def get_bounds(self):
                return (self._x, self._y, self._x + 8.0, self._y + 12.0)

        page_with_img = SimpleNamespace(get_objects=lambda **_kw: [PdfImage()])
        assert ext._page_has_uncovered_raster_images(
            page_with_img, 600.0, 400.0, [], 0.10
        )
        page_with_paths = SimpleNamespace(
            get_objects=lambda **_kw: [PdfPathObject(k) for k in range(22)]
        )
        assert ext._page_has_uncovered_raster_images(
            page_with_paths, 600.0, 400.0, [], 0.10
        )

        raw_segs = [
            {
                "text": "भारत सरकार का नाभिकीय विज्ञान एवं गणित का राष्ट्रीय केंद्र",
                "bbox": [200, 100, 600, 22],
                "min_word_height": 22,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "National Centre of the Government of India for Nuclear Science",
                "bbox": [200, 126, 600, 22],
                "min_word_height": 22,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "and Mathematics and a Deemed to be University",
                "bbox": [210, 150, 580, 22],
                "min_word_height": 22,
                "method": "Dual-Pass OCR",
            },
        ]
        merged = ext._merge_paragraph_segments(raw_segs)
        # Hindi subtitle stays separate; the two wrapped English lines merge cleanly
        assert len(merged) == 2
        assert merged[0]["text"].startswith("भारत सरकार")
        assert "National Centre" not in merged[0]["text"]
        assert merged[1]["text"].startswith("National Centre")
        assert "Deemed to be University" in merged[1]["text"]
        assert merged[1]["line_count"] == 2

    def test_intra_line_gap_ink_recovers_dropped_word_while_blank_gutter_splits(
        self, tmp_path
    ):
        from PIL import Image, ImageDraw

        import loctran.extract as ext

        page = Image.new("RGB", (800, 280), (255, 255, 255))
        draw = ImageDraw.Draw(page)
        # Line 1 gap [210..320] contains neutral dark glyph strokes (~15% ink) for 'ग्रैजुएट';
        # Line 2 gap [130..280] is a pure white 2-column gutter;
        # Line 3 gap [95..200] has an icon fragment ('eS') + saturated blue crest (#1d4ed8);
        # Line 4 gap [190..310] between valid Hindi phrases has saturated blue logo ink (#1d4ed8).
        draw.rectangle([235, 46, 292, 55], fill=(10, 10, 10))
        draw.rectangle([105, 173, 188, 189], fill=(29, 78, 216))
        draw.rectangle([205, 224, 292, 236], fill=(29, 78, 216))
        img_file = tmp_path / "gap_recovery.png"
        page.save(img_file)

        hocr_xml = (
            "<div class='ocr_page'>"
            "<span class='ocr_line' title='bbox 50 40 600 62; x_size 22.0'>"
            "<span class='ocrx_word' title='bbox 50 40 210 62; x_wconf 92'>शोधकार्य तथा</span> "
            "<span class='ocrx_word' title='bbox 320 40 600 62; x_wconf 93'>स्कूल का पाठ्यक्रम</span>"
            "</span>"
            "<span class='ocr_line' title='bbox 50 120 390 142; x_size 22.0'>"
            "<span class='ocrx_word' title='bbox 50 120 130 142; x_wconf 95'>मुंबई</span> "
            "<span class='ocrx_word' title='bbox 280 120 390 142; x_wconf 95'>कुलसचिव</span>"
            "</span>"
            "<span class='ocr_line' title='bbox 50 170 520 192; x_size 22.0'>"
            "<span class='ocrx_word' title='bbox 50 170 95 192; x_wconf 45'>eS</span> "
            "<span class='ocrx_word' title='bbox 200 170 520 192; x_wconf 95'>राष्ट्रीय विज्ञान संस्थान</span>"
            "</span>"
            "<span class='ocr_line' title='bbox 50 220 540 242; x_size 22.0'>"
            "<span class='ocrx_word' title='bbox 50 220 190 242; x_wconf 94'>राष्ट्रीय केंद्र</span> "
            "<span class='ocrx_word' title='bbox 310 220 540 242; x_wconf 94'>समविश्वविद्यालय</span>"
            "</span></div>"
        )

        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_pdf_or_hocr.return_value = hocr_xml.encode("utf-8")
        fake_pytess.image_to_string.return_value = " ग्रैजुएट \n"

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(ext, "_get_tesseract_langs", return_value={"eng", "hin"}),
        ):
            segs = ext.get_segments_hybrid(str(img_file), source_lang="hi")

        texts = [s["text"] for s in segs]
        # Line 1 stayed unified with recovered 'ग्रैजुएट'
        assert any(
            "शोधकार्य तथा" in t and "ग्रैजुएट" in t and "स्कूल का पाठ्यक्रम" in t for t in texts
        )
        # Line 2 split across blank gutter; Lines 3 & 4 did NOT bridge across icon / blue crest!
        assert "मुंबई" in texts and "कुलसचिव" in texts
        assert "राष्ट्रीय विज्ञान संस्थान" in texts
        assert not any("eS" in t and "राष्ट्रीय" in t for t in texts)
        assert "राष्ट्रीय केंद्र" in texts and "समविश्वविद्यालय" in texts
        fake_pytess.image_to_string.assert_called_once()
        assert fake_pytess.image_to_string.call_args[1]["config"] == "--psm 7"

    def test_sequential_collisions_exif_single_image_max_pixels_and_temp_cleanup(
        self, tmp_path, monkeypatch
    ):
        import tempfile
        from PIL import Image

        import loctran.extract as ext

        # 1. process_file sequential _2, _3 collision suffixes
        txt_src = tmp_path / "memo.txt"
        txt_src.write_text("Paragraph one.\n\nParagraph two.", encoding="utf-8")
        out_root = tmp_path / "seq_outputs"
        d1 = ext.process_file(txt_src, out_root)
        d2 = ext.process_file(txt_src, out_root)
        d3 = ext.process_file(txt_src, out_root)
        assert d1 == out_root / "memo"
        assert d2 == out_root / "memo_2"
        assert d3 == out_root / "memo_3"

        # 2. Incremental staging cleanup in process_files_merged leaves 0 temp folders
        stage_parent = tmp_path / "stage_parent"
        stage_parent.mkdir()
        real_mkdtemp = tempfile.mkdtemp
        monkeypatch.setattr(
            ext.tempfile,
            "mkdtemp",
            lambda prefix="": real_mkdtemp(prefix=prefix, dir=str(stage_parent)),
        )
        merged_dir = ext.process_files_merged([txt_src, txt_src], out_root, "clean_m")
        assert merged_dir == out_root / "clean_m"
        assert list(stage_parent.iterdir()) == []

        # 3. _prepare_single_slide_image: upright fast copy vs EXIF-rotated & pixel-capped
        upright_jpg = tmp_path / "upright.jpg"
        Image.new("RGB", (120, 80), (90, 120, 150)).save(upright_jpg, "JPEG")
        upright_dst = tmp_path / "upright_out.jpg"
        ext._prepare_single_slide_image(upright_jpg, upright_dst)
        assert upright_dst.read_bytes() == upright_jpg.read_bytes()

        rot_jpg = tmp_path / "rot6.jpg"
        im_rot = Image.new("RGB", (220, 110), (140, 90, 60))
        exif = im_rot.getexif()
        exif[0x0112] = 6
        im_rot.save(rot_jpg, "JPEG", exif=exif.tobytes())
        im_rot.close()

        monkeypatch.setattr(ext, "MAX_EXTRACT_PAGE_PIXELS", 12_000)
        rot_dst = tmp_path / "rot6_out.jpg"
        ext._prepare_single_slide_image(rot_jpg, rot_dst)
        with Image.open(rot_dst) as out_im:
            ow, oh = out_im.size
            assert ow < oh
            assert ow * oh <= 12_500

        # 4. rasterize_pdf clamps render scale against MAX_EXTRACT_PAGE_PIXELS
        pdf_p = tmp_path / "giant.pdf"
        pdf_p.write_bytes(b"%PDF-1.4")
        seen_scales: list[float] = []

        fake_bmp = MagicMock()
        fake_bmp.to_pil.side_effect = lambda: Image.new("RGB", (200, 150), "white")
        fake_page = MagicMock()
        fake_page.get_size.return_value = (1000.0, 1200.0)
        fake_page.render.side_effect = lambda scale=1: (
            seen_scales.append(float(scale)),
            fake_bmp,
        )[1]
        fake_doc = MagicMock()
        fake_doc.__len__.return_value = 1
        fake_doc.__getitem__.return_value = fake_page
        fake_pdfium = MagicMock()
        fake_pdfium.PdfDocument.return_value = fake_doc

        rast_out = tmp_path / "rast_out"
        rast_out.mkdir()
        with patch.object(ext, "_get_pdfium", return_value=fake_pdfium):
            imgs = ext.rasterize_pdf(pdf_p, rast_out, scale=4)
        assert len(imgs) == 1
        assert seen_scales and seen_scales[0] < 0.5
        with Image.open(imgs[0]) as rim:
            assert rim.width * rim.height <= 12_500

    def test_mixed_digital_and_embedded_raster_image_supplements_ocr(self, tmp_path):
        from PIL import Image

        import loctran.extract as ext

        pdf_file = tmp_path / "mixed_page.pdf"
        pdf_file.write_bytes(b"%PDF-1.4")
        img_file = tmp_path / "slide_1.jpg"
        Image.new("RGB", (1200, 800), "white").save(img_file)

        # Clean digital paragraph at top covering > 3% of the 600x400pt page
        digital_text = (
            "Clean digital vector introduction paragraph explaining the experimental "
            "results above an embedded raster figure diagram."
        )
        digital_words = [
            {
                "text": "Clean digital vector introduction paragraph",
                "x0": 40.0,
                "top": 30.0,
                "x1": 540.0,
                "bottom": 54.0,
                "height": 24.0,
                "size": 14.0,
            }
        ]

        # Embedded PdfImage figure at bottom [60..500, 60..220 in PDF bottom-up coords]
        # with zero digital words overlapping it.
        class PdfImage:
            type = 3

            def get_pos(self):
                return (60.0, 60.0, 500.0, 220.0)

        fake_page = MagicMock()
        fake_page.get_size.return_value = (600.0, 400.0)
        fake_page.get_objects.return_value = [PdfImage()]
        fake_doc = MagicMock()
        fake_doc.__len__.return_value = 1
        fake_doc.__getitem__.return_value = fake_page
        fake_pdfium = MagicMock()
        fake_pdfium.raw.FPDF_PAGEOBJ_IMAGE = 3
        fake_pdfium.PdfDocument.return_value = fake_doc

        # OCR finds both an overlapping duplicate of the top paragraph and the
        # uncovered image label inside the bottom embedded figure.
        ocr_segs = [
            {
                "text": "Clean digital vector introduction paragraph",
                "bbox": [80, 60, 1000, 48],
                "min_word_height": 44,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "Embedded diagram axis label",
                "bbox": [140, 420, 520, 40],
                "min_word_height": 36,
                "method": "Dual-Pass OCR",
            },
        ]

        with (
            patch.object(ext, "_get_pdfium", return_value=fake_pdfium),
            patch.object(
                ext,
                "_extract_digital_words_pdfium",
                return_value=(digital_text, digital_words, []),
            ),
            patch.object(ext, "get_segments_hybrid", return_value=ocr_segs) as spy_ocr,
        ):
            scales, pre_extracted = ext._probe_pdf_digital_pages(pdf_file)
            assert scales == [4]
            assert pre_extracted[0][5] is True

            slide = ext.process_page(
                (
                    str(pdf_file),
                    str(img_file),
                    0,
                    False,
                    False,
                    "glm-ocr",
                    "auto",
                    pre_extracted[0],
                )
            )

        spy_ocr.assert_called_once()
        methods = {s["text"]: s["method"] for s in slide["segments"]}
        assert methods["Clean digital vector introduction paragraph"] == "Digital"
        assert methods["Embedded diagram axis label"] == "Dual-Pass OCR"

        # Full-page OCRmyPDF background (>= 85% page area) with dense digital text (>= 6%)
        # must NOT re-trigger redundant OCR.
        class FullPageScanImage:
            type = 3

            def get_pos(self):
                return (0.0, 0.0, 600.0, 400.0)

        fake_page.get_objects.return_value = [FullPageScanImage()]
        assert (
            ext._page_has_uncovered_raster_images(
                fake_page, 600.0, 400.0, digital_words, digital_coverage=0.12
            )
            is False
        )

    def test_dark_background_non_english_ocr_and_multi_pack_source_lang(self, tmp_path):
        from PIL import Image, ImageDraw

        import loctran.extract as ext

        # 1. Multi-pack '+' source-lang mapping
        assert ext._iso_to_tesseract_lang("hi+ta") == "hin+tam"
        assert ext._iso_to_tesseract_lang("hindi+tamil+en") == "hin+tam+eng"
        assert ext._iso_to_tesseract_lang("fr+unknownxyz") is None

        # 2. Dark-background slide (rgb(18, 16, 22)) with white ink strokes and a white
        # dropped mid-line word in gap [200..310].
        dark_page = Image.new("RGB", (700, 220), (18, 16, 22))
        draw = ImageDraw.Draw(dark_page)
        draw.rectangle([60, 45, 195, 58], fill=(240, 238, 245))
        draw.rectangle([225, 47, 285, 56], fill=(240, 238, 245))
        draw.rectangle([315, 45, 560, 58], fill=(240, 238, 245))
        dark_file = tmp_path / "dark_hindi.png"
        dark_page.save(dark_file)

        assert ext._is_dark_background_image(dark_page) is True
        preproc_dark = ext._preprocess_image(dark_page)
        # Preprocessed dark image produces black ink (0) on white paper (255)
        assert preproc_dark.getpixel((5, 5)) == 255
        assert preproc_dark.getpixel((100, 50)) == 0

        low_eng_hocr = (
            "<div class='ocr_page'>"
            "<span class='ocr_line' title='bbox 50 40 580 64; x_size 24.0'>"
            "<span class='ocrx_word' title='bbox 50 40 200 64; x_wconf 32'>eT</span> "
            "<span class='ocrx_word' title='bbox 310 40 580 64; x_wconf 28'>aR</span>"
            "</span></div>"
        ).encode("utf-8")
        empty_hocr = b"<div class='ocr_page'></div>"
        clean_hin_hocr = (
            "<div class='ocr_page'>"
            "<span class='ocr_line' title='bbox 50 40 580 64; x_size 24.0'>"
            "<span class='ocrx_word' title='bbox 50 40 200 64; x_wconf 93'>शोधकार्य तथा</span> "
            "<span class='ocrx_word' title='bbox 310 40 580 64; x_wconf 94'>स्कूल का पाठ्यक्रम</span>"
            "</span></div>"
        ).encode("utf-8")

        seen_langs: list[str] = []

        def fake_hocr(im_obj, lang="eng", extension="hocr"):
            seen_langs.append(lang)
            if lang == "hin+eng":
                return clean_hin_hocr
            # Raw dark image fails; inverted light image yields low-conf eng tokens
            if ext._is_dark_background_image(im_obj):
                return empty_hocr
            return low_eng_hocr

        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"
        fake_pytess.image_to_pdf_or_hocr.side_effect = fake_hocr
        fake_pytess.image_to_osd.return_value = {"rotate": 0, "script": "Devanagari"}
        fake_pytess.image_to_string.return_value = " ग्रैजुएट "

        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
            patch.object(
                ext, "_get_tesseract_langs", return_value={"eng", "hin", "tam"}
            ),
        ):
            segs = ext.get_segments_hybrid(str(dark_file), source_lang="auto")
            seen_multi: list[str] = []
            fake_pytess.image_to_pdf_or_hocr.side_effect = (
                lambda im_obj, lang="eng", extension="hocr": (
                    seen_multi.append(lang) or clean_hin_hocr
                )
            )
            ext.get_segments_hybrid(str(dark_file), source_lang="hi+ta")

        assert "hin+eng" in seen_langs
        assert any("ग्रैजुएट" in s["text"] for s in segs)
        assert "hin+tam" in seen_multi

    def test_pdfimage_get_bounds_outlined_paths_visual_band_and_digital_masking(
        self, tmp_path
    ):
        from PIL import Image, ImageDraw

        import loctran.extract as ext

        # 1. Clean bilingual slash labels ("दूरभाष/Telephone", "भारत/New") must NOT
        # false-positive as broken ToUnicode glyph-collision corruption.
        slash_bilingual = (
            "नई दिल्ली, भारत/New Delhi, India दूरभाष/Telephone : 011-5550 0199 "
            "ईमेल/Email : registry@example.edu (समविश्वविद्यालय/Deemed to be University)"
        )
        assert not ext._has_corrupted_digital_encoding(
            slash_bilingual, [{"text": t} for t in slash_bilingual.split()]
        )

        # 2. Real pypdfium2 PdfImage uses .get_bounds() (not .get_pos())!
        class RealPdfImageGetBoundsOnly:
            type = 3

            def get_bounds(self):
                return (50.0, 280.0, 550.0, 380.0)

        digital_words = [
            {
                "text": "TO WHOMSOEVER IT MAY CONCERN",
                "x0": 150.0,
                "top": 180.0,
                "x1": 450.0,
                "bottom": 200.0,
                "height": 20.0,
            }
        ]
        page_img_bounds = MagicMock()
        page_img_bounds.get_objects.return_value = [RealPdfImageGetBoundsOnly()]
        fake_pdfium = MagicMock()
        fake_pdfium.raw.FPDF_PAGEOBJ_IMAGE = 3
        fake_pdfium.raw.FPDF_PAGEOBJ_PATH = 2
        fake_pdfium.raw.FPDF_PAGEOBJ_FORM = 5

        with patch.object(ext, "_get_pdfium", return_value=fake_pdfium):
            assert (
                ext._page_has_uncovered_raster_images(
                    page_img_bounds, 600.0, 400.0, digital_words, 0.04
                )
                is True
            )

            # 3. Vector-outlined letterhead (24 glyph-sized PdfPathObject curves outside digital words)
            class OutlinedGlyphPath:
                type = 2

                def __init__(self, idx: int):
                    self._idx = idx

                def get_bounds(self):
                    x = 60.0 + (self._idx % 12) * 14.0
                    y = 330.0 + (self._idx // 12) * 18.0
                    return (x, y, x + 9.0, y + 12.0)

            page_paths = MagicMock()
            page_paths.get_objects.return_value = [
                OutlinedGlyphPath(k) for k in range(24)
            ]
            assert (
                ext._page_has_uncovered_raster_images(
                    page_paths, 600.0, 400.0, digital_words, 0.04
                )
                is True
            )

        # 4. Visual scanline fallback (_image_has_uncovered_visual_text) + digital mask_bboxes:
        # Top letterhead has striped character strokes at y=30..90; digital body is at y=220..260.
        slide_img = Image.new("RGB", (600, 400), (255, 255, 255))
        sdraw = ImageDraw.Draw(slide_img)
        for row_y in (36, 42, 54, 60, 72, 78):
            for col_x in range(80, 500, 14):
                sdraw.rectangle([col_x, row_y, col_x + 6, row_y + 4], fill=(70, 70, 70))
        # Digital body ink at y=185..196, x=160..440 (inside digital_words bbox [150..450, 180..200]!)
        for col_x in range(160, 440, 12):
            sdraw.rectangle([col_x, 185, col_x + 5, 196], fill=(10, 10, 10))
        slide_path = tmp_path / "slide_2.jpg"
        slide_img.save(slide_path)

        dig_seg = {"text": "Digital body", "bbox": [150.0, 180.0, 300.0, 20.0]}
        assert ext._image_has_uncovered_visual_text(slide_img, [dig_seg]) is True
        # When both top & bottom bands are covered by digital segments, returns False!
        top_cov = {"text": "Top covered", "bbox": [70.0, 25.0, 450.0, 65.0]}
        assert (
            ext._image_has_uncovered_visual_text(slide_img, [dig_seg, top_cov]) is False
        )

        # Verify process_page passes mask_bboxes to get_segments_hybrid and masks digital area
        seen_masked_pixels: list[tuple[int, int, int]] = []
        fake_pytess = MagicMock()
        fake_pytess.Output.DICT = "dict"

        def inspect_masked_hocr(im_obj, lang="eng", extension="hocr"):
            seen_masked_pixels.append(im_obj.convert("RGB").getpixel((162, 190)))
            return (
                "<div class='ocr_page'>"
                "<span class='ocr_line' title='bbox 80 34 500 50; x_size 18.0'>"
                "<span class='ocrx_word' title='bbox 80 34 500 50; x_wconf 92'>राष्ट्रीय विज्ञान संस्थान</span>"
                "</span></div>"
            ).encode("utf-8")

        fake_pytess.image_to_pdf_or_hocr.side_effect = inspect_masked_hocr

        pre_dig_6 = (
            600.0,
            400.0,
            "TO WHOMSOEVER IT MAY CONCERN " + ("body text " * 6),
            digital_words,
            [],
            False,  # triggers _image_has_uncovered_visual_text fallback!
        )
        with (
            patch.object(ext, "_configure_tesseract_path", return_value=fake_pytess),
            patch.object(ext, "_get_pillow_image", return_value=Image),
        ):
            res = ext.process_page(
                (
                    "nonexistent.pdf",
                    str(slide_path),
                    1,
                    False,
                    False,
                    "glm-ocr",
                    "auto",
                    pre_dig_6,
                )
            )

        # Digital body pixel (122, 234) was black (10,10,10) on disk, masked to white (255,255,255) for OCR!
        assert seen_masked_pixels and seen_masked_pixels[0] == (255, 255, 255)
        out_texts = " ".join(s["text"] for s in res["segments"])
        assert "TO WHOMSOEVER IT MAY CONCERN" in out_texts
        assert "राष्ट्रीय विज्ञान संस्थान" in out_texts
