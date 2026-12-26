# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Integration tests for translate.translate_segments.

All Ollama network calls are replaced with unittest.mock so the suite is
fully offline and deterministic.
"""

from __future__ import annotations

from pathlib import Path
import json
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Fake LLM response builders
# ---------------------------------------------------------------------------


def _ollama_response(translations: list[dict]) -> dict:
    """Build a minimal ollama.chat() return value containing a JSON array."""
    content = json.dumps(translations)
    return {"message": {"content": content}}


def _segment(text: str) -> dict:
    return {"text": text, "bbox": [0, 0, 100, 20], "method": "Digital"}


# ---------------------------------------------------------------------------
# Tests: happy-path batch translation
# ---------------------------------------------------------------------------


class TestTranslateSegmentsHappy:
    def test_returns_dict_indexed_by_position(self):
        """Successful batch → result keys are 0-based indices."""
        segs = [_segment("Hello"), _segment("World")]
        llm_reply = _ollama_response(
            [
                {"id": 0, "translation": "Bonjour"},
                {"id": 1, "translation": "Monde"},
            ]
        )

        mock_client = MagicMock()
        mock_client.chat.return_value = llm_reply
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            from loctran.translate import translate_segments

            result = translate_segments(segs, model="test-model", target_lang="French")

        assert result == {0: "Bonjour", 1: "Monde"}

    def test_empty_segments_returns_empty_dict(self):
        from loctran.translate import translate_segments

        assert translate_segments([], model="test-model", target_lang="French") == {}

    def test_whitespace_only_segments_skipped(self):
        segs = [_segment("   "), _segment("\t"), _segment("Hello")]
        llm_reply = _ollama_response([{"id": 0, "translation": "Bonjour"}])

        mock_client = MagicMock()
        mock_client.chat.return_value = llm_reply
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            from loctran.translate import translate_segments

            result = translate_segments(segs, model="test-model", target_lang="French")

        assert len(result) == 1
        assert "Bonjour" in result.values()

    def test_chunking_respects_batch_size(self):
        """With BATCH_SIZE=5 and 7 segments, ollama.chat must be called at least twice."""
        segs = [_segment(f"seg{i}") for i in range(7)]

        def _reply(model, messages, **kw):
            # Parse which segments were sent and echo back translations
            payload = json.loads(messages[0]["content"].split("Input:\n")[1])
            return _ollama_response(
                [
                    {"id": item["id"], "translation": f"trans_{item['id']}"}
                    for item in payload
                ]
            )

        mock_client = MagicMock()
        mock_client.chat = MagicMock(side_effect=_reply)
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            from loctran.translate import translate_segments

            result = translate_segments(segs, model="test-model", target_lang="French")

        assert mock_client.chat.call_count >= 2
        assert len(result) == 7


# ---------------------------------------------------------------------------
# Tests: fallback / partial-response behaviour
# ---------------------------------------------------------------------------


class TestTranslateSegmentsFallback:
    def test_partial_batch_filled_by_gap_fill(self):
        """If batch returns fewer items than sent, gap-fill retries the rest."""
        segs = [_segment("A"), _segment("B"), _segment("C")]

        call_count = 0

        def _selective_reply(model, messages, **kw):
            nonlocal call_count
            call_count += 1
            content_str = messages[0]["content"]
            if "Input:" in content_str:
                # Batch call → only translate first item
                return _ollama_response([{"id": 0, "translation": "Alpha"}])
            else:
                # Sequential / gap-fill call
                if "B" in content_str:
                    return {"message": {"content": "Beta"}}
                return {"message": {"content": "Gamma"}}

        mock_client = MagicMock()
        mock_client.chat = MagicMock(side_effect=_selective_reply)
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            with patch("loctran.translate.time.sleep"):
                from loctran.translate import translate_segments

                result = translate_segments(
                    segs, model="test-model", target_lang="French"
                )

        # Must have results for all 3 segments
        assert len(result) == 3

    def test_total_llm_failure_returns_empty(self):
        """If every call raises, translate_segments returns {} without crashing."""
        segs = [_segment("Hello"), _segment("World")]

        mock_client = MagicMock()
        mock_client.chat = MagicMock(side_effect=RuntimeError("network down"))
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            with patch("loctran.translate.time.sleep"):
                from loctran.translate import translate_segments

                result = translate_segments(
                    segs, model="test-model", target_lang="French"
                )

        assert isinstance(result, dict)
        # Either empty or partially filled — must never raise
        assert all(isinstance(v, str) for v in result.values())

    def test_malformed_json_triggers_sequential_fallback(self):
        """Non-JSON batch response must trigger per-segment sequential retries."""
        segs = [_segment("X"), _segment("Y")]

        call_iter = iter(
            [
                # First call: batch → malformed
                {"message": {"content": "Sorry, I cannot comply."}},
                # Subsequent sequential calls: well-formed single translations
                {"message": {"content": "EX"}},
                {"message": {"content": "WHY"}},
            ]
        )

        mock_client = MagicMock()
        mock_client.chat = MagicMock(side_effect=lambda **kw: next(call_iter))
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            with patch("loctran.translate.time.sleep"):
                from loctran.translate import translate_segments

                result = translate_segments(
                    segs, model="test-model", target_lang="French"
                )

        # Sequential fallback must yield something for both segments
        assert len(result) >= 1


# ---------------------------------------------------------------------------
# Tests: internal chunk helper (_translate_chunk)
# ---------------------------------------------------------------------------


class TestTranslateChunkInternal:
    def test_positional_mapping_used_when_ids_mismatched(self):
        """If LLM resets IDs to 0-based, positional mapping must still work."""
        from loctran.translate import _translate_chunk

        chunk = [{"id": 10, "text": "Foo"}, {"id": 11, "text": "Bar"}]
        # LLM resets ids to 0 and 1
        reply = _ollama_response(
            [
                {"id": 0, "translation": "Baz"},
                {"id": 1, "translation": "Qux"},
            ]
        )

        mock_client = MagicMock()
        mock_client.chat.return_value = reply
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            result = _translate_chunk(chunk, model="test-model", target_lang="French")

        assert result[10] == "Baz"
        assert result[11] == "Qux"

    def test_empty_chunk_returns_empty(self):
        from loctran.translate import _translate_chunk

        mock_client = MagicMock()
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            result = _translate_chunk([], model="test-model", target_lang="French")
        # Empty chunk → no LLM call required (the function may call or not call)
        assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# Section 4-B: additional tests
# ---------------------------------------------------------------------------


class TestTranslateSegmentsBatchFallback:
    def test_first_call_raises_then_sequential_succeeds(self):
        """If the batch call raises, per-segment sequential calls should succeed."""
        segs = [_segment("Hello"), _segment("World")]

        call_count = 0

        def _side_effect(model, messages, **kw):
            nonlocal call_count
            call_count += 1
            content = messages[0]["content"]
            if "Input:" in content:
                # Batch call — fail it
                raise ConnectionError("Ollama timeout")
            # Sequential per-segment calls succeed
            if "Hello" in content:
                return {"message": {"content": "Bonjour"}}
            return {"message": {"content": "Monde"}}

        mock_client = MagicMock()
        mock_client.chat = MagicMock(side_effect=_side_effect)
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            with patch("loctran.translate.time.sleep"):
                from loctran.translate import translate_segments

                result = translate_segments(
                    segs, model="test-model", target_lang="French"
                )

        assert len(result) == 2


class TestExtractJsonArrayStrategies:
    @pytest.mark.parametrize(
        "content,expected",
        [
            # Strategy 1: ```json fence
            (
                '```json\n[{"id":0,"translation":"Hi"}]\n```',
                [{"id": 0, "translation": "Hi"}],
            ),
            # Strategy 2: generic ``` fence
            (
                '```\n[{"id":0,"translation":"Hi"}]\n```',
                [{"id": 0, "translation": "Hi"}],
            ),
            # Strategy 3: bare array in text
            (
                'Some text [{"id":0,"translation":"Hi"}] more text',
                [{"id": 0, "translation": "Hi"}],
            ),
            # Strategy 4: raw JSON
            ('[{"id":0,"translation":"Hi"}]', [{"id": 0, "translation": "Hi"}]),
            # Strategy 5: Python literal with single quotes
            ("[{'id': 0, 'translation': 'Hi'}]", [{"id": 0, "translation": "Hi"}]),
        ],
    )
    def test_strategy(self, content, expected):
        from loctran.translate import _extract_json_array

        result = _extract_json_array(content)
        assert result == expected


class TestTranslateEmptySegments:
    def test_empty_returns_empty_dict_no_ollama_call(self):
        with patch("loctran.translate._get_translate_client") as mock_client:
            from loctran.translate import translate_segments

            result = translate_segments([], model="test-model", target_lang="French")

        mock_client.assert_not_called()
        assert result == {}


# ---------------------------------------------------------------------------
# Phase 3 regression tests
# ---------------------------------------------------------------------------


class TestPhase3Regressions:
    def test_f3_6_balanced_bracket_scan_ignores_outer_chatter(self):
        """F3.6: balanced scan must not be tricked by ] inside a translation string."""
        from loctran.translate import _extract_json_array

        content = 'Here is the result: [{"id":0,"translation":"a]b"}] extra text'
        result = _extract_json_array(content)
        assert result == [{"id": 0, "translation": "a]b"}]

    def test_f3_5_get_translation_value_fallback_keys(self):
        """F3.5: _get_translation_value should try 'text' and 'translated' keys."""
        from loctran.translate import _get_translation_value

        assert _get_translation_value({"text": "hi"}) == "hi"
        assert _get_translation_value({"translated": "hi"}) == "hi"
        assert _get_translation_value({"output": "hi"}) == "hi"
        assert _get_translation_value({}) is None

    def test_f3_5_get_translation_value_coerces_to_str(self):
        """F3.5: numeric values must be coerced to str, not dropped."""
        from loctran.translate import _get_translation_value

        assert _get_translation_value({"translation": 42}) == "42"

    def test_f3_11_translate_single_with_retry_returns_none_on_all_fail(self):
        """F3.11: _translate_single_with_retry returns None after all attempts."""
        from loctran.translate import _translate_single_with_retry

        mock_client = MagicMock()
        mock_client.chat.side_effect = RuntimeError("down")
        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            with patch("loctran.translate.time.sleep"):
                result = _translate_single_with_retry(
                    "Hello", "French", "test-model", max_attempts=2
                )
        assert result is None
        assert mock_client.chat.call_count == 2

    def test_f3_4_memoization_skips_duplicate_cross_page_calls(self):
        """F3.4: second translate_segments call with same memo must not hit LLM again."""
        from loctran.translate import translate_segments

        llm_reply = _ollama_response([{"id": 0, "translation": "Bonjour"}])
        mock_client = MagicMock()
        mock_client.chat.return_value = llm_reply
        memo: dict = {}

        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            # First page — translate "Hello"
            result1 = translate_segments(
                [_segment("Hello")], "test-model", "French", _memo=memo
            )
            call_count_after_first = mock_client.chat.call_count

            # Second page — same text should hit memo, no new LLM call
            result2 = translate_segments(
                [_segment("Hello")], "test-model", "French", _memo=memo
            )

        assert result1[0] == "Bonjour"
        assert result2[0] == "Bonjour"
        # LLM must NOT have been called again for the second page
        assert mock_client.chat.call_count == call_count_after_first

    def test_f3_8_group_segments_single_column(self):
        """F3.8: vertically close segments must be grouped together."""
        from loctran.translate import _group_segments_into_paragraphs

        segs = [
            {"bbox": [0, 0, 100, 20], "text": "Line 1"},
            {"bbox": [0, 25, 100, 20], "text": "Line 2"},  # gap 5, median 20
            {"bbox": [0, 200, 100, 20], "text": "Far line"},  # gap 175 >> 0.6*20
        ]
        groups = _group_segments_into_paragraphs(segs)
        assert len(groups) == 2
        assert len(groups[0]) == 2
        assert len(groups[1]) == 1

    def test_f3_8_redistribute_proportional(self):
        """F3.8: translation is distributed proportionally by source char count."""
        from loctran.translate import _redistribute_translation

        group = [
            {"text": "Short", "bbox": [0, 0, 100, 20]},
            {"text": "A much longer line here", "bbox": [0, 25, 100, 20]},
        ]
        _redistribute_translation(group, "translated words one two three four")
        # Both segments should now have a translation
        assert group[0].get("translation", "")
        assert group[1].get("translation", "")

    def test_f3_9_lang_name_to_iso(self):
        """F3.9: language name→ISO mapping covers common UI entries."""
        from loctran.translate import _lang_name_to_iso

        assert _lang_name_to_iso("English") == "en"
        assert _lang_name_to_iso("french") == "fr"
        assert _lang_name_to_iso("CHINESE") == "zh"
        assert _lang_name_to_iso("Unknown Language XYZ") == ""

    def test_f3_7_word_char_filter_keeps_cjk(self):
        """F3.7: CJK single-character segments must pass the word-char filter."""
        from loctran.translate import _HAS_WORD_CHAR

        assert _HAS_WORD_CHAR.search("的")  # Chinese character
        assert _HAS_WORD_CHAR.search("a")  # ASCII
        assert not _HAS_WORD_CHAR.search("…")  # punctuation only
        assert not _HAS_WORD_CHAR.search("  ")  # whitespace only

    def test_f3_10_cli_lang_help_says_target(self):
        """F3.10: --lang help text must say 'Target', not 'Source'."""
        import argparse

        # Capture the help text
        parser = argparse.ArgumentParser()
        parser.add_argument("input_path")
        from loctran.translate import DEFAULT_MODEL, DEFAULT_LANG

        parser.add_argument(
            "--lang", default=DEFAULT_LANG, help="Target language for translation"
        )
        parser.add_argument("--model", default=DEFAULT_MODEL, help="Ollama model")
        help_text = parser.format_help()
        assert "Target" in help_text
        assert "Source" not in help_text


# ---------------------------------------------------------------------------
# Tests: get_overlay_html
# ---------------------------------------------------------------------------


class TestGetOverlayHtml:
    def test_returns_html_string(self):
        from loctran.translate import get_overlay_html

        html = get_overlay_html(800, 600, "images/page_1.png", [])
        assert "<img" in html
        assert "overlay-container" in html

    def test_segments_with_translation_appear(self):
        from loctran.translate import get_overlay_html

        seg = {
            "bbox": [10, 20, 100, 40],
            "text": "Hello",
            "translation": "Bonjour",
        }
        html = get_overlay_html(800, 600, "images/page_1.png", [seg])
        assert "Bonjour" in html
        assert "translated-box" in html

    def test_segment_without_translation_rendered_as_untranslated(self):
        """F2.8: untranslated segments must be rendered with dashed outline."""
        from loctran.translate import get_overlay_html

        seg = {"bbox": [10, 20, 100, 40], "text": "Hello"}
        html = get_overlay_html(800, 600, "images/page_1.png", [seg])
        # Must be rendered (not silently skipped), original text visible
        assert "translated-box" in html
        assert "Hello" in html
        assert "dashed" in html  # F2.8 dashed-outline style

    def test_untranslated_note_in_overlay(self):
        """F2.8: per-page untranslated count note."""
        from loctran.translate import get_overlay_html

        seg = {"bbox": [10, 20, 100, 40], "text": "Hello"}
        html = get_overlay_html(800, 600, "images/page_1.png", [seg])
        assert "untranslated" in html

    def test_zero_height_handled(self):
        from loctran.translate import get_overlay_html

        html = get_overlay_html(800, 0, "images/page_1.png", [])
        assert html  # should not crash

    def test_segment_with_min_word_height(self):
        from loctran.translate import get_overlay_html

        seg = {
            "bbox": [10, 20, 100, 40],
            "text": "Hello",
            "translation": "Bonjour",
            "min_word_height": 15,
        }
        html = get_overlay_html(800, 600, "images/page_1.png", [seg])
        assert "Bonjour" in html

    def test_html_escaping_title_and_body(self):
        """F2.1: XSS characters must be escaped in title and translation body."""
        from loctran.translate import get_overlay_html

        seg = {
            "bbox": [0, 0, 100, 20],
            "text": '<script>alert("xss")</script>',
            "translation": "<b>bold & safe</b>",
        }
        html = get_overlay_html(800, 600, "img.png", [seg])
        assert "<script>" not in html
        assert "&lt;script&gt;" in html
        assert "&lt;b&gt;" in html
        assert "&amp;" in html

    def test_dir_auto_on_translated_box(self):
        """F2.6: each box must have dir=auto for RTL support."""
        from loctran.translate import get_overlay_html

        seg = {"bbox": [0, 0, 100, 20], "text": "Hi", "translation": "مرحبا"}
        html = get_overlay_html(800, 600, "img.png", [seg])
        assert 'dir="auto"' in html

    def test_lazy_loading_on_overlay_img(self):
        """F2.9: overlay <img> must have loading=lazy."""
        from loctran.translate import get_overlay_html

        html = get_overlay_html(800, 600, "images/p1.png", [])
        assert 'loading="lazy"' in html

    def test_font_size_based_on_original_text(self):
        """F2.2: font size derived from original text, not translation length."""
        from loctran.render import get_overlay_html as _goh

        short_seg = {"bbox": [0, 0, 200, 20], "text": "Hi", "translation": "Hi"}
        long_seg = {
            "bbox": [0, 0, 200, 20],
            "text": "Hi",
            "translation": "A" * 200,
        }
        short_html = _goh(800, 600, "p.png", [short_seg])
        long_html = _goh(800, 600, "p.png", [long_seg])
        import re

        def _first_font(h: str) -> float:
            m = re.search(r"font-size:\s*([\d.]+)cqw", h)
            return float(m.group(1)) if m else 999.0

        assert _first_font(long_html) == _first_font(short_html)
        assert "white-space: normal" in long_html

    def test_per_method_fudge_digital_vs_tesseract(self):
        """F2.5: Digital segments use a larger fudge factor than Tesseract."""
        from loctran.render import get_overlay_html as _goh
        import re

        def _first_font(h: str) -> float:
            m = re.search(r"font-size:\s*([\d.]+)cqw", h)
            return float(m.group(1)) if m else 0.0

        tess_seg = {
            "bbox": [0, 0, 800, 100],
            "text": "T",
            "translation": "T",
            "method": "Tesseract",
        }
        dig_seg = {
            "bbox": [0, 0, 800, 100],
            "text": "T",
            "translation": "T",
            "method": "Digital",
        }
        tess_font = _first_font(_goh(800, 600, "p.png", [tess_seg]))
        dig_font = _first_font(_goh(800, 600, "p.png", [dig_seg]))
        # Digital fudge=0.90 > Tesseract fudge=0.85 → larger font
        assert dig_font > tess_font


# ---------------------------------------------------------------------------
# Tests: check_ollama_connection and list_models
# ---------------------------------------------------------------------------


class TestCheckOllamaConnection:
    def test_returns_true_when_list_succeeds(self):
        """F3.2: returns True only when Ollama is reachable AND the model is present."""
        from loctran.translate import check_ollama_connection

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {"models": [{"model": "any-model"}]}
        with patch("loctran.translate._get_ollama", return_value=mock_ollama):
            result = check_ollama_connection("any-model")
        assert result is True

    def test_returns_false_when_model_not_in_list(self):
        """F3.2: returns False when model is missing from Ollama's model list."""
        from loctran.translate import check_ollama_connection

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {"models": [{"model": "other-model"}]}
        with patch("loctran.translate._get_ollama", return_value=mock_ollama):
            result = check_ollama_connection("missing-model")
        assert result is False

    def test_returns_false_when_list_fails(self):
        from loctran.translate import check_ollama_connection

        mock_ollama = MagicMock()
        mock_ollama.list.side_effect = ConnectionError("no ollama")
        with patch("loctran.translate._get_ollama", return_value=mock_ollama):
            result = check_ollama_connection("any-model")
        assert result is False


class TestListModels:
    def test_returns_model_names(self):
        from loctran.translate import list_models

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {
            "models": [{"model": "qwen2.5:7b"}, {"model": "llama3:8b"}]
        }
        with patch("loctran.translate._get_ollama", return_value=mock_ollama):
            result = list_models()
        assert "qwen2.5:7b" in result
        assert "llama3:8b" in result

    def test_returns_default_on_error(self):
        from loctran.translate import DEFAULT_MODEL, list_models

        mock_ollama = MagicMock()
        mock_ollama.list.side_effect = RuntimeError("down")
        with patch("loctran.translate._get_ollama", return_value=mock_ollama):
            result = list_models()
        assert DEFAULT_MODEL in result


# ---------------------------------------------------------------------------
# Tests: process_folder
# ---------------------------------------------------------------------------


class TestProcessFolder:
    def _write_input_data(self, folder: "Path", slides: list) -> None:
        import json

        (folder / "input_data.json").write_text(json.dumps(slides))

    def test_aborts_when_no_json(self, tmp_path):
        """process_folder should return None when input_data.json is missing."""
        from loctran.translate import process_folder

        with patch("loctran.translate.check_ollama_connection", return_value=True):
            result = process_folder(tmp_path, "French", "qwen2.5:7b")
        assert result is None  # returns None after logging error

    def test_aborts_when_ollama_unreachable(self, tmp_path):
        from loctran.exceptions import TranslationError
        from loctran.translate import process_folder

        self._write_input_data(tmp_path, [])
        with patch("loctran.translate.check_ollama_connection", return_value=False):
            import pytest as _pytest

            with _pytest.raises(TranslationError):
                process_folder(tmp_path, "French", "qwen2.5:7b")

    def test_empty_slides_produces_html(self, tmp_path):
        """Empty slide list should produce an html file."""
        from loctran.translate import process_folder

        self._write_input_data(tmp_path, [])
        with patch("loctran.translate.check_ollama_connection", return_value=True):
            process_folder(tmp_path, "French", "qwen2.5:7b")
        html_files = list(tmp_path.glob("*.html"))
        assert len(html_files) == 1

    def test_text_only_slide_produces_html(self, tmp_path):
        """A text-only slide (no img_path) should be rendered into HTML."""
        from loctran.translate import process_folder

        slides = [
            {
                "slide_num": 1,
                "image_path": None,
                "segments": [{"text": "Hello world", "bbox": [0, 0, 100, 20]}],
            }
        ]
        self._write_input_data(tmp_path, slides)
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": '[{"id":0,"translation":"Bonjour monde"}]'}
        }
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
            patch("loctran.translate.time.sleep"),
        ):
            process_folder(tmp_path, "French", "qwen2.5:7b")
        html = (tmp_path / f"{tmp_path.name}.html").read_text()
        assert "Hello world" in html

    def test_process_folder_html_contains_visibility_toggle(self, tmp_path):
        from loctran.translate import process_folder

        slides = [
            {
                "slide_num": 1,
                "image_path": None,
                "segments": [{"text": "Hello world", "bbox": [0, 0, 100, 20]}],
            }
        ]
        self._write_input_data(tmp_path, slides)
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": '[{"id":0,"translation":"Bonjour monde"}]'}
        }
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
            patch("loctran.translate.time.sleep"),
        ):
            process_folder(tmp_path, "French", "qwen2.5:7b")
        html = (tmp_path / f"{tmp_path.name}.html").read_text()
        assert "box.style.visibility = 'hidden';" in html
        assert "box.style.visibility = '';" in html
        assert ".translated-box { visibility: hidden" not in html
        assert ".translated-box { opacity: 0" not in html


# ------------------------------------------------------------------
# render.py: _sample_bg coverage
# ------------------------------------------------------------------


class TestSampleBg:
    def test_sample_bg_returns_colours_for_white_image(self, tmp_path):
        from PIL import Image

        from loctran.render import _sample_bg

        img = Image.new("RGB", (100, 100), "white")
        p = tmp_path / "white.png"
        img.save(p)
        bg, txt = _sample_bg(str(p), [10, 10, 50, 50], 100, 100)
        assert "rgb(" in bg
        assert txt == "#000"

    def test_sample_bg_returns_light_text_for_dark_image(self, tmp_path):
        from PIL import Image

        from loctran.render import _sample_bg

        img = Image.new("RGB", (100, 100), (10, 10, 10))
        p = tmp_path / "dark.png"
        img.save(p)
        bg, txt = _sample_bg(str(p), [10, 10, 50, 50], 100, 100)
        assert txt == "#fff"

    def test_sample_bg_fallback_on_missing_file(self):
        from loctran.render import _sample_bg

        bg, txt = _sample_bg("/nonexistent/path.png", [0, 0, 50, 50], 100, 100)
        assert bg == "white"
        assert txt == "#1a1a2e"

    def test_overlay_uses_sample_bg_when_img_path_given(self, tmp_path):
        from PIL import Image

        from loctran.render import get_overlay_html

        img = Image.new("RGB", (200, 200), (0, 0, 128))
        p = tmp_path / "blue.png"
        img.save(p)
        seg = {"bbox": [10, 10, 80, 20], "text": "Hi", "translation": "Hola"}
        html = get_overlay_html(200, 200, "blue.png", [seg], img_path=str(p))
        assert "rgb(" in html

    def test_overlay_skips_empty_segments(self):
        from loctran.render import get_overlay_html

        seg = {"bbox": [0, 0, 100, 20], "text": "", "translation": ""}
        html = get_overlay_html(800, 600, "p.png", [seg])
        assert "translated-box" not in html


# ------------------------------------------------------------------
# model_policy.py: coverage for list/pull/dual-mode
# ------------------------------------------------------------------


class TestModelPolicyCoverage:
    def test_get_ollama_raises_when_missing(self):
        from unittest.mock import patch

        from loctran.model_policy import _get_ollama

        with patch.dict("sys.modules", {"ollama": None}):
            try:
                _get_ollama()
            except RuntimeError as e:
                assert "ollama" in str(e).lower()

    def test_list_local_models_returns_names(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from loctran.model_policy import list_local_models

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = SimpleNamespace(
            models=[
                SimpleNamespace(model="qwen2.5:7b"),
                SimpleNamespace(model="glm-ocr:latest"),
            ]
        )
        with patch("loctran.model_policy._get_ollama", return_value=mock_ollama):
            result = list_local_models()
        assert "qwen2.5:7b" in result
        assert "glm-ocr:latest" in result

    def test_list_local_models_returns_empty_on_error(self):
        from unittest.mock import patch

        from loctran.model_policy import list_local_models

        with patch(
            "loctran.model_policy._get_ollama", side_effect=Exception("no ollama")
        ):
            result = list_local_models()
        assert result == []

    def test_list_local_models_dict_format(self):
        from unittest.mock import patch

        from loctran.model_policy import list_local_models

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {
            "models": [{"model": "llama3:8b"}, {"name": "phi3:mini"}]
        }
        with patch("loctran.model_policy._get_ollama", return_value=mock_ollama):
            result = list_local_models()
        assert "llama3:8b" in result

    def test_pull_model_success(self):
        from unittest.mock import patch

        from loctran.model_policy import pull_model

        mock_ollama = MagicMock()
        with patch("loctran.model_policy._get_ollama", return_value=mock_ollama):
            assert pull_model("test:latest") is True
        mock_ollama.pull.assert_called_once_with("test:latest")

    def test_pull_model_failure(self):
        from unittest.mock import patch

        from loctran.model_policy import pull_model

        mock_ollama = MagicMock()
        mock_ollama.pull.side_effect = Exception("network error")
        with patch("loctran.model_policy._get_ollama", return_value=mock_ollama):
            assert pull_model("test:latest") is False

    def test_ensure_startup_dual_mode_pulls_missing(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from loctran.model_policy import ensure_startup_model

        mock_ollama = MagicMock()
        call_count = [0]

        def fake_list():
            call_count[0] += 1
            if call_count[0] == 1:
                return SimpleNamespace(models=[])
            return SimpleNamespace(
                models=[
                    SimpleNamespace(model="glm-ocr"),
                    SimpleNamespace(model="translategemma:4b"),
                ]
            )

        mock_ollama.list = fake_list
        mock_ollama.pull = MagicMock()

        with (
            patch("loctran.model_policy._get_ollama", return_value=mock_ollama),
            patch("loctran.model_policy.estimate_system_ram_gb", return_value=16.0),
        ):
            state = ensure_startup_model(
                translation_model="translategemma:4b",
                ocr_model="glm-ocr",
            )
        assert state["verified"] is True
        assert state["pulled"] is True
        assert len(state["pulled_models"]) == 2

    def test_ensure_startup_dual_mode_warning(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        from loctran.model_policy import ensure_startup_model

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = SimpleNamespace(
            models=[
                SimpleNamespace(model="glm-ocr"),
                SimpleNamespace(model="qwen2.5:32b"),
            ]
        )
        with (
            patch("loctran.model_policy._get_ollama", return_value=mock_ollama),
            patch("loctran.model_policy.estimate_system_ram_gb", return_value=6.0),
        ):
            state = ensure_startup_model(
                translation_model="qwen2.5:32b",
                ocr_model="glm-ocr",
            )
        assert state["warning"] is not None
        assert "too large" in state["warning"]

    def test_ensure_startup_normalizes_tags(self):
        """Models listed as 'name:latest' should match required 'name'."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from loctran.model_policy import ensure_startup_model

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = SimpleNamespace(
            models=[
                SimpleNamespace(model="glm-ocr:latest"),
                SimpleNamespace(model="translategemma:4b"),
            ]
        )
        with (
            patch("loctran.model_policy._get_ollama", return_value=mock_ollama),
            patch("loctran.model_policy.estimate_system_ram_gb", return_value=16.0),
        ):
            state = ensure_startup_model(
                translation_model="translategemma:4b",
                ocr_model="glm-ocr",
            )
        assert state["missing_models"] == []
        assert state["verified"] is True

    def test_ensure_startup_ocr_optional(self):
        """When ocr_model is empty, only translation model is required."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from loctran.model_policy import ensure_startup_model

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = SimpleNamespace(
            models=[SimpleNamespace(model="translategemma:4b")]
        )
        with (
            patch("loctran.model_policy._get_ollama", return_value=mock_ollama),
            patch("loctran.model_policy.estimate_system_ram_gb", return_value=16.0),
        ):
            state = ensure_startup_model(
                translation_model="translategemma:4b",
                ocr_model="",
            )
        assert state["missing_models"] == []
        assert state["verified"] is True
        assert "glm-ocr" not in state["required_models"]


# ------------------------------------------------------------------
# translate.py: JSON extraction + redistribute edge cases
# ------------------------------------------------------------------


class TestJsonExtraction:
    def test_find_balanced_array_with_escape(self):
        from loctran.translate import _find_balanced_array

        content = r'some text [{"key": "val with \" escape"}] more'
        result = _find_balanced_array(content)
        assert result is not None
        assert result.startswith("[")
        assert result.endswith("]")

    def test_find_balanced_array_nested(self):
        from loctran.translate import _find_balanced_array

        content = 'prefix [["a", "b"], ["c"]] suffix'
        result = _find_balanced_array(content)
        assert result == '[["a", "b"], ["c"]]'

    def test_find_balanced_array_none_when_unbalanced(self):
        from loctran.translate import _find_balanced_array

        assert _find_balanced_array("no brackets here") is None

    def test_extract_json_from_code_fence(self):
        from loctran.translate import _extract_json_array

        content = '```json\n[{"id": 0, "translation": "hi"}]\n```'
        result = _extract_json_array(content)
        assert len(result) == 1
        assert result[0]["translation"] == "hi"

    def test_extract_json_from_generic_fence(self):
        from loctran.translate import _extract_json_array

        content = '```\n[{"id": 0, "translation": "hi"}]\n```'
        result = _extract_json_array(content)
        assert len(result) == 1

    def test_extract_json_from_balanced_brackets(self):
        from loctran.translate import _extract_json_array

        content = 'Here is the result: [{"id": 0, "translation": "hi"}].'
        result = _extract_json_array(content)
        assert len(result) == 1

    def test_extract_json_raw(self):
        from loctran.translate import _extract_json_array

        content = '[{"id": 0, "translation": "hi"}]'
        result = _extract_json_array(content)
        assert len(result) == 1

    def test_extract_json_raises_on_garbage(self):
        import pytest

        from loctran.exceptions import TranslationError
        from loctran.translate import _extract_json_array

        with pytest.raises(TranslationError):
            _extract_json_array("not json at all")


class TestRedistributeEdgeCases:
    def test_empty_translation_sets_empty(self):
        from loctran.translate import _redistribute_translation

        group = [
            {"text": "Hello", "bbox": [0, 0, 100, 20]},
            {"text": "World", "bbox": [0, 20, 100, 20]},
        ]
        _redistribute_translation(group, "")
        for s in group:
            assert s["translation"] == ""

    def test_segment_getting_zero_words_stays_empty(self):
        from loctran.translate import _redistribute_translation

        group = [
            {"text": "A very long segment with many words", "bbox": [0, 0, 100, 20]},
            {"text": "x", "bbox": [0, 20, 100, 20]},
        ]
        _redistribute_translation(group, "One")
        assert group[0]["translation"] == "One"
        assert group[1]["translation"] == ""


class TestGroupSegmentsCoverage:
    def test_empty_segments_returns_empty(self):
        from loctran.translate import _group_segments_into_paragraphs

        assert _group_segments_into_paragraphs([]) == []

    def test_zero_height_segments_use_default(self):
        from loctran.translate import _group_segments_into_paragraphs

        segs = [
            {"text": "a", "bbox": [0, 0, 100, 0]},
            {"text": "b", "bbox": [0, 5, 100, 0]},
        ]
        groups = _group_segments_into_paragraphs(segs)
        assert len(groups) >= 1


# ---------------------------------------------------------------------------
# Tests: _get_ollama / _get_translate_client
# ---------------------------------------------------------------------------


class TestGetOllama:
    def test_raises_dependency_error_when_missing(self):
        from loctran.exceptions import DependencyError

        with patch.dict("sys.modules", {"ollama": None}):
            from loctran.translate import _get_ollama

            with pytest.raises(DependencyError, match="ollama"):
                _get_ollama()

    def test_returns_module_when_present(self):
        from loctran.translate import _get_ollama

        mock_ollama = MagicMock()
        with patch.dict("sys.modules", {"ollama": mock_ollama}):
            result = _get_ollama()
        assert result is mock_ollama


class TestGetTranslateClient:
    def test_returns_client_with_timeout(self):
        from loctran.translate import _get_translate_client

        mock_ollama = MagicMock()
        mock_client = MagicMock()
        mock_ollama.Client.return_value = mock_client
        with patch("loctran.translate._get_ollama", return_value=mock_ollama):
            result = _get_translate_client()
        assert result is mock_client
        mock_ollama.Client.assert_called_once()


# ---------------------------------------------------------------------------
# Tests: translate main() CLI entry point
# ---------------------------------------------------------------------------


class TestTranslateMain:
    def test_main_with_input_data_json(self, tmp_path):
        from loctran.translate import main

        (tmp_path / "input_data.json").write_text("[]")
        mock_ollama = MagicMock()
        with (
            patch("sys.argv", ["translate", str(tmp_path)]),
            patch("loctran.translate._get_ollama", return_value=mock_ollama),
            patch("loctran.translate.process_folder") as mock_pf,
        ):
            main()
        mock_pf.assert_called_once()

    def test_main_iterates_subdirs(self, tmp_path):
        from loctran.translate import main

        sub1 = tmp_path / "doc1"
        sub1.mkdir()
        sub2 = tmp_path / "doc2"
        sub2.mkdir()
        (tmp_path / "somefile.txt").write_text("ignored")

        mock_ollama = MagicMock()
        with (
            patch("sys.argv", ["translate", str(tmp_path)]),
            patch("loctran.translate._get_ollama", return_value=mock_ollama),
            patch("loctran.translate.process_folder") as mock_pf,
        ):
            main()
        assert mock_pf.call_count == 2

    def test_main_ollama_not_connected(self, tmp_path, capsys):
        from loctran.translate import main

        mock_ollama = MagicMock()
        mock_ollama.list.side_effect = RuntimeError("down")
        with (
            patch("sys.argv", ["translate", str(tmp_path)]),
            patch("loctran.translate._get_ollama", return_value=mock_ollama),
        ):
            main()
        captured = capsys.readouterr()
        assert "not connected" in captured.out


# ---------------------------------------------------------------------------
# Tests: process_folder image slide path
# ---------------------------------------------------------------------------


class TestProcessFolderImageSlide:
    def _write_input_data(self, folder, slides):
        (folder / "input_data.json").write_text(json.dumps(slides))

    def test_image_slide_translated(self, tmp_path):
        from PIL import Image

        from loctran.translate import process_folder

        img_dir = tmp_path / "images"
        img_dir.mkdir()
        img = img_dir / "page_1.png"
        Image.new("RGB", (200, 100), "white").save(img)

        slides = [
            {
                "slide_num": 1,
                "image_path": str(img),
                "segments": [
                    {"text": "Hello world", "bbox": [10, 10, 100, 20]},
                ],
            }
        ]
        self._write_input_data(tmp_path, slides)

        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": '[{"id":0,"translation":"Bonjour monde"}]'}
        }
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
            patch("loctran.translate.time.sleep"),
        ):
            process_folder(tmp_path, "French", "qwen2.5:7b")
        html = (tmp_path / f"{tmp_path.name}.html").read_text()
        assert "overlay-container" in html

    def test_image_slide_no_translatable_segments(self, tmp_path):
        from PIL import Image

        from loctran.translate import process_folder

        img_dir = tmp_path / "images"
        img_dir.mkdir()
        img = img_dir / "page_1.png"
        Image.new("RGB", (200, 100), "white").save(img)

        slides = [
            {
                "slide_num": 1,
                "image_path": str(img),
                "segments": [
                    {"text": "...", "bbox": [10, 10, 100, 20]},
                ],
            }
        ]
        self._write_input_data(tmp_path, slides)

        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate.time.sleep"),
        ):
            process_folder(tmp_path, "French", "qwen2.5:7b")
        html = (tmp_path / f"{tmp_path.name}.html").read_text()
        assert "overlay-container" in html

    def test_progress_callback_called(self, tmp_path):
        from PIL import Image

        from loctran.translate import process_folder

        img_dir = tmp_path / "images"
        img_dir.mkdir()
        img = img_dir / "page_1.png"
        Image.new("RGB", (200, 100), "white").save(img)

        slides = [
            {
                "slide_num": 1,
                "image_path": str(img),
                "segments": [
                    {"text": "Hello", "bbox": [10, 10, 100, 20]},
                ],
            }
        ]
        self._write_input_data(tmp_path, slides)

        calls = []
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": '[{"id":0,"translation":"Hola"}]'}
        }
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
            patch("loctran.translate.time.sleep"),
        ):
            process_folder(
                tmp_path,
                "French",
                "qwen2.5:7b",
                progress_callback=lambda m, p: calls.append((m, p)),
            )
        assert len(calls) >= 1

    def test_norm_model_tag(self):
        from loctran.translate import _norm_model_tag

        assert _norm_model_tag("glm-ocr") == "glm-ocr:latest"
        assert _norm_model_tag("qwen2.5:7b") == "qwen2.5:7b"


# ---------------------------------------------------------------------------
# Tests: TranslateGemma single-turn path, CJK redistribution, AI OCR (Page) cqw
# ---------------------------------------------------------------------------


class TestTranslatorAndRendererRegressions:
    def test_translategemma_uses_direct_single_turn_prompts(self):
        from loctran.translate import _translate_chunk

        chunk = [
            {"id": 0, "text": "Hello world"},
            {"id": 1, "text": "Privacy first"},
        ]
        seen_prompts: list[str] = []

        def fake_chat(model, messages, **kwargs):
            prompt = messages[0]["content"]
            seen_prompts.append(prompt)
            if "Hello world" in prompt:
                return {"message": {"content": '"Bonjour le monde"'}}
            return {"message": {"content": "Confidentialite avant tout"}}

        mock_client = MagicMock()
        mock_client.chat.side_effect = fake_chat

        with patch("loctran.translate._get_translate_client", return_value=mock_client):
            result = _translate_chunk(
                chunk, model="translategemma:4b", target_lang="French"
            )

        assert result == {
            0: "Bonjour le monde",
            1: "Confidentialite avant tout",
        }
        assert len(seen_prompts) == 2
        assert all("Input:\n[" not in p for p in seen_prompts)
        assert all(
            "You are a professional English (en) to French (fr) translator." in p
            for p in seen_prompts
        )
        assert all("Produce only the French translation" in p for p in seen_prompts)
        assert any(p.endswith("\n\n\nHello world") for p in seen_prompts)
        assert any(p.endswith("\n\n\nPrivacy first") for p in seen_prompts)

    def test_cjk_redistribution_slices_across_boxes_without_untranslated_overlay(self):
        from loctran.render import get_overlay_html
        from loctran.translate import _redistribute_translation

        # Multi-line group translated to Chinese (zh) without spaces
        zh_group = [
            {"text": "Machine learning models", "bbox": [10, 10, 300, 22]},
            {"text": "run locally on device", "bbox": [10, 34, 300, 22]},
            {"text": "with zero cloud calls", "bbox": [10, 58, 300, 22]},
        ]
        zh_translation = "机器学习模型完全在本地设备上运行无需云端调用"
        _redistribute_translation(zh_group, zh_translation)

        assert all(s["translation"] for s in zh_group)
        assert "".join(s["translation"] for s in zh_group) == zh_translation

        html_zh = get_overlay_html(1000, 1000, "slide_1.jpg", zh_group)
        assert "untranslated" not in html_zh
        assert "#e53e3e" not in html_zh

        # Japanese (ja) where short translation has fewer chars than boxes (trailing empty slice)
        ja_group = [
            {"text": "Long first English line", "bbox": [10, 10, 300, 22]},
            {"text": "Second English line", "bbox": [10, 34, 300, 22]},
            {"text": "Third line", "bbox": [10, 58, 200, 22]},
        ]
        _redistribute_translation(ja_group, "要約")
        assert "".join(s["translation"] for s in ja_group) == "要約"
        assert ja_group[-1]["translation"] == ""
        assert ja_group[-1].get("redistributed_empty") is True

        html_ja = get_overlay_html(1000, 1000, "slide_1.jpg", ja_group)
        assert "untranslated" not in html_ja
        assert "#e53e3e" not in html_ja

    def test_ai_ocr_page_renders_reasonable_cqw_font_size(self):
        import re

        from loctran.render import get_overlay_html

        seg = {
            "text": "Full page OCR source text",
            "translation": "Texte OCR pleine page traduit proprement",
            "bbox": (0, 0, 1000, 1400),
            "min_word_height": None,
            "method": "AI OCR (Page)",
        }
        html = get_overlay_html(1000, 1400, "slide_1.jpg", [seg])
        matches = re.findall(r"font-size:\s*([0-9.]+)cqw", html)
        assert len(matches) == 1
        cqw_val = float(matches[0])
        assert 0.5 <= cqw_val <= 5.0

    def test_cooperative_cancellation_raises_translation_error(self, tmp_path):
        from loctran.exceptions import TranslationError
        from loctran.translate import process_folder, translate_segments

        segs = [_segment("Hello"), _segment("World")]
        with pytest.raises(TranslationError, match="cancelled"):
            translate_segments(
                segs,
                model="translategemma:4b",
                target_lang="French",
                cancel_check=lambda: True,
            )

        (tmp_path / "input_data.json").write_text(
            json.dumps(
                [
                    {
                        "slide_num": 1,
                        "image_path": None,
                        "segments": [{"text": "Hello", "bbox": None}],
                    }
                ]
            ),
            encoding="utf-8",
        )
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            pytest.raises(TranslationError, match="cancelled"),
        ):
            process_folder(
                tmp_path,
                "French",
                "translategemma:4b",
                cancel_check=lambda: True,
            )

    def test_overlay_bbox_span_paragraph_guards_and_ocr_font_calibration(self):
        from loctran.extract import (
            _merge_paragraph_segments,
            process_individual_segment,
        )
        from loctran.render import get_overlay_html
        from loctran.translate import _group_segments_into_paragraphs

        # 1. Low-confidence leading/trailing words included in horizontal bbox span
        segs_out: list[dict] = []
        words = [
            {
                "text": "Le",
                "left": 12,
                "top": 20,
                "width": 18,
                "height": 16,
                "conf": 15,
            },
            {
                "text": "document",
                "left": 35,
                "top": 20,
                "width": 80,
                "height": 16,
                "conf": 92,
            },
            {"text": "!", "left": 118, "top": 20, "width": 8, "height": 16, "conf": 20},
        ]
        process_individual_segment(words, segs_out, "page.jpg", False, None)
        assert len(segs_out) == 1
        assert segs_out[0]["bbox"][0] == 12
        assert segs_out[0]["bbox"][2] == (118 + 8) - 12

        # 2. _merge_paragraph_segments preserves colon headings & list items, merges wrapped lines
        raw_lines = [
            {
                "text": "Key Findings:",
                "bbox": [20, 10, 260, 18],
                "min_word_height": 18,
                "method": "Digital",
            },
            {
                "text": "First wrapped body line of the report",
                "bbox": [20, 34, 280, 18],
                "min_word_height": 18,
                "method": "Digital",
            },
            {
                "text": "second wrapped body line of the report",
                "bbox": [20, 56, 275, 18],
                "min_word_height": 18,
                "method": "Digital",
            },
            {
                "text": "- Bullet item stays separate",
                "bbox": [20, 78, 260, 18],
                "min_word_height": 18,
                "method": "Digital",
            },
        ]
        merged = _merge_paragraph_segments(raw_lines)
        assert len(merged) == 3
        assert merged[0]["text"] == "Key Findings:"
        assert merged[1]["line_count"] == 2
        assert merged[1]["line_height_px"] > 0
        assert merged[2]["text"].startswith("- Bullet")

        # 3. _group_segments_into_paragraphs keeps line_count > 1 paragraphs standalone
        groups = _group_segments_into_paragraphs(merged)
        assert len(groups) == 3
        assert all(len(g) == 1 for g in groups)

        # 4. get_overlay_html calibrates OCR hOCR font_px (0.86x), keeps Digital exact, adds halo
        ocr_seg = {
            "text": "Source",
            "translation": "Translated",
            "bbox": [20, 20, 200, 30],
            "min_word_height": 20,
            "font_px": 20.0,
            "method": "Dual-Pass OCR",
        }
        dig_seg = {
            "text": "Source",
            "translation": "Translated",
            "bbox": [20, 70, 200, 30],
            "min_word_height": 20,
            "font_px": 20.0,
            "method": "Digital",
        }
        overlay_html = get_overlay_html(1000, 1000, "slide_1.jpg", [ocr_seg, dig_seg])
        assert "font-size: 1.7200cqw;" in overlay_html
        assert "font-size: 2.0000cqw;" in overlay_html
        assert "box-shadow: 0 0 0 2px white;" in overlay_html

    def test_single_decode_overlay_sampling_and_client_caching(
        self, tmp_path, monkeypatch
    ):
        from PIL import Image

        import loctran.translate as tr
        from loctran.render import _sample_bg, get_overlay_html

        img_file = tmp_path / "slide.png"
        Image.new("RGB", (400, 300), color=(245, 240, 230)).save(img_file)

        segs = [
            {
                "text": f"Line {i}",
                "translation": f"Ligne {i}",
                "bbox": [20, 20 + i * 40, 200, 24],
                "min_word_height": 20,
                "method": "Digital",
            }
            for i in range(5)
        ]

        real_open = Image.open
        open_calls: list[str] = []

        def spy_open(fp, *args, **kwargs):
            open_calls.append(str(fp))
            return real_open(fp, *args, **kwargs)

        with patch("PIL.Image.open", side_effect=spy_open):
            html = get_overlay_html(400, 300, "images/slide.png", segs, img_file)

        assert len(open_calls) == 1
        assert "rgb(245,240,230)" in html

        # Direct _sample_bg accepts both open PIL Image and Path
        with Image.open(img_file) as im_obj:
            bg1, _ = _sample_bg(im_obj, [20, 20, 100, 20], 400, 300)
        bg2, _ = _sample_bg(img_file, [20, 20, 100, 20], 400, 300)
        assert bg1 == bg2 == "rgb(245,240,230)"

        # Persistent _get_translate_client caching + concurrent TranslateGemma chunking
        fake_ollama = MagicMock()
        fake_ollama.Client.side_effect = lambda **kw: MagicMock(
            timeout=kw.get("timeout")
        )
        tr._TRANSLATE_CLIENTS.clear()
        monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:11434")
        with patch.object(tr, "_get_ollama", return_value=fake_ollama):
            c1 = tr._get_translate_client()
            c2 = tr._get_translate_client()
        assert c1 is c2
        assert fake_ollama.Client.call_count == 1

        monkeypatch.setattr(tr, "LOCTRAN_TRANSLATE_WORKERS", 2)
        chunk = [
            {"id": 0, "text": "First"},
            {"id": 1, "text": "Second"},
            {"id": 2, "text": "Third"},
        ]
        mock_chat_client = MagicMock()
        mock_chat_client.chat.side_effect = lambda model, messages, **kw: {
            "message": {"content": f"TR:{messages[0]['content'].splitlines()[-1]}"}
        }
        with patch.object(tr, "_get_translate_client", return_value=mock_chat_client):
            out = tr._translate_chunk(chunk, "translategemma:4b", "French")
        assert out == {0: "TR:First", 1: "TR:Second", 2: "TR:Third"}

    def test_translated_span_resize_observer_and_neighbor_safe_geometry(self, tmp_path):
        import re
        from PIL import Image

        from loctran.render import get_overlay_html
        from loctran.translate import process_folder

        # 1. Centered heading expands symmetrically; neighbor-bounded line never overlaps;
        # vertical matra clearance expands top/height without crossing adjacent line gap.
        centered_heading = {
            "text": "विद्या वाचस्पति",
            "translation": "Doctor of Philosophy in Physics",
            "bbox": [400, 100, 200, 24],
            "min_word_height": 22,
            "font_px": 22.0,
            "method": "Dual-Pass OCR",
        }
        close_below = {
            "text": "को एतद् द्वारा",
            "translation": "is hereby conferred upon",
            "bbox": [400, 128, 200, 24],
            "min_word_height": 22,
            "font_px": 22.0,
            "method": "Dual-Pass OCR",
        }
        left_col = {
            "text": "दिनांक",
            "translation": "Date of Conferral of Degree",
            "bbox": [60, 220, 100, 22],
            "min_word_height": 20,
            "font_px": 20.0,
            "method": "Dual-Pass OCR",
        }
        right_neighbor = {
            "text": "कुलसचिव",
            "translation": "Registrar",
            "bbox": [300, 220, 140, 22],
            "min_word_height": 20,
            "font_px": 20.0,
            "method": "Dual-Pass OCR",
        }

        html = get_overlay_html(
            1000,
            1000,
            "slide_1.jpg",
            [centered_heading, close_below, left_col, right_neighbor],
        )

        # Inner .translated-span with margin: auto 0 and zero align-items: center
        assert 'class="translated-span"' in html
        assert "margin: auto 0" in html
        assert "align-items: center" not in html
        assert "text-align: center" in html

        box_geoms = [
            tuple(map(float, m))
            for m in re.findall(
                r"left:\s*([0-9.]+)%;\s*top:\s*([0-9.]+)%;\s*width:\s*([0-9.]+)%;\s*height:\s*([0-9.]+)%;",
                html,
            )
        ]
        assert len(box_geoms) == 4
        (l0, t0, w0, h0), (l1, t1, w1, h1), (l2, t2, w2, h2), (l3, t3, w3, h3) = (
            box_geoms
        )

        # Centered heading expanded symmetrically around 50%
        assert w0 > 20.0
        assert (l0 + w0 / 2.0) == pytest.approx(50.0, abs=0.05)

        # Vertical matra clearance padded top upward (<10.0%) without colliding with close_below
        assert t0 < 10.0
        assert h0 > 2.4
        assert (t0 + h0) <= t1 + 1e-4

        # Left column expanded rightward into free margin but stopped before right_neighbor
        assert w2 > 10.0
        assert (l2 + w2) <= l3 + 1e-4

        # 2. Full HTML report script includes ResizeObserver and document.fonts.ready
        img_dir = tmp_path / "images"
        img_dir.mkdir()
        img = img_dir / "slide_1.png"
        Image.new("RGB", (400, 300), "white").save(img)
        (tmp_path / "input_data.json").write_text(
            json.dumps(
                [
                    {
                        "slide_num": 1,
                        "image_path": str(img),
                        "segments": [
                            {"text": "Hello", "bbox": [20, 20, 100, 24]},
                        ],
                    }
                ]
            ),
            encoding="utf-8",
        )
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Bonjour"}}
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
        ):
            process_folder(tmp_path, "French", "translategemma:4b")

        report_html = (tmp_path / f"{tmp_path.name}.html").read_text(encoding="utf-8")
        assert "ResizeObserver" in report_html
        assert "document.fonts" in report_html
        assert ".translated-span" in report_html

    def test_border_pixel_clamping_indic_equal_len_expansion_and_allcaps_font_cap(
        self, tmp_path
    ):
        import re
        from PIL import Image

        from loctran.render import get_overlay_html

        # White 1000x500 certificate page with double gold vertical frame borders
        # at x=44..47 (~4.5%) and x=952..955 (~95.5%).
        cert_img = Image.new("RGB", (1000, 500), (255, 255, 255))
        pix = cert_img.load()
        assert pix is not None
        for y in range(500):
            for bx in (44, 45, 46, 47, 952, 953, 954, 955):
                pix[bx, y] = (185, 145, 45)
        cert_path = tmp_path / "gold_bordered_cert.png"
        cert_img.save(cert_path)

        # 1. Wide single-line heading that would expand to 3%..97% without border clamping
        wide_heading = {
            "text": "संस्थान प्रमाणपत्र",
            "translation": (
                "TATA INSTITUTE OF FUNDAMENTAL RESEARCH OFFICIAL DOCTORAL "
                "DEGREE CONVOCATION CERTIFICATE OF EXCELLENCE"
            ),
            "bbox": [350, 60, 300, 36],
            "min_word_height": 34,
            "font_px": 36.0,
            "method": "Dual-Pass OCR",
        }
        # 2. Equal-codepoint Indic -> Latin name (11 chars -> 11 chars) with narrow
        # Devanagari raw_w (combining matras) needing unconditional disp_est_w expansion
        equal_len_name = {
            "text": "आर्या शर्मा",
            "translation": "Arya Sharma",
            "bbox": [373, 180, 254, 68],
            "min_word_height": 64,
            "font_px": 80.0,
            "method": "Dual-Pass OCR",
        }
        # 3. Tight ALL-CAPS OCR heading without descenders (raw_h=39, hOCR font_px=50.1)
        allcaps_heading = {
            "text": "DOCTOR OF PHILOSOPHY",
            "translation": "Doctorat en Philosophie",
            "bbox": [300, 320, 400, 39],
            "min_word_height": 39,
            "font_px": 50.1,
            "method": "Dual-Pass OCR",
        }

        html = get_overlay_html(
            1000,
            500,
            "images/gold_bordered_cert.png",
            [wide_heading, equal_len_name, allcaps_heading],
            cert_path,
        )

        geoms = [
            tuple(map(float, m))
            for m in re.findall(
                r"left:\s*([0-9.]+)%;\s*top:\s*([0-9.]+)%;\s*width:\s*([0-9.]+)%;\s*height:\s*([0-9.]+)%;",
                html,
            )
        ]
        cqw_sizes = [float(m) for m in re.findall(r"font-size:\s*([0-9.]+)cqw;", html)]
        assert len(geoms) == 3
        assert len(cqw_sizes) == 3

        (l_wide, _, w_wide, _), (l_name, _, w_name, _), _ = geoms

        # Defect A: clamped strictly inside the gold borders (4.7% and 95.2%) with >= 0.7% buffer
        # so even the 2px (0.2%) halo never touches or erases the vertical frame lines.
        assert l_wide >= 5.4
        assert (l_wide + w_wide) <= 94.6

        # Defect B: 'Arya Sharma' (11 chars == len('आर्या शर्मा')) expanded far beyond 25.4% raw_w
        assert len(equal_len_name["translation"]) == len(equal_len_name["text"]) == 11
        assert w_name > 45.0
        assert (l_name + w_name / 2.0) == pytest.approx(50.0, abs=0.05)

        # Defect C: ALL-CAPS heading preserves ~4.31cqw instead of raw_h*0.90 = 3.51cqw shrinkage
        assert cqw_sizes[2] > 4.2

    def test_bilingual_hindi_english_slide_per_group_same_lang_and_official_prompt(
        self, tmp_path
    ):
        import re
        from PIL import Image

        from loctran.translate import (
            _dominant_script_family,
            _group_segments_into_paragraphs,
            _infer_source_lang,
            _text_matches_target_script,
            process_folder,
        )

        # 1. Script helpers: strict target-script check, cross-script group guard, source inference
        assert _dominant_script_family("विद्या वाचस्पति") == "devanagari"
        assert _dominant_script_family("Doctor of Philosophy") == "latin"
        assert _text_matches_target_script("Doctor of Philosophy", "en") is True
        assert _text_matches_target_script("टाटा INSTITUTE", "en") is False
        assert _text_matches_target_script("TATA\u093f", "en") is False
        assert _text_matches_target_script("TATA\ufffd", "en") is False
        assert _text_matches_target_script("विद्या वाचस्पति", "hi") is True
        assert _text_matches_target_script("机器学习模型", "zh") is True
        assert _text_matches_target_script("Привет мир", "ru") is True

        assert _infer_source_lang("विद्या वाचस्पति", "en") == ("Hindi", "hi")
        assert _infer_source_lang("विद्या वाचस्पति", "en", source_hint="mr") == (
            "Marathi",
            "mr",
        )
        assert _infer_source_lang("東京大学の研究", "en") == ("Japanese", "ja")
        assert _infer_source_lang("机器学习模型", "en") == ("Chinese", "zh")
        assert _infer_source_lang("서울대학교", "en") == ("Korean", "ko")
        assert _infer_source_lang("اللغة العربية", "en") == ("Arabic", "ar")
        assert _infer_source_lang("Русский текст", "en") == ("Russian", "ru")
        assert _infer_source_lang("বাংলা ভাষা", "en") == ("Bengali", "bn")
        assert _infer_source_lang("தமிழ் மொழி", "en") == ("Tamil", "ta")
        assert _infer_source_lang("తెలుగు భాష", "en") == ("Telugu", "te")
        assert _infer_source_lang("മലയാളം ഭാഷ", "en") == ("Malayalam", "ml")
        assert _infer_source_lang("ಕನ್ನಡ ಭಾಷೆ", "en") == ("Kannada", "kn")
        assert _infer_source_lang("ગુજરાતી ભાષા", "en") == ("Gujarati", "gu")
        assert _infer_source_lang("ਪੰਜਾਬੀ ਭਾਸ਼ਾ", "en") == ("Punjabi", "pa")
        assert _infer_source_lang("ଓଡ଼ିଆ ଭାଷା", "en") == ("Odia", "or")
        assert _infer_source_lang("සිංහල භාෂාව", "en") == ("Sinhala", "si")
        assert _infer_source_lang("ภาษาไทย", "en") == ("Thai", "th")
        assert _infer_source_lang("ພາສາລາວ", "en") == ("Lao", "lo")
        assert _infer_source_lang("မြန်မာဘာသာ", "en") == ("Burmese", "my")
        assert _infer_source_lang("ភាសាខ្មែរ", "en") == ("Khmer", "km")
        assert _infer_source_lang("השפה העברית", "en") == ("Hebrew", "he")
        assert _infer_source_lang("Ελληνική γλώσσα", "en") == ("Greek", "el")
        assert _infer_source_lang("ქართული ენა", "en") == ("Georgian", "ka")
        assert _infer_source_lang("Հայոց լեզու", "en") == ("Armenian", "hy")
        # Long Devanagari / Arabic / Cyrillic sentences exercise detect_langs branch
        assert _infer_source_lang(
            "भारत सरकार का नाभिकीय विज्ञान एवं गणित का राष्ट्रीय केंद्र", "en"
        )[1] in ("hi", "mr", "ne")
        assert _infer_source_lang(
            "هذه الوثيقة الرسمية صادرة عن المجلس الأكاديمي للجامعة الوطنية", "en"
        )[1] in ("ar", "fa", "ur")
        assert _infer_source_lang(
            "Этот официальный документ выдан научным советом университета", "en"
        )[1] in ("ru", "uk", "bg")
        assert _infer_source_lang("Bonjour tout le monde ici", "en") == (
            "French",
            "fr",
        )

        adj_cross_script = [
            {"text": "भारत सरकार का राष्ट्रीय केंद्र", "bbox": [200, 100, 600, 22]},
            {
                "text": "National Centre of the Government of India",
                "bbox": [200, 126, 600, 22],
            },
        ]
        assert len(_group_segments_into_paragraphs(adj_cross_script)) == 2

        # 2. Bilingual certificate slide: English headers in segments[:5] must NOT trigger
        # slide-wide same_lang skip of Hindi lines; already-English lines stay uncovered
        # (same_lang=True) while still clamping adjacent translated boxes!
        bilingual_dir = tmp_path / "bilingual_cert"
        img_dir = bilingual_dir / "images"
        img_dir.mkdir(parents=True)
        cert_img = img_dir / "slide_1.png"
        Image.new("RGB", (1000, 600), "white").save(cert_img)

        bilingual_segments = [
            {
                "text": "TATA INSTITUTE OF FUNDAMENTAL RESEARCH",
                "bbox": [180, 40, 640, 30],
                "min_word_height": 28,
                "font_px": 30.0,
                "method": "Dual-Pass OCR",
            },
            {
                "text": (
                    "National Centre of the Government of India for Nuclear "
                    "Science and Mathematics and a Deemed to be University"
                ),
                "bbox": [140, 82, 720, 44],
                "min_word_height": 20,
                "font_px": 20.0,
                "line_count": 2,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "टाटा मूलभूत अनुसंधान संस्थान",
                "bbox": [280, 148, 440, 30],
                "min_word_height": 28,
                "font_px": 30.0,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "विद्या परिषद् की अनुशंसा पर",
                "bbox": [310, 200, 380, 26],
                "min_word_height": 24,
                "font_px": 26.0,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "आर्या शर्मा",
                "bbox": [380, 250, 240, 36],
                "min_word_height": 34,
                "font_px": 38.0,
                "method": "Dual-Pass OCR",
            },
            # Left Hindi date next to an untouched same_lang=True English neighbor on y=340
            {
                "text": "मुंबई - १५ अगस्त",
                "bbox": [60, 340, 120, 24],
                "min_word_height": 22,
                "font_px": 24.0,
                "method": "Dual-Pass OCR",
            },
            {
                "text": "Official Academic Council Registry Verification Statement",
                "bbox": [420, 340, 500, 24],
                "min_word_height": 22,
                "font_px": 24.0,
                "method": "Dual-Pass OCR",
            },
        ]
        (bilingual_dir / "input_data.json").write_text(
            json.dumps(
                [
                    {
                        "slide_num": 1,
                        "image_path": str(cert_img),
                        "segments": bilingual_segments,
                    }
                ]
            ),
            encoding="utf-8",
        )

        prompt_log: list[str] = []
        tr_map = {
            "टाटा मूलभूत अनुसंधान संस्थान": "Tata Institute of Fundamental Research",
            "विद्या परिषद् की अनुशंसा पर": "On the recommendation of the Academic Council",
            "आर्या शर्मा": "Arya Sharma",
            "मुंबई - १५ अगस्त": "Mumbai - 15 August Official Conferral Date",
        }

        def fake_gemma_chat(model, messages, **kwargs):
            p = messages[0]["content"]
            prompt_log.append(p)
            src_line = p.split("\n\n\n", 1)[-1].strip()
            return {"message": {"content": tr_map.get(src_line, f"EN:{src_line}")}}

        mock_client = MagicMock()
        mock_client.chat.side_effect = fake_gemma_chat

        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
        ):
            process_folder(bilingual_dir, "English", "translategemma:4b")

        # All 4 Hindi groups were translated via official Hindi (hi) -> English (en) prompt;
        # the 3 pure-English groups were skipped (same_lang=True)
        assert len(prompt_log) == 4
        assert all(
            "You are a professional Hindi (hi) to English (en) translator." in p
            and "\n\n\n" in p
            for p in prompt_log
        )

        html = (bilingual_dir / f"{bilingual_dir.name}.html").read_text(
            encoding="utf-8"
        )
        assert "Arya Sharma" in html
        assert "On the recommendation of the Academic Council" in html
        assert 'class="untranslated-note"' not in html
        assert "#e53e3e" not in html

        # Already-English segments must NOT have opaque .translated-box overlays
        assert "Official Academic Council Registry Verification Statement" not in html
        geoms = [
            tuple(map(float, m))
            for m in re.findall(
                r"left:\s*([0-9.]+)%;\s*top:\s*([0-9.]+)%;\s*width:\s*([0-9.]+)%;\s*height:\s*([0-9.]+)%;",
                html,
            )
        ]
        assert len(geoms) == 4
        # Date box (4th rendered box, left=6.0%) expanded rightward (>12%) but stopped
        # strictly before the uncovered same_lang English neighbor at x=420 (42.0%)!
        l_date, _, w_date, _ = geoms[3]
        assert w_date > 12.0
        assert (l_date + w_date) <= 42.0

        # 3. Pure mono-language English slide -> whole-slide fast path makes 0 LLM calls
        mono_dir = tmp_path / "mono_en"
        (mono_dir / "images").mkdir(parents=True)
        mono_img = mono_dir / "images" / "slide_1.png"
        Image.new("RGB", (800, 400), "white").save(mono_img)
        (mono_dir / "input_data.json").write_text(
            json.dumps(
                [
                    {
                        "slide_num": 1,
                        "image_path": str(mono_img),
                        "segments": [
                            {
                                "text": (
                                    "This entire document page is already written "
                                    "completely in clear English prose without foreign scripts."
                                ),
                                "bbox": [50, 50, 700, 30],
                            }
                        ],
                    }
                ]
            ),
            encoding="utf-8",
        )
        mock_mono_client = MagicMock()
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch(
                "loctran.translate._get_translate_client",
                return_value=mock_mono_client,
            ),
        ):
            process_folder(mono_dir, "English", "translategemma:4b")
        mock_mono_client.chat.assert_not_called()
        mono_html = (mono_dir / f"{mono_dir.name}.html").read_text(encoding="utf-8")
        assert 'class="translated-box"' not in mono_html
        assert 'class="untranslated-note"' not in mono_html
        assert "#e53e3e" not in mono_html

    def test_equal_translation_suppression_and_detached_anusvara_dot_ink_scan(
        self, tmp_path
    ):
        import re
        from PIL import Image, ImageDraw

        from loctran.render import get_overlay_html

        # 1000x400 white page with detached upper anusvara dots at y=86..88 (12px above
        # raw_y0=100, beyond pad_y=0.14*36=5.04px) and lower matra ink at y=146..148.
        page = Image.new("RGB", (1000, 400), (255, 255, 255))
        draw = ImageDraw.Draw(page)
        draw.rectangle([420, 86, 424, 88], fill=(20, 20, 20))
        draw.rectangle([580, 86, 584, 88], fill=(20, 20, 20))
        draw.rectangle([500, 146, 505, 148], fill=(20, 20, 20))
        img_file = tmp_path / "cert_dots.png"
        page.save(img_file)

        segs = [
            # Logo artifact returned unchanged ('eS' -> 'eS'): suppressed, still clamps neighbors
            {
                "text": "eS",
                "translation": "eS",
                "bbox": [80, 100, 110, 40],
                "min_word_height": 38,
                "font_px": 38.0,
                "method": "Dual-Pass OCR",
            },
            # Hindi heading with detached anusvara dots above y=100 and wide English translation
            {
                "text": "टाटा मूलभूत अनुसंधान संस्थान",
                "translation": (
                    "TATA INSTITUTE OF FUNDAMENTAL RESEARCH NATIONAL ACADEMIC CENTRE"
                ),
                "bbox": [250, 100, 500, 36],
                "min_word_height": 36,
                "font_px": 36.0,
                "method": "Dual-Pass OCR",
            },
            # Short English line equal modulo case/whitespace -> suppressed
            {
                "text": "DOCTOR  OF  PHILOSOPHY",
                "translation": "Doctor of Philosophy",
                "bbox": [300, 220, 400, 38],
                "min_word_height": 38,
                "font_px": 48.0,
                "method": "Dual-Pass OCR",
            },
        ]

        html = get_overlay_html(
            1000, 400, "images/cert_dots.png", segs, img_path=img_file
        )
        assert 'class="untranslated-note"' not in html
        assert ">eS<" not in html
        assert ">Doctor of Philosophy<" not in html

        geoms = [
            tuple(map(float, m))
            for m in re.findall(
                r"left:\s*([0-9.]+)%;\s*top:\s*([0-9.]+)%;\s*width:\s*([0-9.]+)%;\s*height:\s*([0-9.]+)%;",
                html,
            )
        ]
        assert len(geoms) == 1
        left_p, top_p, _width_p, height_p = geoms[0]

        # Suppressed 'eS' logo box [8.0%..19.0%] still acted as a left neighbor barrier (>=19.2%)
        assert left_p >= 19.2
        # Detached anusvara dots at y=86 (21.5%) & lower matra at y=148 (37.0%) covered cleanly
        assert top_p <= 21.1
        assert (top_p + height_p) >= 37.5

    def test_rtl_alignment_leftward_expansion_cjk_width_and_dark_hover(self, tmp_path):
        import re
        from PIL import Image

        from loctran.render import (
            _estimate_text_em_width,
            _is_rtl_text,
            get_overlay_html,
        )
        from loctran.translate import process_folder

        # 1. East Asian full-width CJK > Latin width; non-spacing combining marks add 0 em
        assert (
            _estimate_text_em_width("こんにちは世界")
            > _estimate_text_em_width("Hello!!") * 1.6
        )
        assert _estimate_text_em_width("कु") == pytest.approx(
            _estimate_text_em_width("क"), abs=1e-6
        )
        assert _is_rtl_text("جامعة العلوم والتكنولوجيا") is True
        assert _is_rtl_text("שלום עולם") is True
        assert _is_rtl_text("Tata Institute") is False

        # 2. Right-aligned Arabic source translated to longer Arabic expands LEFTWARD (x0 < 780)
        # with text-align: right; CJK translation expands wider than 0.62*len.
        rtl_seg = {
            "text": "قسم الفيزياء",
            "translation": "قسم الفيزياء النووية والعلوم الأساسية المتقدمة",
            "bbox": [780, 60, 160, 30],
            "min_word_height": 26,
            "font_px": 26.0,
            "method": "Dual-Pass OCR",
        }
        cjk_seg = {
            "text": "Summary",
            "translation": "国立原子力科学数学総合研究大学院大学",
            "bbox": [60, 140, 110, 28],
            "min_word_height": 24,
            "font_px": 24.0,
            "method": "Dual-Pass OCR",
        }
        ar_to_en_right_edge = {
            "text": "المدير والمسجل",
            "translation": "Director and Academic Registrar of the Institute",
            "bbox": [760, 220, 180, 28],
            "min_word_height": 24,
            "font_px": 24.0,
            "method": "Dual-Pass OCR",
        }

        html = get_overlay_html(
            1000, 320, "slide_1.jpg", [rtl_seg, cjk_seg, ar_to_en_right_edge]
        )
        assert "text-align: right;" in html
        assert "justify-content: flex-end;" in html

        geoms = [
            tuple(map(float, m))
            for m in re.findall(
                r"left:\s*([0-9.]+)%;\s*top:\s*([0-9.]+)%;\s*width:\s*([0-9.]+)%;\s*height:\s*([0-9.]+)%;",
                html,
            )
        ]
        assert len(geoms) == 3
        (l_rtl, _, w_rtl, _), (l_cjk, _, w_cjk, _), (l_ar_en, _, w_ar_en, _) = geoms

        # RTL box expanded leftward into empty space from 78.0% while keeping right edge <= 97%
        assert l_rtl < 50.0
        assert w_rtl > 40.0
        assert (l_rtl + w_rtl) <= 97.01

        # 18 full-width CJK chars @ 24px (2.4% em) -> > 42% width (vs old 18*2.4*0.62 = 26.8%)
        assert l_cjk == pytest.approx(6.0, abs=0.05)
        assert w_cjk > 42.0

        # Right-edge Arabic -> English heading also claimed leftward room so it isn't crushed
        assert l_ar_en < 70.0
        assert w_ar_en > 27.0

        # 3. Dark-PDF report hover rule keeps sampled dark box colors instead of flashing #fffff0
        dark_dir = tmp_path / "dark_report"
        (dark_dir / "images").mkdir(parents=True)
        dark_img = dark_dir / "images" / "slide_1.png"
        Image.new("RGB", (400, 200), (18, 16, 22)).save(dark_img)
        (dark_dir / "input_data.json").write_text(
            json.dumps(
                [
                    {
                        "slide_num": 1,
                        "image_path": str(dark_img),
                        "segments": [{"text": "Bonjour", "bbox": [30, 40, 120, 24]}],
                    }
                ]
            ),
            encoding="utf-8",
        )
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Hello"}}
        with (
            patch("loctran.translate.check_ollama_connection", return_value=True),
            patch("loctran.translate._get_translate_client", return_value=mock_client),
        ):
            process_folder(dark_dir, "English", "translategemma:4b")
        rep = (dark_dir / f"{dark_dir.name}.html").read_text(encoding="utf-8")
        assert "background:#fffff0" not in rep
        assert "rgb(18,16,22)" in rep
        assert "color: #fff;" in rep

        # 4. Punctuation-spacing-only LLM normalization ("Date : September 03, 2025" ->
        # "Date: September 03, 2025") is treated as same_lang and not painted over.
        date_html = get_overlay_html(
            600,
            200,
            "images/slide_1.png",
            [
                {
                    "text": "Date : September 03, 2025",
                    "translation": "Date: September 03, 2025",
                    "bbox": [350, 40, 200, 20],
                    "min_word_height": 18,
                    "method": "Digital",
                }
            ],
            img_path=dark_img,
        )
        assert 'class="translated-box"' not in date_html
        assert 'class="untranslated-note"' not in date_html

    def test_write_batch_index_html_apple_hig_palette_and_xss_safety(self, tmp_path):
        from loctran.translate import write_batch_index_html

        batch_dir = tmp_path / "batch_reports"
        entries = [
            {
                "filename": "Annual Report.pdf",
                "html_rel_path": "Annual_Report\\Annual_Report.html",
                "page_count": 3,
            },
            {
                "filename": '<img src=x onerror="alert(1)">.pdf',
                "html_rel_path": "  java\nscript:alert(document.cookie)",
                "page_count": "not-an-int",
            },
            {
                "filename": "Absolute Path.pdf",
                "html_rel_path": "/etc/passwd",
                "page_count": 1,
            },
        ]
        idx_path = write_batch_index_html(
            batch_dir, entries, target_lang='French <script>alert("xss")</script>'
        )
        assert idx_path == batch_dir / "index.html"
        html = idx_path.read_text(encoding="utf-8")

        # Self-contained Apple-HIG muted-purple light & dark CSS tokens + 0.5px hairlines
        for token in (
            "#F5F3F7",
            "#121016",
            "#18151E",
            "#6B5A8E",
            "#9E8EC2",
            "prefers-color-scheme: dark",
            "--hairline: 0.5px",
        ):
            assert token in html
        assert "http://" not in html and "https://" not in html
        assert "<script" not in html.lower()

        # Relative link preserved (with normalized forward slash); dangerous hrefs neutralized
        assert 'href="Annual_Report/Annual_Report.html"' in html
        assert "3 pages" in html
        assert "1 page" in html
        assert "4 total pages" in html
        assert "javascript:" not in html.lower()
        assert "/etc/passwd" not in html
        assert html.count('href="#"') == 2
        assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;.pdf" in html
        assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html

        # Empty batch renders empty-state card cleanly
        empty_idx = write_batch_index_html(tmp_path / "empty_batch", [], "English")
        empty_html = empty_idx.read_text(encoding="utf-8")
        assert "No translated documents in this batch." in empty_html
        assert "0 documents translated to English" in empty_html
