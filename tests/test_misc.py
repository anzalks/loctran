# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for loctran.cli, loctran.diagnostics, and loctran.server.store."""

from __future__ import annotations

import os
import sys
import time
from unittest.mock import MagicMock, patch

from click.testing import CliRunner

# ---------------------------------------------------------------------------
# CLI tests
# ---------------------------------------------------------------------------


class TestCli:
    def test_bare_loctran_invokes_serve(self, monkeypatch):
        started = []

        class _FakeThread:
            def __init__(self, target=None, **_kwargs):
                self._target = target

            def start(self):
                started.append(True)
                if self._target:
                    self._target()

            def is_alive(self):
                return False

            def join(self, timeout=None):
                return None

        monkeypatch.setattr("loctran.cli.threading.Thread", _FakeThread)
        monkeypatch.setattr("loctran.cli._wait_for_server", lambda *_a, **_kw: True)
        monkeypatch.setattr("loctran.cli.webbrowser.open", lambda *_a, **_kw: None)

        from loctran.server import server as server_mod

        monkeypatch.setattr(server_mod, "install_signal_handlers", lambda: None)

        fake_server = MagicMock()
        fake_server.run = lambda: None
        monkeypatch.setattr(server_mod, "build_server", lambda *a, **kw: fake_server)

        from loctran.cli import cli_entry

        runner = CliRunner()
        result = runner.invoke(cli_entry, [])

        assert started
        assert os.getenv("LOCTRAN_DESKTOP_MODE") == "1"
        assert result.exit_code == 0

    def test_serve_no_browser_flag(self, monkeypatch):
        opened = []

        class _FakeThread:
            def __init__(self, target=None, **_kwargs):
                self._target = target

            def start(self):
                if self._target:
                    self._target()

            def is_alive(self):
                return False

            def join(self, timeout=None):
                return None

        monkeypatch.setattr("loctran.cli.threading.Thread", _FakeThread)
        monkeypatch.setattr("loctran.cli._wait_for_server", lambda *_a, **_kw: True)
        monkeypatch.setattr(
            "loctran.cli.webbrowser.open", lambda url: opened.append(url)
        )

        from loctran.server import server as server_mod

        monkeypatch.setattr(server_mod, "install_signal_handlers", lambda: None)
        fake_server = MagicMock()
        fake_server.run = lambda: None
        monkeypatch.setattr(server_mod, "build_server", lambda *a, **kw: fake_server)

        from loctran.cli import cli_entry

        runner = CliRunner()
        result = runner.invoke(cli_entry, ["serve", "--no-browser"])

        assert result.exit_code == 0
        assert not opened

    def test_serve_uses_config_port_for_browser(self, monkeypatch):
        opened = []

        class _FakeThread:
            def __init__(self, target=None, **_kwargs):
                self._target = target

            def start(self):
                if self._target:
                    self._target()

            def is_alive(self):
                return False

            def join(self, timeout=None):
                return None

        monkeypatch.setattr("loctran.cli.threading.Thread", _FakeThread)
        monkeypatch.setattr("loctran.cli._wait_for_server", lambda *_a, **_kw: True)
        monkeypatch.setattr(
            "loctran.cli.webbrowser.open", lambda url: opened.append(url)
        )

        from loctran.server import server as server_mod

        monkeypatch.setattr(server_mod, "install_signal_handlers", lambda: None)
        fake_server = MagicMock()
        fake_server.run = lambda: None
        monkeypatch.setattr(server_mod, "build_server", lambda *a, **kw: fake_server)

        from loctran.cli import cli_entry

        with patch(
            "loctran.cli.load_settings",
            return_value=MagicMock(port=8765, auto_open_browser=True),
        ):
            runner = CliRunner()
            result = runner.invoke(cli_entry, ["serve"])

        assert result.exit_code == 0
        assert opened == ["http://127.0.0.1:8765"]

    def test_extract_only_skips_translation(self, tmp_path):
        fake_pdf = tmp_path / "doc.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4")

        process_folder_mock = MagicMock()
        from loctran.cli import cli_entry

        with (
            patch("loctran.cli.process_file", return_value=tmp_path / "out"),
            patch("loctran.cli.process_folder", process_folder_mock),
        ):
            runner = CliRunner()
            result = runner.invoke(
                cli_entry,
                ["translate", str(fake_pdf), "--extract-only"],
            )

        assert result.exit_code == 0
        process_folder_mock.assert_not_called()

    def test_batch_size_flag_forwarded(self, tmp_path):
        fake_pdf = tmp_path / "doc.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4")
        process_folder_mock = MagicMock()
        from loctran.cli import cli_entry

        with (
            patch("loctran.cli.process_file", return_value=tmp_path / "out"),
            patch("loctran.cli.process_folder", process_folder_mock),
        ):
            runner = CliRunner()
            result = runner.invoke(
                cli_entry,
                ["translate", str(fake_pdf), "--batch-size", "2"],
            )

        assert result.exit_code == 0
        process_folder_mock.assert_called_once()
        _, kwargs = process_folder_mock.call_args
        assert kwargs.get("batch_size") == 2

    def test_output_flag_uses_custom_dir(self, tmp_path):
        fake_pdf = tmp_path / "doc.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4")
        custom_out = tmp_path / "custom_out"
        custom_out.mkdir()
        process_folder_mock = MagicMock()
        from loctran.cli import cli_entry

        with (
            patch("loctran.cli.process_file", return_value=custom_out / "doc"),
            patch("loctran.cli.process_folder", process_folder_mock),
        ):
            runner = CliRunner()
            result = runner.invoke(
                cli_entry,
                ["translate", str(fake_pdf), "--output", str(custom_out)],
            )

        assert result.exit_code == 0
        process_folder_mock.assert_called_once()

    def test_config_default_model_used_for_translate(self, tmp_path):
        fake_pdf = tmp_path / "doc.pdf"
        fake_pdf.write_bytes(b"%PDF-1.4")
        process_folder_mock = MagicMock()
        from loctran.cli import cli_entry

        with (
            patch(
                "loctran.cli.load_settings",
                return_value=MagicMock(
                    default_model="custom:model",
                    default_lang="Spanish",
                    batch_size=5,
                    port=8000,
                    auto_open_browser=True,
                ),
            ),
            patch("loctran.cli.process_file", return_value=tmp_path / "out"),
            patch("loctran.cli.process_folder", process_folder_mock),
        ):
            runner = CliRunner()
            result = runner.invoke(cli_entry, ["translate", str(fake_pdf)])

        assert result.exit_code == 0
        _, kwargs = process_folder_mock.call_args
        assert kwargs.get("batch_size") == 5
        assert process_folder_mock.call_args.args[1] == "Spanish"
        assert process_folder_mock.call_args.args[2] == "custom:model"


# ---------------------------------------------------------------------------
# Diagnostics tests
# ---------------------------------------------------------------------------


class TestDiagnosticsProbes:
    def test_check_tesseract_returns_tuple(self):
        from loctran.diagnostics import _check_tesseract

        ok, detail = _check_tesseract()
        assert isinstance(ok, bool)
        assert isinstance(detail, str)

    def test_check_ollama_returns_tuple(self):
        from loctran.diagnostics import _check_ollama

        ok, detail = _check_ollama()
        assert isinstance(ok, bool)
        assert isinstance(detail, str)

    def test_check_model_no_ollama(self):
        from loctran.diagnostics import _check_model

        with patch("loctran.diagnostics.socket.create_connection", side_effect=OSError):
            ok, detail = _check_model("qwen2.5:7b")
        assert isinstance(ok, bool)

    def test_run_doctor_returns_int(self):
        from loctran.diagnostics import run_doctor

        # Just ensure it runs without crashing and returns an int exit code
        with (
            patch("loctran.diagnostics._check_tesseract", return_value=(True, "5.0")),
            patch(
                "loctran.diagnostics._check_ollama",
                return_value=(True, "0.3 (running)"),
            ),
            patch(
                "loctran.diagnostics._check_model",
                return_value=(True, "pulled (4.0 GB)"),
            ),
        ):
            result = run_doctor()
        assert result in (0, 1)

    def test_os_install_hints_not_empty(self):
        from loctran.diagnostics import _os_install_hints

        hints = _os_install_hints()
        assert len(hints) >= 1
        assert all(isinstance(h, str) for h in hints)

    def test_os_install_hints_linux(self):
        import platform

        from loctran.diagnostics import _os_install_hints

        with patch.object(platform, "system", return_value="Linux"):
            hints = _os_install_hints()
        assert any("tesseract" in h.lower() for h in hints)

    def test_os_install_hints_windows(self):
        import platform

        from loctran.diagnostics import _os_install_hints

        with patch.object(platform, "system", return_value="Windows"):
            hints = _os_install_hints()
        assert any("ollama" in h.lower() for h in hints)

    def test_os_install_hints_unknown(self):
        import platform

        from loctran.diagnostics import _os_install_hints

        with patch.object(platform, "system", return_value="SomeOS"):
            hints = _os_install_hints()
        assert len(hints) >= 1

    def test_check_tesseract_found_via_shutil(self):
        """When shutil.which finds tesseract, returns (True, detail)."""

        from loctran.diagnostics import _check_tesseract

        with (
            patch(
                "loctran.diagnostics.shutil.which", return_value="/usr/bin/tesseract"
            ),
            patch(
                "loctran.diagnostics.subprocess.check_output",
                side_effect=[
                    "tesseract 5.3.0\n",
                    "List of available tessdata languages:\neng\nfra\n",
                ],
            ),
        ):
            ok, detail = _check_tesseract()
        assert ok is True
        assert "5.3.0" in detail

    def test_check_tesseract_subprocess_error(self):
        """If subprocess fails, still returns (True, 'installed')."""
        from loctran.diagnostics import _check_tesseract

        with (
            patch(
                "loctran.diagnostics.shutil.which", return_value="/usr/bin/tesseract"
            ),
            patch(
                "loctran.diagnostics.subprocess.check_output",
                side_effect=OSError("boom"),
            ),
        ):
            ok, detail = _check_tesseract()
        assert ok is True
        assert detail == "installed"

    def test_check_tesseract_not_found(self):
        """When tesseract is nowhere, returns (False, '')."""

        from loctran.diagnostics import _check_tesseract

        with (
            patch("loctran.diagnostics.shutil.which", return_value=None),
            patch("loctran.diagnostics.os.path.exists", return_value=False),
        ):
            ok, detail = _check_tesseract()
        assert ok is False

    def test_check_ollama_running(self):
        """When socket connects and subprocess gives version, returns (True, detail)."""

        from loctran.diagnostics import _check_ollama

        mock_socket = MagicMock()
        mock_socket.__enter__ = MagicMock(return_value=mock_socket)
        mock_socket.__exit__ = MagicMock(return_value=False)
        with (
            patch(
                "loctran.diagnostics.socket.create_connection", return_value=mock_socket
            ),
            patch(
                "loctran.diagnostics.subprocess.check_output",
                return_value="ollama version 0.3.12\n",
            ),
        ):
            ok, detail = _check_ollama()
        assert ok is True
        assert "running" in detail.lower()

    def test_check_ollama_subprocess_fails(self):
        """Socket connects but subprocess fails — still returns running."""

        from loctran.diagnostics import _check_ollama

        mock_socket = MagicMock()
        mock_socket.__enter__ = MagicMock(return_value=mock_socket)
        mock_socket.__exit__ = MagicMock(return_value=False)
        with (
            patch(
                "loctran.diagnostics.socket.create_connection", return_value=mock_socket
            ),
            patch(
                "loctran.diagnostics.subprocess.check_output",
                side_effect=OSError("no ollama"),
            ),
        ):
            ok, detail = _check_ollama()
        assert ok is True

    def test_check_model_found(self):
        """When ollama.list returns matching model, returns (True, detail)."""
        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {
            "models": [{"model": "qwen2.5:7b", "size": 4 * 1024**3}]
        }
        with patch("loctran.diagnostics.socket.create_connection"):
            with patch.dict("sys.modules", {"ollama": mock_ollama}):
                from loctran.diagnostics import _check_model

                ok, detail = _check_model("qwen2.5:7b")
        assert ok is True
        assert "pulled" in detail

    def test_check_model_not_found(self):
        """When model not in list, returns (False, detail)."""
        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {"models": []}
        with patch.dict("sys.modules", {"ollama": mock_ollama}):
            from loctran.diagnostics import _check_model

            ok, detail = _check_model("qwen2.5:7b")
        assert ok is False

    def test_resolve_ollama_endpoint_variants(self, monkeypatch):
        """_resolve_ollama_endpoint handles unset, http, https, and bare host:port."""
        from loctran.diagnostics import _resolve_ollama_endpoint

        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        assert _resolve_ollama_endpoint() == ("127.0.0.1", 11434)

        monkeypatch.setenv("OLLAMA_HOST", "http://host.docker.internal:11434")
        assert _resolve_ollama_endpoint() == ("host.docker.internal", 11434)

        monkeypatch.setenv("OLLAMA_HOST", "https://remote:8443")
        assert _resolve_ollama_endpoint() == ("remote", 8443)

        monkeypatch.setenv("OLLAMA_HOST", "https://remote")
        assert _resolve_ollama_endpoint() == ("remote", 443)

        monkeypatch.setenv("OLLAMA_HOST", "10.0.0.5:11434")
        assert _resolve_ollama_endpoint() == ("10.0.0.5", 11434)

        monkeypatch.setenv("OLLAMA_HOST", "10.0.0.5")
        assert _resolve_ollama_endpoint() == ("10.0.0.5", 11434)

    def test_check_ollama_with_remote_ollama_host(self, monkeypatch):
        """_check_ollama reports remote host:port details when OLLAMA_HOST is set."""
        from loctran.diagnostics import _check_ollama

        monkeypatch.setenv("OLLAMA_HOST", "http://host.docker.internal:11434")

        with patch("loctran.diagnostics.socket.create_connection", side_effect=OSError):
            ok, detail = _check_ollama()
        assert ok is False
        assert "host.docker.internal:11434" in detail

        mock_socket = MagicMock()
        mock_socket.__enter__ = MagicMock(return_value=mock_socket)
        mock_socket.__exit__ = MagicMock(return_value=False)
        with (
            patch(
                "loctran.diagnostics.socket.create_connection",
                return_value=mock_socket,
            ) as mock_conn,
            patch(
                "loctran.diagnostics.subprocess.check_output",
                side_effect=FileNotFoundError("no local binary"),
            ),
        ):
            ok, detail = _check_ollama()
        mock_conn.assert_called_once_with(("host.docker.internal", 11434), timeout=1.0)
        assert ok is True
        assert "host.docker.internal:11434" in detail

    def test_check_model_distinguishes_tags_and_matches_latest(self):
        """_check_model distinguishes :4b vs :12b while matching bare name to :latest."""
        from types import SimpleNamespace

        from loctran.diagnostics import _check_model

        mock_ollama = MagicMock()
        mock_ollama.list.return_value = {
            "models": [
                {"model": "translategemma:12b", "size": 8 * 1024**3},
                {"model": "glm-ocr:latest", "size": 2 * 1024**3},
            ]
        }
        with patch.dict("sys.modules", {"ollama": mock_ollama}):
            ok_4b, _ = _check_model("translategemma:4b")
            ok_12b, _ = _check_model("translategemma:12b")
            ok_glm_bare, _ = _check_model("glm-ocr")
            ok_glm_latest, _ = _check_model("glm-ocr:latest")

        assert ok_4b is False
        assert ok_12b is True
        assert ok_glm_bare is True
        assert ok_glm_latest is True

        # Also test object-style response where list holds bare "glm-ocr"
        mock_ollama_obj = MagicMock()
        mock_ollama_obj.list.return_value = SimpleNamespace(
            models=[SimpleNamespace(model="glm-ocr", size=1024**3)]
        )
        with patch.dict("sys.modules", {"ollama": mock_ollama_obj}):
            ok_obj, _ = _check_model("glm-ocr:latest")
        assert ok_obj is True

    def test_run_doctor_all_ok_returns_0(self):
        from loctran.diagnostics import run_doctor

        with (
            patch("loctran.diagnostics._check_tesseract", return_value=(True, "5.0")),
            patch(
                "loctran.diagnostics._check_ollama",
                return_value=(True, "0.3 (running)"),
            ),
            patch(
                "loctran.diagnostics._check_model",
                return_value=(True, "pulled (4.0 GB)"),
            ),
        ):
            result = run_doctor()
        assert result == 0

    def test_run_doctor_missing_tesseract_returns_1(self):
        from loctran.diagnostics import run_doctor

        with (
            patch("loctran.diagnostics._check_tesseract", return_value=(False, "")),
            patch(
                "loctran.diagnostics._check_ollama",
                return_value=(True, "0.3 (running)"),
            ),
            patch(
                "loctran.diagnostics._check_model",
                return_value=(True, "pulled (4.0 GB)"),
            ),
        ):
            result = run_doctor()
        assert result == 1

    def test_run_doctor_missing_7b_returns_1(self):
        from loctran.diagnostics import run_doctor

        with (
            patch("loctran.diagnostics._check_tesseract", return_value=(True, "5.0")),
            patch(
                "loctran.diagnostics._check_ollama",
                return_value=(True, "0.3 (running)"),
            ),
            patch(
                "loctran.diagnostics._check_model",
                side_effect=[
                    (False, "NOT pulled"),  # qwen2.5:7b not found
                    (True, "pulled"),  # qwen2.5:32b found
                ],
            ),
        ):
            result = run_doctor()
        assert result == 1

    def test_run_doctor_click_output_all_ok(self, capsys):
        """run_doctor formats status rows without importing rich and returns 0."""
        from loctran.diagnostics import run_doctor

        with (
            patch.dict(sys.modules, {"rich": None}),
            patch("loctran.diagnostics._check_tesseract", return_value=(True, "5.0")),
            patch(
                "loctran.diagnostics._check_ollama",
                return_value=(True, "0.3 (running)"),
            ),
            patch(
                "loctran.diagnostics._check_model",
                return_value=(True, "pulled (4.0 GB)"),
            ),
        ):
            result = run_doctor()
        out = capsys.readouterr().out
        assert result == 0
        assert "loctran-doctor" in out
        assert "All required dependencies satisfied." in out

    def test_run_doctor_click_output_missing_returns_1(self, capsys):
        from loctran.diagnostics import run_doctor

        with (
            patch.dict(sys.modules, {"rich": None}),
            patch(
                "loctran.diagnostics._check_tesseract",
                return_value=(False, "install tesseract"),
            ),
            patch(
                "loctran.diagnostics._check_ollama",
                return_value=(False, "start ollama serve"),
            ),
            patch(
                "loctran.diagnostics._check_model",
                side_effect=[
                    (False, "model missing"),
                    (True, "pulled"),
                ],
            ),
        ):
            result = run_doctor()
        out = capsys.readouterr().out
        assert result == 1
        assert "Suggested fixes:" in out


# ---------------------------------------------------------------------------
# Store tests
# ---------------------------------------------------------------------------


class TestStore:
    def test_init_and_upsert_and_get(self, tmp_path):
        from loctran.server import store

        # Redirect DB to a temp path
        original_path = store.DB_PATH
        store.DB_PATH = tmp_path / "test_jobs.db"
        store._cache.clear()

        try:
            store.init_db()

            job = {
                "id": "test-job-1",
                "status": "queued",
                "progress": 0,
                "created_at": time.time(),
            }
            store.upsert_job(job)

            fetched = store.get_job("test-job-1")
            assert fetched is not None
            assert fetched["status"] == "queued"
        finally:
            store.DB_PATH = original_path
            store._cache.clear()

    def test_get_missing_returns_none(self, tmp_path):
        from loctran.server import store

        original_path = store.DB_PATH
        store.DB_PATH = tmp_path / "test_jobs2.db"
        store._cache.clear()

        try:
            store.init_db()
            result = store.get_job("nonexistent")
            assert result is None
        finally:
            store.DB_PATH = original_path
            store._cache.clear()

    def test_list_active_excludes_terminal(self, tmp_path):
        from loctran.server import store

        original_path = store.DB_PATH
        store.DB_PATH = tmp_path / "test_jobs3.db"
        store._cache.clear()

        try:
            store.init_db()
            now = time.time()
            store.upsert_job({"id": "a", "status": "queued", "created_at": now})
            store.upsert_job({"id": "b", "status": "completed", "created_at": now})
            store.upsert_job({"id": "c", "status": "failed", "created_at": now})

            active = store.list_active_jobs()
            ids = [j["id"] for j in active]
            assert "a" in ids
            assert "b" not in ids
            assert "c" not in ids
        finally:
            store.DB_PATH = original_path
            store._cache.clear()

    def test_cleanup_removes_old_terminal_jobs(self, tmp_path):
        from loctran.server import store

        original_path = store.DB_PATH
        store.DB_PATH = tmp_path / "test_jobs4.db"
        store._cache.clear()

        try:
            store.init_db()
            old_ts = time.time() - 7200  # 2 hours ago
            store.upsert_job({"id": "old", "status": "completed", "created_at": old_ts})
            store.upsert_job(
                {"id": "new", "status": "completed", "created_at": time.time()}
            )

            deleted = store.cleanup_old_jobs(retention_seconds=3600)
            assert deleted == 1
            assert store.get_job("old") is None
            assert store.get_job("new") is not None
        finally:
            store.DB_PATH = original_path
            store._cache.clear()


# ---------------------------------------------------------------------------
# Config tests
# ---------------------------------------------------------------------------


class TestConfig:
    def test_get_loctran_home_honours_env_and_default(self, tmp_path, monkeypatch):
        from loctran.config import get_loctran_home

        custom = tmp_path / "custom_loctran"
        monkeypatch.setenv("LOCTRAN_HOME", str(custom))
        assert get_loctran_home() == custom

        monkeypatch.delenv("LOCTRAN_HOME", raising=False)
        assert get_loctran_home() == tmp_path / ".loctran"

    def test_write_defaults_and_load_settings(self, tmp_path, monkeypatch):
        import loctran.config as cfg

        cfg_file = tmp_path / ".loctran" / "config.toml"
        monkeypatch.setattr(cfg, "CONFIG_PATH", cfg_file)

        cfg.write_defaults()
        assert cfg_file.exists()

        # Idempotent second call
        mtime = cfg_file.stat().st_mtime_ns
        cfg.write_defaults()
        assert cfg_file.stat().st_mtime_ns == mtime

        monkeypatch.setenv("LOCTRAN_DESKTOP_MODE", "1")
        monkeypatch.setenv("LOCTRAN_DEBUG", "1")
        settings = cfg.load_settings(overrides={"port": 9090})
        assert settings.port == 9090
        assert settings.desktop_mode is True
        assert settings.debug is True
        assert settings.default_model == settings.translation_model
        assert settings.low_resource_model is None

    def test_load_legacy_translate_section(self, tmp_path, monkeypatch):
        import loctran.config as cfg

        cfg_file = tmp_path / ".loctran" / "config.toml"
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(
            '[translate]\ndefault_model = "qwen2.5:7b"\n'
            'default_lang = "German"\nbatch_size = 3\n',
            encoding="utf-8",
        )
        monkeypatch.setattr(cfg, "CONFIG_PATH", cfg_file)

        loaded = cfg.load()
        assert loaded["translation_model"] == "qwen2.5:7b"
        assert loaded["default_lang"] == "German"
        assert loaded["batch_size"] == 3


# ---------------------------------------------------------------------------
# Vector logo generator & Sphinx / Read the Docs configuration tests
# ---------------------------------------------------------------------------


class TestLogoGeneratorAndDocs:
    def test_generate_logo_script_is_deterministic(self, tmp_path):
        import importlib.util
        from pathlib import Path

        import pytest
        from PIL import Image

        repo_root = Path(__file__).resolve().parent.parent
        script_path = repo_root / "scripts" / "generate_logo.py"
        if not script_path.is_file():
            pytest.skip("scripts/generate_logo.py only present in source checkout")

        spec = importlib.util.spec_from_file_location("generate_logo", script_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        static_dir = repo_root / "loctran" / "server" / "static"
        assert mod.build_logo_svg() == (static_dir / "logo.svg").read_text(
            encoding="utf-8"
        )
        assert mod.build_logo_mark_svg() == (static_dir / "logo-mark.svg").read_text(
            encoding="utf-8"
        )

        out_dir = tmp_path / "brand_out"
        outputs = mod.generate_all(out_dir)
        assert outputs["logo_svg"].is_file()
        assert outputs["logo_mark_svg"].is_file()
        assert outputs["logo_png"].is_file()
        with Image.open(outputs["logo_png"]) as im:
            assert im.size == (512, 512)
            assert im.mode == "RGBA"

    def test_readthedocs_pyproject_and_sphinx_docs_suite(self):
        import importlib.util
        from pathlib import Path

        import pytest

        import loctran

        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib  # type: ignore[no-redef]

        repo_root = Path(__file__).resolve().parent.parent
        rtd_path = repo_root / ".readthedocs.yaml"
        docs_dir = repo_root / "docs"
        conf_path = docs_dir / "conf.py"
        if not rtd_path.is_file() or not conf_path.is_file():
            pytest.skip("Sphinx/Read the Docs files only present in source checkout")

        # 1. .readthedocs.yaml v2 schema contract
        rtd_text = rtd_path.read_text(encoding="utf-8")
        assert "version: 2" in rtd_text
        assert "os: ubuntu-24.04" in rtd_text
        assert 'python: "3.12"' in rtd_text
        assert "configuration: docs/conf.py" in rtd_text
        assert "fail_on_warning: true" in rtd_text
        assert "- docs" in rtd_text

        # 2. pyproject.toml docs dependencies & Read the Docs URL
        pyproject = tomllib.loads(
            (repo_root / "pyproject.toml").read_text(encoding="utf-8")
        )
        urls = pyproject["project"]["urls"]
        assert urls["Documentation"] == "https://loctran.readthedocs.io/en/latest/"
        docs_deps = " ".join(pyproject["project"]["optional-dependencies"]["docs"])
        for pkg in ("sphinx", "furo", "myst-parser", "sphinx-copybutton"):
            assert pkg in docs_deps

        # 3. Sphinx docs/conf.py loads cleanly and resolves brand assets & version
        spec = importlib.util.spec_from_file_location("loctran_docs_conf", conf_path)
        assert spec is not None and spec.loader is not None
        conf_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(conf_mod)

        assert conf_mod.project == "Loctran"
        assert conf_mod.release in (
            pyproject["project"]["version"],
            loctran.__version__,
        )
        assert "myst_parser" in conf_mod.extensions
        assert "sphinx.ext.autodoc" in conf_mod.extensions
        assert "sphinx.ext.napoleon" in conf_mod.extensions
        assert (docs_dir / conf_mod.html_logo).resolve().is_file()
        assert (docs_dir / conf_mod.html_favicon).resolve().is_file()

        # Unified logo-purple docs theme (#27): Furo tokens + custom.css
        retired_hexes = ("#44566c", "#637a94", "#f4f5f6", "#111315", "#17191c")
        conf_text_lower = conf_path.read_text(encoding="utf-8").lower()
        custom_css_path = docs_dir / "_static" / "custom.css"
        assert custom_css_path.is_file()
        custom_css_lower = custom_css_path.read_text(encoding="utf-8").lower()
        for retired in retired_hexes:
            assert retired not in conf_text_lower, f"Retired hex {retired} in conf.py"
            assert retired not in custom_css_lower, (
                f"Retired hex {retired} in custom.css"
            )
        if getattr(conf_mod, "html_theme", "") == "furo":
            light = conf_mod.html_theme_options["light_css_variables"]
            dark = conf_mod.html_theme_options["dark_css_variables"]
            assert light["color-brand-primary"].upper() == "#6B5A8E"
            assert dark["color-brand-primary"].upper() == "#9E8EC2"
            assert dark["color-background-primary"].upper() == "#121016"
        for unified_hex in ("#f5f3f7", "#6b5a8e", "#121016", "#18151e", "#9e8ec2"):
            assert unified_hex in conf_text_lower

        # 4. Required documentation pages and 6 regenerated UI screenshots exist
        expected_pages = (
            "index.md",
            "installation.md",
            "quickstart.md",
            "web-ui.md",
            "cli.md",
            "models.md",
            "docker.md",
            "security.md",
            "api.rst",
            "contributing.md",
            "changelog.md",
        )
        for page in expected_pages:
            p = docs_dir / page
            assert p.is_file() and p.stat().st_size > 0, f"Missing doc page: {page}"

        expected_shots = (
            "app_home.png",
            "pdf_uploaded.png",
            "translation_configured.png",
            "translation_in_progress.png",
            "translation_complete.png",
            "result.png",
        )
        shots_dir = docs_dir / "screenshots"
        if shots_dir.is_dir():
            for shot in expected_shots:
                sp = shots_dir / shot
                assert sp.is_file() and sp.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

        readme_text = (repo_root / "README.md").read_text(encoding="utf-8")
        assert "loctran/server/static/logo.svg" in readme_text
        assert "https://loctran.readthedocs.io/en/latest/" in readme_text

        changelog_text = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8")
        assert (
            "## [Unreleased]" in changelog_text
            or f"## [{pyproject['project']['version']}]" in changelog_text
        )

        # Ensure stale fictitious filenames from #32 never regress across docs
        doc_texts = [readme_text, changelog_text] + [
            (docs_dir / page).read_text(encoding="utf-8")
            for page in expected_pages
            if page.endswith(".md")
        ]
        for stale_name in (
            "translation_report.html",
            "translated_data.json",
            "page_001.jpg",
        ):
            assert all(stale_name not in txt for txt in doc_texts), (
                f"Stale filename {stale_name} found in documentation"
            )

        demo_gif = repo_root / "demo" / "loctran_demo.gif"
        if demo_gif.is_file():
            assert demo_gif.read_bytes()[:6] in (b"GIF87a", b"GIF89a")

    def test_package_lightness_and_lazy_cli_startup_gates(self):
        import subprocess
        from pathlib import Path

        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib  # type: ignore[no-redef]

        repo_root = Path(__file__).resolve().parent.parent
        pyproject_path = repo_root / "pyproject.toml"
        assert pyproject_path.is_file()
        pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        core_deps = " ".join(pyproject["project"]["dependencies"]).lower()

        for heavy_pkg in (
            "opencv-python-headless",
            "numpy",
            "pdfplumber",
            "rich",
            "psutil",
            "tqdm",
        ):
            assert heavy_pkg not in core_deps, (
                f"Heavy package {heavy_pkg} must not be in core dependencies"
            )

        manifest_path = repo_root / "MANIFEST.in"
        if manifest_path.is_file():
            manifest_text = manifest_path.read_text(encoding="utf-8")
            assert "prune docs/screenshots" in manifest_text

        # Clean subprocess check: importing loctran.cli must not eagerly import heavy libs
        probe_code = (
            "import sys, loctran.cli; "
            "loaded = set(sys.modules); "
            "heavy = {'PIL', 'pypdfium2', 'pydantic', 'langdetect'} & loaded; "
            "assert not heavy, f'Eagerly imported: {heavy}'"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-c", probe_code],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout

    def test_version_sync_and_bump_version_fields(self, tmp_path):
        import importlib.util
        from pathlib import Path

        import pytest
        from click.testing import CliRunner

        import loctran
        from loctran.cli import cli_entry
        from loctran.server.server import app

        res = CliRunner().invoke(cli_entry, ["--version"])
        assert res.exit_code == 0
        assert loctran.__version__ in res.output
        assert app.version == loctran.__version__

        repo_root = Path(__file__).resolve().parent.parent
        bump_script = repo_root / "scripts" / "bump_version.py"
        if not bump_script.is_file():
            pytest.skip("scripts/bump_version.py not bundled in sdist")

        spec = importlib.util.spec_from_file_location("bump_version_mod", bump_script)
        assert spec is not None and spec.loader is not None
        bump_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bump_mod)

        pyproject_copy = tmp_path / "pyproject.toml"
        pyproject_copy.write_text(
            '[project]\nname = "loctran"\nversion = "0.1.6"\n', encoding="utf-8"
        )
        (tmp_path / "README.md").write_text(
            "loctran-doctor v0.1.6\npip install loctran==0.1.6\n", encoding="utf-8"
        )
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "installation.md").write_text(
            "loctran-doctor v0.1.6\n", encoding="utf-8"
        )
        (tmp_path / "SECURITY.md").write_text(
            "# Security Policy\n\n- 0.1.x\n", encoding="utf-8"
        )
        (tmp_path / "CHANGELOG.md").write_text(
            "# Changelog\n\n## [0.2.0] - 2026-12-18\n", encoding="utf-8"
        )

        assert bump_mod.get_current_version(pyproject_copy) == "0.1.6"
        bump_mod.check_changelog(tmp_path, "0.2.0")
        bump_mod.update_pyproject(pyproject_copy, "0.2.0")
        changed = bump_mod.update_docs(tmp_path, "0.1.6", "0.2.0")

        assert bump_mod.get_current_version(pyproject_copy) == "0.2.0"
        assert "loctran-doctor v0.2.0" in (tmp_path / "README.md").read_text("utf-8")
        assert "loctran==0.2.0" in (tmp_path / "README.md").read_text("utf-8")
        assert "loctran-doctor v0.2.0" in (
            tmp_path / "docs" / "installation.md"
        ).read_text("utf-8")
        assert "- 0.2.x" in (tmp_path / "SECURITY.md").read_text("utf-8")
        assert len(changed) == 3

    def test_license_tls_certificate_and_static_airgap_compliance(self):
        import ast
        import re
        from pathlib import Path

        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib  # type: ignore[no-redef]

        import loctran

        pkg_dir = Path(loctran.__file__).resolve().parent
        repo_root = Path(__file__).resolve().parent.parent

        # 1. LICENSE & pyproject.toml AGPL-3.0-or-later compliance
        pyproject_path = repo_root / "pyproject.toml"
        assert pyproject_path.is_file()
        pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        proj_license = pyproject["project"]["license"]
        if isinstance(proj_license, dict):
            assert proj_license.get("text") == "AGPL-3.0-or-later"
        else:
            assert proj_license == "AGPL-3.0-or-later"

        license_path = repo_root / "LICENSE"
        assert license_path.is_file(), "LICENSE must exist in repo and sdist"
        license_text = license_path.read_text(encoding="utf-8")
        assert "GNU AFFERO GENERAL PUBLIC LICENSE" in license_text
        assert "Version 3" in license_text

        notices_path = repo_root / "THIRD_PARTY_NOTICES.md"
        assert notices_path.is_file(), "THIRD_PARTY_NOTICES.md must exist"
        notices_text = notices_path.read_text(encoding="utf-8")
        assert "AGPL-3.0-or-later" in notices_text

        security_path = repo_root / "SECURITY.md"
        assert security_path.is_file(), "SECURITY.md must exist"
        security_text = security_path.read_text(encoding="utf-8")
        assert "Security Policy" in security_text

        cla_path = repo_root / "CLA.md"
        assert cla_path.is_file(), "CLA.md must exist"
        cla_text = cla_path.read_text(encoding="utf-8")
        assert "Contributor License Agreement" in cla_text
        assert "AGPL-3.0" in cla_text

        # 1b. Zero real/personal certificate PII strings across loctran/, tests/, scripts/, docs/
        # Constructed via fragment concatenation / Unicode escapes so this test file itself
        # embeds zero literal PII or institution certificate tokens.
        pii_patterns = [
            r"\b" + "ti" + r"fr\b",
            r"\b" + "ta" + r"ta\b",
            r"\b" + "ho" + r"mi\b",
            r"\b" + "cola" + r"ba\b",
            "022-" + "2278",
            r"res\." + "in",
            "\u091f\u093e\u091f\u093e",
            "\u0905\u0902\u091c\u093c\u0932",
            "\u0905\u0902K\u0932",
            "\u0915L\u093e\u092e\u0915",
            "\u0915\u0928\u094d\u0928\u093e\u092e",
            "\u0936\u093e\u0939\u0941\u0932",
            "\u0936\u093eM\u0932",
            "\u0939\u092e\u0940\u0926",
        ]
        pii_re = re.compile("|".join(pii_patterns), re.IGNORECASE)
        scan_exts = {
            ".py",
            ".md",
            ".rst",
            ".html",
            ".css",
            ".js",
            ".json",
            ".svg",
            ".sh",
        }
        skip_parts = {"_build", "__pycache__", ".pytest_cache", ".ruff_cache"}
        pii_hits: list[str] = []
        scanned_files = 0
        for rel_tree in ("loctran", "tests", "scripts", "docs"):
            tree_dir = repo_root / rel_tree
            if not tree_dir.is_dir():
                continue
            for fpath in sorted(tree_dir.rglob("*")):
                if (
                    not fpath.is_file()
                    or fpath.suffix.lower() not in scan_exts
                    or any(part in skip_parts for part in fpath.parts)
                ):
                    continue
                scanned_files += 1
                content = fpath.read_text(encoding="utf-8")
                m = pii_re.search(content)
                if m:
                    pii_hits.append(f"{fpath.relative_to(repo_root)}: {m.group(0)}")
        assert scanned_files >= 25
        assert not pii_hits, f"Personal certificate / PII tokens found: {pii_hits}"

        # 2. Zero TLS/SSL certificate verification bypasses across loctran/**/*.py
        py_files = sorted(pkg_dir.rglob("*.py"))
        assert len(py_files) >= 10
        forbidden_tls_re = re.compile(
            r"\bverify\s*=\s*False\b|\bCERT_NONE\b|\b_create_unverified_context\b"
        )
        tls_violations: list[str] = []
        for py_file in py_files:
            src = py_file.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(py_file))
            rel = py_file.relative_to(pkg_dir)
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.keyword)
                    and node.arg == "verify"
                    and isinstance(node.value, ast.Constant)
                    and node.value.value is False
                ):
                    tls_violations.append(f"{rel}:{node.lineno}: verify=False")
                elif isinstance(node, ast.Attribute) and node.attr in {
                    "CERT_NONE",
                    "_create_unverified_context",
                }:
                    tls_violations.append(f"{rel}:{node.lineno}: {node.attr}")
                elif isinstance(node, ast.Name) and node.id in {
                    "CERT_NONE",
                    "_create_unverified_context",
                }:
                    tls_violations.append(f"{rel}:{node.lineno}: {node.id}")
            for lineno, line in enumerate(src.splitlines(), 1):
                code_part = line.split("#", 1)[0]
                if forbidden_tls_re.search(code_part):
                    tls_violations.append(f"{rel}:{lineno}: {code_part.strip()}")
        assert not tls_violations, (
            f"Forbidden TLS verification bypasses: {tls_violations}"
        )

        # 3. Zero external http(s) script/stylesheet/font/asset URLs in loctran/server/static/*
        static_dir = pkg_dir / "server" / "static"
        assert static_dir.is_dir()
        text_exts = {".html", ".css", ".js", ".json", ".svg", ".webmanifest"}
        url_re = re.compile(r"""https?://[^\s"'<>)\]`]+""")
        allowed_static_urls = {
            "http://www.w3.org/2000/svg",  # Standard W3C SVG XML namespace identifier
            "https://ollama.com/download",  # User-clicked Ollama install help link in app.js
        }
        inspected_static = 0
        unexpected_urls: list[str] = []
        for asset in sorted(static_dir.rglob("*")):
            if not asset.is_file() or asset.suffix.lower() not in text_exts:
                continue
            inspected_static += 1
            text = asset.read_text(encoding="utf-8")
            for match in url_re.findall(text):
                cleaned = match.rstrip(".,;")
                if cleaned not in allowed_static_urls:
                    unexpected_urls.append(
                        f"{asset.relative_to(static_dir)}: {cleaned}"
                    )
        assert inspected_static >= 5
        assert not unexpected_urls, (
            f"External URLs found in air-gapped static UI assets: {unexpected_urls}"
        )

    def test_bump_version_update_static_asset_versions_exact_match_only(self, tmp_path):
        import importlib.util
        from pathlib import Path

        import pytest

        repo_root = Path(__file__).resolve().parent.parent
        bump_script = repo_root / "scripts" / "bump_version.py"
        if not bump_script.is_file():
            pytest.skip("scripts/bump_version.py not bundled in sdist")

        spec = importlib.util.spec_from_file_location(
            "bump_version_assets_mod", bump_script
        )
        assert spec is not None and spec.loader is not None
        bump_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bump_mod)

        # 1. Missing index.html -> no-op
        empty_root = tmp_path / "empty_repo"
        empty_root.mkdir()
        assert bump_mod.update_static_asset_versions(empty_root, "0.1.8", "0.1.9") == []

        # 2. Exact old version rotated; 0.1.80 and other *.js?v= assets untouched
        fake_root = tmp_path / "fake_repo"
        static_dir = fake_root / "loctran" / "server" / "static"
        static_dir.mkdir(parents=True)
        index_html = static_dir / "index.html"
        original_html = (
            "<!DOCTYPE html>\n<html><head>\n"
            '<link rel="stylesheet" href="style.css?v=0.1.8">\n'
            '<script src="app.js?v=0.1.8" defer></script>\n'
            '<script src="app.js?v=0.1.80" defer></script>\n'
            '<script src="vendor.js?v=0.1.8" defer></script>\n'
            '<link rel="stylesheet" href="theme.css?v=0.1.8">\n'
            "</head><body></body></html>\n"
        )
        index_html.write_text(original_html, encoding="utf-8")

        changed = bump_mod.update_static_asset_versions(fake_root, "0.1.8", "0.1.9")
        assert changed == [index_html]
        new_html = index_html.read_text(encoding="utf-8")
        assert 'href="style.css?v=0.1.9"' in new_html
        assert 'src="app.js?v=0.1.9"' in new_html
        assert 'src="app.js?v=0.1.80"' in new_html
        assert 'src="vendor.js?v=0.1.8"' in new_html
        assert 'href="theme.css?v=0.1.8"' in new_html
        assert 'style.css?v=0.1.8"' not in new_html

        # 3. Second run with the same old version -> no-op (already rotated)
        assert bump_mod.update_static_asset_versions(fake_root, "0.1.8", "0.1.9") == []

        # 4. index.html without any ?v= query string -> no-op, file unchanged
        plain_html = (
            '<link rel="stylesheet" href="style.css">\n<script src="app.js"></script>\n'
        )
        index_html.write_text(plain_html, encoding="utf-8")
        assert bump_mod.update_static_asset_versions(fake_root, "0.1.8", "0.1.9") == []
        assert index_html.read_text(encoding="utf-8") == plain_html
