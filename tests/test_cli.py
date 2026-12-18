"""Tests for loctran.cli — CLI commands and helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner


class TestWaitForServer:
    def test_returns_true_when_healthy(self):
        from loctran.cli import _wait_for_server

        with patch("loctran.cli.urllib.request.urlopen"):
            assert _wait_for_server("http://localhost:8000", retries=1) is True

    def test_returns_false_after_retries(self):
        import urllib.error

        from loctran.cli import _wait_for_server

        with patch(
            "loctran.cli.urllib.request.urlopen",
            side_effect=urllib.error.URLError("down"),
        ):
            assert (
                _wait_for_server("http://localhost:8000", retries=2, delay=0.01)
                is False
            )


class TestRunTranslate:
    def test_returns_0_on_success(self, tmp_path):
        from loctran.cli import _run_translate

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        doc_dir = tmp_path / "outputs" / "doc"
        doc_dir.mkdir(parents=True)

        with (
            patch("loctran.cli.process_file", return_value=doc_dir),
            patch("loctran.cli.process_folder"),
        ):
            code = _run_translate(
                str(src),
                "French",
                "qwen2.5:7b",
                "glm-ocr:latest",
                None,
                5,
                False,
                False,
                False,
            )
        assert code == 0

    def test_returns_1_on_extraction_failure(self, tmp_path):
        from loctran.cli import _run_translate

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")

        with patch("loctran.cli.process_file", return_value=None):
            code = _run_translate(
                str(src),
                "French",
                "qwen2.5:7b",
                "glm-ocr:latest",
                None,
                5,
                False,
                False,
                False,
            )
        assert code == 1

    def test_extract_only_skips_translation(self, tmp_path):
        from loctran.cli import _run_translate

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        doc_dir = tmp_path / "outputs" / "doc"
        doc_dir.mkdir(parents=True)

        with (
            patch("loctran.cli.process_file", return_value=doc_dir),
            patch("loctran.cli.process_folder") as mock_pf,
        ):
            code = _run_translate(
                str(src),
                "French",
                "qwen2.5:7b",
                "glm-ocr:latest",
                None,
                5,
                True,
                False,
                False,
            )
        assert code == 0
        mock_pf.assert_not_called()

    def test_custom_output_dir(self, tmp_path):
        from loctran.cli import _run_translate

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        out = tmp_path / "custom_output"
        out.mkdir()
        doc_dir = out / "doc"
        doc_dir.mkdir()

        with (
            patch("loctran.cli.process_file", return_value=doc_dir) as mock_pf,
            patch("loctran.cli.process_folder"),
        ):
            _run_translate(
                str(src),
                "French",
                "qwen2.5:7b",
                "glm-ocr:latest",
                str(out),
                5,
                False,
                False,
                False,
            )
        positional_args = mock_pf.call_args[0]
        assert Path(positional_args[1]) == out.resolve()


class TestCliEntry:
    def test_doctor_command(self):
        runner = CliRunner()
        with patch("loctran.cli.run_doctor", return_value=0):
            result = runner.invoke(
                __import__("loctran.cli", fromlist=["cli_entry"]).cli_entry,
                ["doctor"],
            )
        assert result.exit_code == 0

    def test_translate_command_success(self, tmp_path):
        from loctran.cli import cli_entry

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        doc_dir = tmp_path / "out"
        doc_dir.mkdir()

        runner = CliRunner()
        with (
            patch("loctran.cli.process_file", return_value=doc_dir),
            patch("loctran.cli.process_folder"),
        ):
            result = runner.invoke(cli_entry, ["translate", str(src), "--extract-only"])
        assert result.exit_code == 0

    def test_translate_command_failure(self, tmp_path):
        from loctran.cli import cli_entry

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")

        runner = CliRunner()
        with patch("loctran.cli.process_file", return_value=None):
            result = runner.invoke(cli_entry, ["translate", str(src)])
        assert result.exit_code == 1

    def test_translate_directory_multi_file_mode(self, tmp_path):
        from loctran.cli import cli_entry

        folder = tmp_path / "batch_docs"
        folder.mkdir()
        (folder / "b_img.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (folder / "a_doc.pdf").write_bytes(b"%PDF-1.4")
        (folder / "c_note.txt").write_text("Hello world", encoding="utf-8")
        (folder / "ignored.docx").write_bytes(b"PK")

        out_root = tmp_path / "batch_out"
        processed_inputs: list[str] = []

        def fake_process_file(target, output_dir, **kwargs):
            processed_inputs.append(Path(target).name)
            d = Path(output_dir) / Path(target).stem
            d.mkdir(parents=True, exist_ok=True)
            return d

        runner = CliRunner()
        with (
            patch("loctran.cli.process_file", side_effect=fake_process_file),
            patch("loctran.cli.process_folder") as mock_folder,
        ):
            result = runner.invoke(
                cli_entry,
                ["translate", str(folder), "--output", str(out_root)],
            )

        assert result.exit_code == 0
        assert processed_inputs == ["a_doc.pdf", "b_img.png", "c_note.txt"]
        assert mock_folder.call_count == 3

    def test_translate_directory_partial_failure_exits_1(self, tmp_path):
        from loctran.cli import cli_entry

        folder = tmp_path / "partial_docs"
        folder.mkdir()
        (folder / "a.pdf").write_bytes(b"%PDF-1.4")
        (folder / "b.pdf").write_bytes(b"%PDF-1.4")

        doc_dir = tmp_path / "ok_out"
        doc_dir.mkdir()

        runner = CliRunner()
        with (
            patch("loctran.cli.process_file", side_effect=[None, doc_dir]),
            patch("loctran.cli.process_folder") as mock_folder,
        ):
            result = runner.invoke(cli_entry, ["translate", str(folder)])

        assert result.exit_code == 1
        assert mock_folder.call_count == 1

    def test_translate_empty_directory_exits_1(self, tmp_path):
        from loctran.cli import cli_entry

        empty_dir = tmp_path / "empty_docs"
        empty_dir.mkdir()
        (empty_dir / "readme.unsupported").write_text("noop", encoding="utf-8")

        runner = CliRunner()
        with (
            patch("loctran.cli.process_file") as mock_pf,
            patch("loctran.cli.process_folder") as mock_folder,
        ):
            result = runner.invoke(cli_entry, ["translate", str(empty_dir)])

        assert result.exit_code == 1
        mock_pf.assert_not_called()
        mock_folder.assert_not_called()

    def test_translate_forwards_source_lang_and_ocr_model_flags(self, tmp_path):
        from loctran.cli import cli_entry

        src = tmp_path / "doc.pdf"
        src.write_bytes(b"%PDF-1.4")
        doc_dir = tmp_path / "out_doc"
        doc_dir.mkdir()

        runner = CliRunner()
        with (
            patch("loctran.cli.process_file", return_value=doc_dir) as mock_pf,
            patch("loctran.cli.process_folder"),
        ):
            result = runner.invoke(
                cli_entry,
                [
                    "translate",
                    str(src),
                    "--source-lang",
                    "ja",
                    "--ocr-model",
                    "minicpm-v:latest",
                    "--use-ai-ocr",
                ],
            )

        assert result.exit_code == 0
        mock_pf.assert_called_once()
        _, kwargs = mock_pf.call_args
        assert kwargs["source_lang"] == "ja"
        assert kwargs["vision_model"] == "minicpm-v:latest"
        assert kwargs["use_ai_ocr"] is True

    def test_lazy_resolvers_return_real_callables_when_unpatched(self):
        import loctran.cli as cli_mod

        assert callable(cli_mod._resolve_write_defaults())
        assert callable(cli_mod._resolve_load_settings())
        assert callable(cli_mod._resolve_process_file())
        assert callable(cli_mod._resolve_process_folder())
        assert callable(cli_mod._resolve_run_doctor())
