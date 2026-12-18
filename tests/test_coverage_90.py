"""Targeted unit tests covering edge branches to maintain >= 90% coverage."""

from __future__ import annotations

import asyncio
import types
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from loctran import cli, render, setup_deps
from loctran.server import compress, server, store


def test_compress_pdf_and_image_edge_branches(tmp_path: Path) -> None:
    # 1. Real PDF meeting byte target after JPEG recompression (lines 113-122)
    src_pdf = tmp_path / "sample.pdf"
    out_pdf = tmp_path / "sample_out.pdf"
    noisy_pdf_img = Image.effect_mandelbrot(
        (600, 600), (-2.0, -1.5, 1.0, 1.5), 48
    ).convert("RGB")
    noisy_pdf_img.save(src_pdf, "PDF", resolution=300.0, quality=100)
    orig_bytes = src_pdf.stat().st_size

    res = compress.compress_pdf_safe(str(src_pdf), str(out_pdf), orig_bytes - 1)
    assert res["target_met"] is True
    assert out_pdf.is_file()

    # 2. Mocked PDFium scales: scale 2 render error, scale 1.5 RGBA + close error
    # + save error, scale 1.0 empty pages -> fallback copy of original (lines 79-89,
    # 123-127, 133-135)
    class _BadCloseBitmap:
        def to_pil(self) -> Image.Image:
            bad_img = MagicMock(spec=Image.Image)
            bad_img.mode = "RGBA"
            converted = MagicMock(spec=Image.Image)
            converted.mode = "RGB"
            converted.save.side_effect = OSError("encode failed")
            bad_img.convert.return_value = converted
            return bad_img

        def close(self) -> None:
            raise RuntimeError("close failed")

    class _FakePage:
        def render(self, scale: float = 1.0) -> _BadCloseBitmap:
            if scale == 2:
                raise RuntimeError("render boom")
            return _BadCloseBitmap()

    class _FakeDoc:
        def __init__(self, *_args: object) -> None:
            self.calls = 0

        def __len__(self) -> int:
            self.calls += 1
            return 1

        def __getitem__(self, idx: int) -> _FakePage:
            return _FakePage()

        def close(self) -> None:
            pass

    fallback_pdf = tmp_path / "fallback.pdf"
    with patch("loctran.server.compress.pdfium.PdfDocument", side_effect=_FakeDoc):
        res_fb = compress.compress_pdf_safe(str(src_pdf), str(fallback_pdf), 10)
    assert res_fb["target_met"] is False
    assert res_fb["best_effort"] is False
    assert fallback_pdf.is_file()

    # 3. Palette ("P") PNG compression (line 165)
    pal_src = tmp_path / "palette.png"
    pal_out = tmp_path / "palette_out.png"
    Image.new("P", (64, 64), 3).save(pal_src, "PNG")
    res_pal = compress.compress_image_to_size(str(pal_src), str(pal_out), 100_000)
    assert res_pal["output_path"] == str(pal_out)
    assert pal_out.is_file()

    # 4. Tiny input file where every JPEG attempt exceeds original_size (lines 200-202)
    tiny_src = tmp_path / "tiny.jpg"
    tiny_out = tmp_path / "tiny_out.jpg"
    tiny_src.write_bytes(b"xx")
    noisy = Image.effect_mandelbrot((180, 180), (-2, -1.5, 1, 1.5), 32).convert("RGB")
    with patch("loctran.server.compress.Image.open", return_value=noisy):
        res_tiny = compress.compress_image_to_size(str(tiny_src), str(tiny_out), 1)
    assert res_tiny["target_met"] is False
    assert res_tiny["best_effort"] is False
    assert tiny_out.read_bytes() == b"xx"


def test_setup_deps_platform_and_installer_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[tuple[str, int]] = []

    def _cb(msg: str, pct: int) -> None:
        events.append((msg, pct))

    # _is_root on Windows (success and exception) without calling monkeypatch.undo()
    fake_ctypes = types.SimpleNamespace(
        windll=types.SimpleNamespace(
            shell32=types.SimpleNamespace(IsUserAnAdmin=lambda: 1)
        )
    )
    with (
        patch.object(setup_deps.sys, "platform", "win32"),
        patch.dict("sys.modules", {"ctypes": fake_ctypes}),
    ):
        assert setup_deps._is_root() is True
    broken_ctypes = types.SimpleNamespace(windll=None)
    with (
        patch.object(setup_deps.sys, "platform", "win32"),
        patch.dict("sys.modules", {"ctypes": broken_ctypes}),
    ):
        assert setup_deps._is_root() is False

    # _run_cmd with sudo and generic exception
    with (
        patch("loctran.setup_deps._is_root", return_value=False),
        patch("loctran.setup_deps.subprocess.Popen", side_effect=RuntimeError("boom")),
    ):
        ok, detail = setup_deps._run_cmd(["apt-get", "update"], _cb, use_sudo=True)
    assert ok is False and "boom" in detail
    assert any("sudo -n" in m for m, _ in events)

    # install_tesseract already installed with progress
    with patch(
        "loctran.setup_deps.check_tesseract",
        return_value={"installed": True, "detail": "5.3"},
    ):
        assert setup_deps.install_tesseract(_cb)["success"] is True

    # install_tesseract across darwin/linux/windows package managers
    cases = [
        ({"os": "darwin", "pkg_manager": "brew", "in_docker": False}, True, True),
        ({"os": "darwin", "pkg_manager": "brew", "in_docker": False}, False, False),
        ({"os": "linux", "pkg_manager": "apt", "in_docker": False}, True, True),
        ({"os": "linux", "pkg_manager": "dnf", "in_docker": False}, True, True),
        ({"os": "linux", "pkg_manager": "dnf", "in_docker": False}, False, False),
        ({"os": "linux", "pkg_manager": "pacman", "in_docker": False}, True, True),
        ({"os": "linux", "pkg_manager": "pacman", "in_docker": False}, False, False),
        ({"os": "windows", "pkg_manager": "choco", "in_docker": False}, True, True),
        ({"os": "windows", "pkg_manager": "winget", "in_docker": False}, True, True),
    ]
    for plat, cmd_ok, expected in cases:
        with (
            patch(
                "loctran.setup_deps.check_tesseract",
                return_value={"installed": False, "detail": ""},
            ),
            patch("loctran.setup_deps.detect_platform", return_value=plat),
            patch("loctran.setup_deps._is_root", return_value=False),
            patch("loctran.setup_deps._run_cmd", return_value=(cmd_ok, "log")),
        ):
            r = setup_deps.install_tesseract(_cb)
            assert r["success"] is expected

    # install_ollama branches
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    with patch(
        "loctran.setup_deps.check_ollama",
        return_value={"installed": True, "running": True, "detail": "ok"},
    ):
        assert setup_deps.install_ollama(_cb)["success"] is True

    for plat, cmd_ok in [
        ({"os": "darwin", "pkg_manager": "brew"}, False),
        ({"os": "darwin", "pkg_manager": None}, False),
        ({"os": "linux", "pkg_manager": "apt"}, False),
    ]:
        with (
            patch(
                "loctran.setup_deps.check_ollama",
                return_value={"installed": False, "running": False, "detail": ""},
            ),
            patch("loctran.setup_deps.detect_platform", return_value=plat),
            patch("loctran.setup_deps._run_cmd", return_value=(cmd_ok, "err")),
        ):
            assert setup_deps.install_ollama(_cb)["success"] is False

    # install_ollama startup success and 20s timeout
    seq = [
        {"installed": True, "running": False, "detail": ""},
        {"installed": True, "running": True, "detail": "up"},
    ]
    with (
        patch("loctran.setup_deps.check_ollama", side_effect=seq),
        patch(
            "loctran.setup_deps.detect_platform",
            return_value={"os": "darwin", "pkg_manager": "brew"},
        ),
        patch("loctran.setup_deps.subprocess.Popen", return_value=MagicMock()),
        patch("loctran.setup_deps.time.sleep"),
    ):
        assert setup_deps.install_ollama(_cb)["success"] is True

    with (
        patch(
            "loctran.setup_deps.check_ollama",
            return_value={"installed": True, "running": False, "detail": ""},
        ),
        patch(
            "loctran.setup_deps.detect_platform",
            return_value={"os": "darwin", "pkg_manager": "brew"},
        ),
        patch("loctran.setup_deps.subprocess.Popen", return_value=MagicMock()),
        patch("loctran.setup_deps.time.sleep"),
    ):
        res_timeout = setup_deps.install_ollama(_cb)
        assert res_timeout["success"] is False
        assert "20s" in res_timeout["detail"]

    # pull_models with progress (already pulled, pulled, exception)
    fake_ollama = types.SimpleNamespace(pull=MagicMock())
    with (
        patch(
            "loctran.setup_deps.check_model",
            side_effect=[
                {"pulled": True, "detail": ""},
                {"pulled": False, "detail": ""},
            ],
        ),
        patch.dict("sys.modules", {"ollama": fake_ollama}),
    ):
        assert setup_deps.pull_models(_cb)["success"] is True

    bad_ollama = types.SimpleNamespace(pull=MagicMock(side_effect=RuntimeError("net")))
    with (
        patch(
            "loctran.setup_deps.check_model",
            return_value={"pulled": False, "detail": ""},
        ),
        patch.dict("sys.modules", {"ollama": bad_ollama}),
    ):
        assert setup_deps.pull_models(_cb)["success"] is False

    # install_all with progress (all_ok and full 3-step run)
    with patch("loctran.setup_deps.check_all", return_value={"all_ok": True}):
        assert setup_deps.install_all(_cb)["success"] is True

    with (
        patch(
            "loctran.setup_deps.check_all",
            return_value={
                "all_ok": False,
                "tesseract": {"installed": False},
                "ollama": {"running": False},
            },
        ),
        patch("loctran.setup_deps.install_tesseract", return_value={"success": True}),
        patch("loctran.setup_deps.install_ollama", return_value={"success": True}),
        patch("loctran.setup_deps.pull_models", return_value={"success": True}),
    ):
        assert setup_deps.install_all(_cb)["success"] is True


def test_store_render_and_cli_edge_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. store.init_db bad JSON tolerance + get_job SQLite cache-miss reload
    store.init_db()
    store.upsert_job({"id": "job-reload", "status": "completed"})
    con = store._connect()
    con.execute(
        "INSERT OR REPLACE INTO jobs (job_id, data, updated_at) VALUES (?, ?, ?)",
        ("corrupt-row", "{not-json", 1.0),
    )
    con.commit()
    con.close()
    store._cache.clear()
    store.init_db()
    assert "corrupt-row" not in store._cache
    store._cache.clear()
    loaded = store.get_job("job-reload")
    assert loaded is not None and loaded["status"] == "completed"

    # 2. render._row_has_glyph_ink rejecting full-width horizontal decorative rule
    img_dir = tmp_path / "images"
    img_dir.mkdir()
    slide_img = Image.new("RGB", (400, 200), (255, 255, 255))
    draw = ImageDraw.Draw(slide_img)
    draw.line([(20, 42), (380, 42)], fill=(20, 20, 20), width=2)
    draw.rectangle([120, 55, 260, 75], fill=(15, 15, 15))
    slide_path = img_dir / "slide_1.png"
    slide_img.save(slide_path, "PNG")

    segments = [
        {
            "bbox": [100, 45, 280, 75],
            "text": "Bonjour",
            "translation": "Hello world",
            "min_word_height": 24,
            "font_px": 18,
            "line_count": 1,
        }
    ]
    html = render.get_overlay_html(
        400, 200, "images/slide_1.png", segments, img_path=slide_path
    )
    assert "Hello world" in html

    # 3. CLI cached write_defaults, --debug, serve error/interrupt, translate errors
    sentinel = MagicMock()
    monkeypatch.setattr(cli, "write_defaults", sentinel)
    assert cli._resolve_write_defaults() is sentinel
    monkeypatch.setattr(cli, "run_doctor", lambda: 0)

    runner = CliRunner()
    res_dbg = runner.invoke(cli.cli_entry, ["--debug", "doctor"])
    assert res_dbg.exit_code == 0

    fake_uv = MagicMock()
    fake_uv.run = lambda: None
    with (
        patch("loctran.server.server.reconfigure_logging"),
        patch("loctran.server.server.install_signal_handlers"),
        patch("loctran.server.server.build_server", return_value=fake_uv),
        patch("loctran.cli._wait_for_server", return_value=False),
    ):
        res_srv = runner.invoke(cli.cli_entry, ["serve", "--port", "8991"])
        assert res_srv.exit_code == 0
        assert "did not respond" in res_srv.output

    with (
        patch("loctran.server.server.reconfigure_logging"),
        patch(
            "loctran.server.server.install_signal_handlers",
            side_effect=KeyboardInterrupt(),
        ),
        patch("loctran.server.server.request_graceful_shutdown") as mock_shut,
    ):
        runner.invoke(cli.cli_entry, ["serve", "--no-browser"])
        mock_shut.assert_called_once()

    with patch(
        "loctran.server.server.reconfigure_logging",
        side_effect=RuntimeError("bind failed"),
    ):
        res_err = runner.invoke(cli.cli_entry, ["serve", "--no-browser"])
        assert res_err.exit_code != 0
        assert "Failed to start server" in res_err.output

    sample_txt = tmp_path / "doc.txt"
    sample_txt.write_text("hola", encoding="utf-8")
    with patch("loctran.cli._run_translate", side_effect=RuntimeError(" crash ")):
        res_tr = runner.invoke(cli.cli_entry, ["translate", str(sample_txt)])
        assert res_tr.exit_code != 0
        assert "Translation failed" in res_tr.output


def test_server_endpoints_and_lifecycle_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uv_srv = server.build_server("127.0.0.1", 8899)
    assert uv_srv is not None

    # Default _resolve_output_root (None) creates ~/Documents/<subdir>
    out_default = server._resolve_output_root(None, "Loctran_Translations")
    assert out_default.is_dir()

    headers = {"Origin": f"http://127.0.0.1:{server.SETTINGS.port}"}
    client = TestClient(server.app)

    # /api/pull-model validation and background pull completion
    r_bad_json = client.post(
        "/api/pull-model",
        content=b"{bad",
        headers={**headers, "Content-Type": "application/json"},
    )
    assert r_bad_json.status_code == 400
    assert client.post("/api/pull-model", json={}, headers=headers).status_code == 400
    assert (
        client.post(
            "/api/pull-model", json={"model": "bad;rm"}, headers=headers
        ).status_code
        == 400
    )

    server._model_pull_status["busy:4b"] = {"status": "pulling", "model": "busy:4b"}
    r_busy = client.post("/api/pull-model", json={"model": "busy:4b"}, headers=headers)
    assert r_busy.status_code == 200 and r_busy.json()["status"] == "pulling"

    class _SyncThread:
        def __init__(self, target: Any = None, **_kw: Any) -> None:
            self._target = target

        def start(self) -> None:
            if self._target is not None:
                self._target()

    server._pull_status["missing"] = "translategemma:4b"
    with (
        patch("loctran.server.server.threading.Thread", _SyncThread),
        patch("loctran.model_policy.pull_model", return_value=True),
    ):
        r_pull = client.post(
            "/api/pull-model", json={"model": "translategemma:4b"}, headers=headers
        )
        assert r_pull.status_code == 200
    assert server._model_pull_status["translategemma:4b"]["status"] == "done"

    with (
        patch("loctran.server.server.threading.Thread", _SyncThread),
        patch("loctran.model_policy.pull_model", return_value=False),
    ):
        r_pull_fail = client.post(
            "/api/pull-model", json={"model": "badmodel:1b"}, headers=headers
        )
        assert r_pull_fail.status_code == 200
    assert server._model_pull_status["badmodel:1b"]["status"] == "failed"

    # /api/models error fallback
    with patch("ollama.list", side_effect=RuntimeError("offline")):
        r_mods = client.get("/api/models")
        assert r_mods.status_code == 200 and r_mods.json() == {"models": []}

    # /status/{job_id}, /view traversal guard, /view_file missing disk file
    out_dir = tmp_path / "job_out"
    out_dir.mkdir()
    server.jobs["j-ok"] = {
        "id": "j-ok",
        "job_type": "translate",
        "status": server.JobStatus.COMPLETED,
        "result_path": str(out_dir),
    }
    assert client.get("/status/j-ok").status_code == 200
    with pytest.raises(HTTPException) as exc_info:
        server.view_result_file("j-ok", "../outside.html")
    assert exc_info.value.status_code == 403

    server.jobs["j-conv"] = {
        "id": "j-conv",
        "job_type": "convert",
        "status": server.JobStatus.COMPLETED,
        "result_path": str(tmp_path / "gone.pdf"),
    }
    assert client.get("/view_file/j-conv/gone.pdf").status_code == 404

    # /process custom vision model check via ollama.show + large-model RAM warning
    server._ensure_runtime_dirs()
    up_file = server.UPLOAD_DIR / "test_in.txt"
    up_file.write_text("bonjour", encoding="utf-8")

    with patch("ollama.show", return_value={"details": "text-only"}):
        r_novis = client.post(
            "/process",
            params={
                "filename": "test_in.txt",
                "saved_path": str(up_file),
                "lang": "English",
                "model": "custom-chat:70b",
                "vision_model": "custom-plain",
            },
            headers=headers,
        )
        assert r_novis.status_code == 400

    with (
        patch("ollama.show", return_value={"capabilities": "llava vision"}),
        patch("loctran.server.server.estimate_system_ram_gb", return_value=4.0),
        patch("loctran.server.server.run_pipeline"),
    ):
        r_vis = client.post(
            "/process",
            params={
                "filename": "test_in.txt",
                "saved_path": str(up_file),
                "lang": "English",
                "model": "translategemma:27b",
                "vision_model": "custom-eye",
            },
            headers=headers,
        )
        assert r_vis.status_code == 200

    # run_conversion invalid size & mid-run cancellation
    conv_in = server.UPLOAD_DIR / "conv_bad.txt"
    conv_in.write_text("abc", encoding="utf-8")
    server.jobs["c-bad"] = {"id": "c-bad", "status": server.JobStatus.QUEUED}
    server.run_conversion(
        "c-bad", conv_in, "conv_bad.txt", "not-a-size", tmp_path, "pdf"
    )
    assert server.jobs["c-bad"]["status"] == server.JobStatus.FAILED

    conv_cancel = server.UPLOAD_DIR / "conv_cancel.txt"
    conv_cancel.write_text("abc", encoding="utf-8")
    server.jobs["c-can"] = {"id": "c-can", "status": server.JobStatus.QUEUED}

    def _cancel_during_compress(*_args: object, **_kwargs: object) -> dict[str, object]:
        server._cancel_requested.add("c-can")
        return {"original_size": 10, "compressed_size": 5, "output_path": "x.pdf"}

    with patch(
        "loctran.server.server.compress_file", side_effect=_cancel_during_compress
    ):
        server.run_conversion(
            "c-can", conv_cancel, "conv_cancel.txt", "1MB", tmp_path, "pdf"
        )
    assert server.jobs["c-can"]["status"] == server.JobStatus.CANCELLED

    # _delayed_desktop_shutdown branches
    monkeypatch.setattr(server, "GRACE_PERIOD", 0)
    monkeypatch.setenv("LOCTRAN_DESKTOP_MODE", "1")
    monkeypatch.setattr(server, "DIALOG_OPEN", True)
    asyncio.run(server._delayed_desktop_shutdown())
    monkeypatch.setattr(server, "DIALOG_OPEN", False)
    fake_ws = MagicMock()
    server.active_connections.add(fake_ws)
    asyncio.run(server._delayed_desktop_shutdown())
    server.active_connections.clear()
    server.jobs["active-1"] = {"id": "active-1", "status": server.JobStatus.QUEUED}
    asyncio.run(server._delayed_desktop_shutdown())
    server.jobs.pop("active-1", None)
