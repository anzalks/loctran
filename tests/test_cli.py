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
        assert callable(cli_mod._resolve_process_files_merged())
        assert callable(cli_mod._resolve_process_folder())
        assert callable(cli_mod._resolve_run_doctor())
        assert callable(cli_mod._resolve_compress_file())
        assert callable(cli_mod._resolve_batch_compress_files())
        assert callable(cli_mod._resolve_merge_and_compress_files())

    def test_translate_multi_file_paths_separate_and_merge_modes(self, tmp_path):
        from loctran.cli import _run_translate, cli_entry

        f1 = tmp_path / "one.pdf"
        f2 = tmp_path / "two.png"
        f1.write_bytes(b"%PDF-1.4")
        f2.write_bytes(b"\x89PNG\r\n\x1a\n")
        out_dir = tmp_path / "out_multi"

        # Empty input sequence returns 1
        assert (
            _run_translate(
                [],
                "French",
                "translategemma:4b",
                "glm-ocr:latest",
                None,
                5,
                False,
                False,
                False,
            )
            == 1
        )

        # 1. Multi-file separate CLI invocation (default --merge off)
        seen_separate: list[str] = []

        def _fake_pf(target, out_base, **_kw):
            seen_separate.append(Path(target).name)
            d = Path(out_base) / Path(target).stem
            d.mkdir(parents=True, exist_ok=True)
            return d

        runner = CliRunner()
        with (
            patch("loctran.cli.process_file", side_effect=_fake_pf),
            patch("loctran.cli.process_folder") as mock_pfold,
        ):
            res_sep = runner.invoke(
                cli_entry,
                ["translate", str(f1), str(f2), "--output", str(out_dir)],
            )
        assert res_sep.exit_code == 0
        assert seen_separate == ["one.pdf", "two.png"]
        assert mock_pfold.call_count == 2

        # 2. Multi-file --merge CLI invocation
        merged_doc_dir = out_dir / "one_merged"
        merged_doc_dir.mkdir(parents=True, exist_ok=True)
        with (
            patch(
                "loctran.cli.process_files_merged", return_value=merged_doc_dir
            ) as mock_pfm,
            patch("loctran.cli.process_folder") as mock_pfold_m,
        ):
            res_merge = runner.invoke(
                cli_entry,
                [
                    "translate",
                    str(f1),
                    str(f2),
                    "--merge",
                    "--output",
                    str(out_dir),
                ],
            )
        assert res_merge.exit_code == 0
        mock_pfm.assert_called_once()
        passed_targets = mock_pfm.call_args[0][0]
        assert [Path(p).name for p in passed_targets] == ["one.pdf", "two.png"]
        mock_pfold_m.assert_called_once()

        # 3. --merge failure exits 1
        with patch("loctran.cli.process_files_merged", return_value=None):
            res_mfail = runner.invoke(
                cli_entry, ["translate", str(f1), str(f2), "--merge"]
            )
        assert res_mfail.exit_code == 1

    def test_convert_command_single_batch_merge_and_error_paths(self, tmp_path):
        import zipfile
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.cli import _run_convert, cli_entry

        img1 = tmp_path / "page1.jpg"
        img2 = tmp_path / "page2.png"
        PILImage.new("RGB", (90, 120), (100, 150, 200)).save(str(img1), "JPEG")
        PILImage.new("RGB", (110, 140), (200, 140, 90)).save(str(img2), "PNG")

        runner = CliRunner()

        # 1. Single file convert -> PDF
        out_single = tmp_path / "conv_single"
        r1 = runner.invoke(
            cli_entry,
            [
                "convert",
                str(img1),
                "--size",
                "500KB",
                "--format",
                "pdf",
                "--output",
                str(out_single),
            ],
        )
        assert r1.exit_code == 0
        assert (out_single / "page1_compressed.pdf").read_bytes()[:4] == b"%PDF"

        # 2. Multi-file separate convert -> batch ZIP + unpacked files
        out_sep = tmp_path / "conv_sep"
        r2 = runner.invoke(
            cli_entry,
            [
                "convert",
                str(img1),
                str(img2),
                "--size",
                "500KB",
                "--format",
                "pdf",
                "--output",
                str(out_sep),
            ],
        )
        assert r2.exit_code == 0
        batch_zip = out_sep / "page1_converted_batch.zip"
        assert batch_zip.is_file()
        with zipfile.ZipFile(batch_zip, "r") as zf:
            assert set(zf.namelist()) == {
                "page1_compressed.pdf",
                "page2_compressed.pdf",
            }

        # 3. Multi-file --merge convert -> single merged 2-page PDF
        out_merge = tmp_path / "conv_merge"
        r3 = runner.invoke(
            cli_entry,
            [
                "convert",
                str(img1),
                str(img2),
                "--merge",
                "--size",
                "1MB",
                "--format",
                "pdf",
                "--output",
                str(out_merge),
            ],
        )
        assert r3.exit_code == 0
        merged_pdf = out_merge / "page1_merged.pdf"
        assert merged_pdf.is_file()
        doc = pdfium.PdfDocument(str(merged_pdf))
        try:
            assert len(doc) == 2
        finally:
            doc.close()

        # 4. Directory input + error branches (empty dir, .txt, bad size, unsupported ext)
        folder = tmp_path / "img_folder"
        folder.mkdir()
        PILImage.new("RGB", (50, 50), "white").save(str(folder / "only.png"), "PNG")
        r_dir = runner.invoke(cli_entry, ["convert", str(folder)])
        assert r_dir.exit_code == 0
        assert (folder / "outputs" / "only_compressed.pdf").is_file()

        empty_dir = tmp_path / "empty_conv"
        empty_dir.mkdir()
        assert runner.invoke(cli_entry, ["convert", str(empty_dir)]).exit_code == 1

        txt_file = tmp_path / "note.txt"
        txt_file.write_text("text", encoding="utf-8")
        assert runner.invoke(cli_entry, ["convert", str(txt_file)]).exit_code == 1
        assert (
            runner.invoke(
                cli_entry, ["convert", str(img1), "--size", "not_a_size"]
            ).exit_code
            == 1
        )

        bad_doc = tmp_path / "bad.docx"
        bad_doc.write_bytes(b"PK")
        assert _run_convert([], "1MB", "pdf") == 1
        assert _run_convert(str(bad_doc), "1MB", "pdf") == 1

    def test_cli_name_option_series_defaults_and_non_overwriting(self, tmp_path):
        from PIL import Image as PILImage

        from loctran.cli import (
            _clean_custom_output_stem,
            _suggest_output_stem,
            cli_entry,
        )

        assert _suggest_output_stem(["invoice_01.pdf", "invoice_02.pdf"]) == "invoice"
        assert _suggest_output_stem(["alpha.pdf", "bravo.pdf"]) == "alpha"
        assert _clean_custom_output_stem("Report.pdf") == "Report"
        assert _clean_custom_output_stem("Batch/index.html") == "Batch"

        s1 = tmp_path / "scan_01.jpg"
        s2 = tmp_path / "scan_02.jpg"
        PILImage.new("RGB", (80, 100), (130, 160, 190)).save(str(s1), "JPEG")
        PILImage.new("RGB", (80, 100), (150, 130, 180)).save(str(s2), "JPEG")
        out_conv = tmp_path / "named_conv"

        runner = CliRunner()

        # 1. convert single with -n + _2 collision increment
        for expected in ("Handout.pdf", "Handout_2.pdf"):
            r_sc = runner.invoke(
                cli_entry,
                ["convert", str(s1), "--output", str(out_conv), "-n", "Handout.pdf"],
            )
            assert r_sc.exit_code == 0
            assert (out_conv / expected).is_file()

        # 2. convert multi-file separate: numbered series default & --name custom zip + _2
        r_ser = runner.invoke(
            cli_entry, ["convert", str(s1), str(s2), "--output", str(out_conv)]
        )
        assert r_ser.exit_code == 0
        assert (out_conv / "scan_converted_batch.zip").is_file()

        for expected_zip in ("ScansArchive.zip", "ScansArchive_2.zip"):
            r_cz = runner.invoke(
                cli_entry,
                [
                    "convert",
                    str(s1),
                    str(s2),
                    "--output",
                    str(out_conv),
                    "--name",
                    "ScansArchive.zip",
                ],
            )
            assert r_cz.exit_code == 0
            assert (out_conv / expected_zip).is_file()

        # 3. convert --merge with -n + _2 collision increment
        for expected_m in ("CombinedScans.pdf", "CombinedScans_2.pdf"):
            r_cm = runner.invoke(
                cli_entry,
                [
                    "convert",
                    str(s1),
                    str(s2),
                    "--merge",
                    "--output",
                    str(out_conv),
                    "-n",
                    "CombinedScans.pdf",
                ],
            )
            assert r_cm.exit_code == 0
            assert (out_conv / expected_m).is_file()

        # 4. translate --name across single, separate batch, and --merge
        t1 = tmp_path / "chap_01.txt"
        t2 = tmp_path / "chap_02.txt"
        t1.write_text("Chapter one.", encoding="utf-8")
        t2.write_text("Chapter two.", encoding="utf-8")
        out_tr = tmp_path / "named_tr"

        with patch("loctran.cli.process_folder"):
            r_ts = runner.invoke(
                cli_entry,
                [
                    "translate",
                    str(t1),
                    "--extract-only",
                    "--output",
                    str(out_tr),
                    "-n",
                    "SingleBrief.html",
                ],
            )
            assert r_ts.exit_code == 0
            assert (out_tr / "SingleBrief" / "input_data.json").is_file()

            for expected_b in ("BookBatch", "BookBatch_2"):
                r_tb = runner.invoke(
                    cli_entry,
                    [
                        "translate",
                        str(t1),
                        str(t2),
                        "--extract-only",
                        "--output",
                        str(out_tr),
                        "--name",
                        "BookBatch",
                    ],
                )
                assert r_tb.exit_code == 0
                assert (out_tr / expected_b / "chap_01" / "input_data.json").is_file()

            r_tm_ser = runner.invoke(
                cli_entry,
                [
                    "translate",
                    str(t1),
                    str(t2),
                    "--merge",
                    "--extract-only",
                    "--output",
                    str(out_tr),
                ],
            )
            assert r_tm_ser.exit_code == 0
            assert (out_tr / "chap_merged" / "input_data.json").is_file()

            for expected_m_tr in ("FullBook", "FullBook_2"):
                r_tm_c = runner.invoke(
                    cli_entry,
                    [
                        "translate",
                        str(t1),
                        str(t2),
                        "--merge",
                        "--extract-only",
                        "--output",
                        str(out_tr),
                        "-n",
                        "FullBook.html",
                    ],
                )
                assert r_tm_c.exit_code == 0
                assert (out_tr / expected_m_tr / "input_data.json").is_file()

    def test_cli_convert_omits_nonpositive_reduction_and_shows_positive_reduction(
        self, tmp_path
    ):
        from unittest.mock import patch

        import pypdfium2 as pdfium
        from click.testing import CliRunner
        from PIL import Image as PILImage

        from loctran.cli import cli_entry

        runner = CliRunner()
        out_dir = tmp_path / "cli_conv_out"

        # 1. Tiny JPEG -> PDF where compressed_size > original_size: omits "(... reduction)"
        tiny_jpg = tmp_path / "tiny_input.jpg"
        tiny_im = PILImage.new("RGB", (16, 16), (90, 120, 150))
        try:
            tiny_im.save(str(tiny_jpg), "JPEG", quality=60)
        finally:
            tiny_im.close()

        r_larger = runner.invoke(
            cli_entry,
            [
                "convert",
                str(tiny_jpg),
                "--format",
                "pdf",
                "--size",
                "1MB",
                "--output",
                str(out_dir),
            ],
        )
        assert r_larger.exit_code == 0, r_larger.output
        assert "Conversion complete:" in r_larger.output
        assert "reduction" not in r_larger.output
        assert "(-" not in r_larger.output

        # 2. Equal compressed_size == original_size: omits "(... reduction)"
        eq_stub = lambda src, dst, _sz: {  # noqa: E731
            "output_path": dst,
            "original_size": 40_960,
            "compressed_size": 40_960,
        }
        with patch("loctran.cli._resolve_compress_file", return_value=eq_stub):
            r_equal = runner.invoke(
                cli_entry,
                [
                    "convert",
                    str(tiny_jpg),
                    "--format",
                    "jpg",
                    "--size",
                    "10KB",
                    "--output",
                    str(out_dir),
                ],
            )
        assert r_equal.exit_code == 0, r_equal.output
        assert "Conversion complete:" in r_equal.output
        assert "reduction" not in r_equal.output

        # 3. Bloated PDF -> compressed PDF where compressed_size < original_size: includes positive "(XX.X% reduction)"
        bloated_pdf = tmp_path / "bloated_input.pdf"
        pdoc = pdfium.PdfDocument.new()
        try:
            pdoc.new_page(200, 200)
            pdoc.save(str(bloated_pdf))
        finally:
            pdoc.close()
        with open(bloated_pdf, "ab") as bf:
            bf.write(b"\n%" + (b"0" * 40_000))

        r_smaller = runner.invoke(
            cli_entry,
            [
                "convert",
                str(bloated_pdf),
                "--format",
                "pdf",
                "--size",
                "10KB",
                "--output",
                str(out_dir),
            ],
        )
        assert r_smaller.exit_code == 0, r_smaller.output
        assert "% reduction)" in r_smaller.output
        assert "(-" not in r_smaller.output
