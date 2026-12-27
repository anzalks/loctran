# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Fast integration tests for the FastAPI server using TestClient."""

from __future__ import annotations

import asyncio
import io
import json
import os
import time
from contextlib import suppress
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import WebSocketDisconnect


@pytest.fixture(scope="module")
def client():
    with (
        patch("loctran.server.store.init_db"),
        patch("loctran.server.store.list_active_jobs", return_value=[]),
        patch("loctran.server.server.check_ai_engine"),
    ):
        from fastapi.testclient import TestClient

        from loctran.server.server import app

        with TestClient(app, raise_server_exceptions=True) as c:
            yield c


class TestHealth:
    def test_health_returns_ok(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


class TestUpload:
    def test_rejects_wrong_extension(self, client):
        data = {"file": ("evil.exe", io.BytesIO(b"MZ"), "application/octet-stream")}
        resp = client.post("/upload", files=data)
        assert resp.status_code == 400

    def test_rejects_oversized_file(self, client):
        big = b"x" * (51 * 1024 * 1024)
        data = {"file": ("large.pdf", io.BytesIO(big), "application/pdf")}
        resp = client.post("/upload", files=data)
        assert resp.status_code == 413

    def test_accepts_pdf(self, client, tmp_path):
        pdf_bytes = b"%PDF-1.4\n" + b"0" * 256
        data = {"file": ("test.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
        with patch("loctran.server.server.UPLOAD_DIR", tmp_path):
            resp = client.post("/upload", files=data)
        assert resp.status_code == 200
        assert "id" in resp.json()


class TestJobStatus:
    def test_returns_404_for_unknown_job(self, client):
        resp = client.get("/status/nonexistent-job-id-12345")
        assert resp.status_code == 404


class TestModels:
    def test_models_returns_list(self, client):
        with patch(
            "loctran.server.server.list_models",
            return_value=["qwen2.5:7b", "glm-ocr:latest"],
        ):
            resp = client.get("/models")
        assert resp.status_code == 200
        body = resp.json()
        assert "models" in body
        assert "glm-ocr:latest" not in body["models"]
        assert "qwen2.5:7b" in body["models"]

    def test_models_handles_exception(self, client):
        with patch(
            "loctran.server.server.list_models", side_effect=RuntimeError("no ollama")
        ):
            resp = client.get("/models")
        assert resp.status_code == 200
        assert resp.json()["models"] == []


class TestProcess:
    def test_rejects_missing_file(self, client):
        resp = client.post(
            "/process",
            params={
                "filename": "doc.pdf",
                "saved_path": "/nonexistent/path/doc.pdf",
                "lang": "French",
                "model": "qwen2.5:7b",
            },
        )
        assert resp.status_code == 400

    def test_warns_but_accepts_non_translate_model(self, client, tmp_path):
        """F4.11: unknown model keyword now warns instead of returning 400."""
        from loctran.server import server as srv

        srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        saved = srv.UPLOAD_DIR / "doc.pdf"
        saved.write_bytes(b"%PDF-1.4")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        with patch("loctran.server.server.run_pipeline"):
            resp = client.post(
                "/process",
                params={
                    "filename": "doc.pdf",
                    "saved_path": str(saved),
                    "lang": "French",
                    "model": "badmodel:latest",
                    "vision_model": "llava:latest",
                    "output_path": str(out_dir),
                },
            )
        assert resp.status_code == 200
        assert "job_id" in resp.json()

    def test_queues_valid_job(self, client, tmp_path):
        from loctran.server import server as srv

        srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        saved = srv.UPLOAD_DIR / "doc.pdf"
        saved.write_bytes(b"%PDF-1.4")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        with patch("loctran.server.server.run_pipeline"):
            resp = client.post(
                "/process",
                params={
                    "filename": "doc.pdf",
                    "saved_path": str(saved),
                    "lang": "French",
                    "model": "qwen2.5:7b",
                    "vision_model": "llava:latest",
                    "output_path": str(out_dir),
                },
            )
        assert resp.status_code == 200
        assert "job_id" in resp.json()


class TestConvert:
    def test_rejects_missing_file(self, client):
        resp = client.post(
            "/convert",
            params={
                "filename": "doc.pdf",
                "saved_path": "/nonexistent/path.pdf",
                "target_size": "1MB",
                "output_format": "pdf",
            },
        )
        assert resp.status_code == 400

    def test_queues_valid_conversion(self, client, tmp_path):
        from loctran.server import server as srv

        srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        saved = srv.UPLOAD_DIR / "doc.pdf"
        saved.write_bytes(b"%PDF-1.4")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        with patch("loctran.server.server.run_conversion"):
            resp = client.post(
                "/convert",
                params={
                    "filename": "doc.pdf",
                    "saved_path": str(saved),
                    "target_size": "1MB",
                    "output_format": "pdf",
                    "output_path": str(out_dir),
                },
            )
        assert resp.status_code == 200
        assert "job_id" in resp.json()


class TestRunPipeline:
    def _setup_job(self, job_id: str, tmp_path: Path) -> Path:
        from loctran.server import server as srv

        f = tmp_path / "in.pdf"
        f.write_bytes(b"%PDF-1.4")
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        return f

    def test_pipeline_failure_sets_status_failed(self, tmp_path):
        from loctran.server import server as srv

        job_id = "test-pipe-fail"
        f = self._setup_job(job_id, tmp_path)
        with (
            patch("loctran.server.server.process_file", return_value=None),
            patch("loctran.server.server.upsert_job"),
        ):
            srv.run_pipeline(job_id, f, "French", "qwen2.5:7b", "in.pdf", tmp_path)
        assert srv.jobs[job_id]["status"] == "failed"

    def test_pipeline_success_sets_status_completed(self, tmp_path):
        from loctran.server import server as srv

        job_id = "test-pipe-ok"
        f = self._setup_job(job_id, tmp_path)
        doc_dir = tmp_path / "output"
        doc_dir.mkdir()
        with (
            patch("loctran.server.server.process_file", return_value=doc_dir),
            patch("loctran.server.server.process_folder"),
            patch("loctran.server.server.upsert_job"),
        ):
            srv.run_pipeline(job_id, f, "French", "qwen2.5:7b", "in.pdf", tmp_path)
        assert srv.jobs[job_id]["status"] == "completed"


class TestRunConversion:
    def test_conversion_success(self, tmp_path):
        from loctran.server import server as srv

        job_id = "test-conv-ok"
        f = tmp_path / "in.pdf"
        f.write_bytes(b"%PDF-1.4")
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        with patch(
            "loctran.server.server.compress_file",
            return_value={
                "original_size": 100,
                "compressed_size": 80,
                "reduction": "20%",
            },
        ):
            srv.run_conversion(
                job_id,
                f,
                "in.pdf",
                "1MB",
                tmp_path,
            )
        assert srv.jobs[job_id]["status"] == "completed"

    def test_conversion_failure_sets_status_failed(self, tmp_path):
        from loctran.server import server as srv

        job_id = "test-conv-fail"
        f = tmp_path / "in.pdf"
        f.write_bytes(b"%PDF-1.4")
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        with patch(
            "loctran.server.server.compress_file",
            side_effect=RuntimeError("bad compress"),
        ):
            srv.run_conversion(
                job_id,
                f,
                "in.pdf",
                "1MB",
                tmp_path,
            )
        assert srv.jobs[job_id]["status"] == "failed"


class TestOllamaManagement:
    def test_stop_ollama_preexisting_skips(self):
        from loctran.server import server as srv

        original = srv.ollama_was_preexisting
        srv.ollama_was_preexisting = True
        try:
            srv._stop_ollama()
        finally:
            srv.ollama_was_preexisting = original

    def test_stop_ollama_no_process(self):
        from loctran.server import server as srv

        orig_proc = srv._ollama_proc
        orig_preexisting = srv.ollama_was_preexisting
        srv._ollama_proc = None
        srv.ollama_was_preexisting = False
        try:
            srv._stop_ollama()
        finally:
            srv._ollama_proc = orig_proc
            srv.ollama_was_preexisting = orig_preexisting

    def test_start_ollama_if_needed_already_running(self):
        from loctran.server import server as srv

        with patch("loctran.server.server.check_ollama_connection"):
            srv._start_ollama_if_needed()
        assert srv.ollama_was_preexisting is True


class TestCleanupOldJobs:
    def test_removes_old_terminal_jobs(self):
        from loctran.server import server as srv

        old_ts = time.time() - 7200
        srv.jobs["old-done"] = {"status": "completed", "created_at": old_ts}
        srv.jobs["new-done"] = {"status": "completed", "created_at": time.time()}
        with patch("loctran.server.server._store_cleanup", return_value=1):
            srv.cleanup_old_jobs()
        assert "old-done" not in srv.jobs

    def test_stop_ollama_terminates_active_process(self):

        from loctran.server import server as srv

        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # still running
        orig_proc = srv._ollama_proc
        orig_preexisting = srv.ollama_was_preexisting
        srv._ollama_proc = mock_proc
        srv.ollama_was_preexisting = False
        try:
            srv._stop_ollama()
        finally:
            srv._ollama_proc = orig_proc
            srv.ollama_was_preexisting = orig_preexisting
        mock_proc.terminate.assert_called_once()

    def test_stop_ollama_kills_on_timeout(self):
        import subprocess as subprocess_mod

        from loctran.server import server as srv

        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_proc.wait.side_effect = subprocess_mod.TimeoutExpired("ollama", 5)
        orig_proc = srv._ollama_proc
        orig_preexisting = srv.ollama_was_preexisting
        srv._ollama_proc = mock_proc
        srv.ollama_was_preexisting = False
        try:
            srv._stop_ollama()
        finally:
            srv._ollama_proc = orig_proc
            srv.ollama_was_preexisting = orig_preexisting
        mock_proc.kill.assert_called_once()

    def test_start_ollama_if_needed_starts_process(self):
        from loctran.server import server as srv

        with (
            patch(
                "loctran.server.server.check_ollama_connection",
                side_effect=Exception("no"),
            ),
            patch("loctran.server.server.time.sleep"),
            patch("loctran.server.server.subprocess.Popen") as mock_popen,
        ):
            mock_popen.return_value.pid = 12345
            srv._start_ollama_if_needed()
        assert srv.ollama_was_preexisting is False
        mock_popen.assert_called_once()


class TestViewEndpoints:
    def test_view_result_file_unknown_job(self, client):
        resp = client.get("/view/no-such-job/index.html")
        assert resp.status_code == 404

    def test_view_result_file_serves_file(self, client, tmp_path):
        from loctran.server import server as srv

        html = tmp_path / "out.html"
        html.write_text("<html>ok</html>")
        job_id = "view-test-job"
        srv.jobs[job_id] = {
            "id": job_id,
            "filename": "x.pdf",
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view/{job_id}/out.html")
            assert resp.status_code == 200
        finally:
            srv.jobs.pop(job_id, None)

    def test_view_result_file_path_traversal_blocked(self, client, tmp_path):
        from loctran.server import server as srv

        job_id = "traversal-test"
        srv.jobs[job_id] = {
            "id": job_id,
            "filename": "x.pdf",
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view/{job_id}/../../../etc/passwd")
            assert resp.status_code in (403, 404)
        finally:
            srv.jobs.pop(job_id, None)

    def test_view_result_single_file_unknown_job(self, client):
        resp = client.get("/view_file/no-job/result.html")
        assert resp.status_code == 404

    def test_api_models_returns_list(self, client):

        mock_model = MagicMock()
        mock_model.model = "qwen2.5:7b"
        mock_response = MagicMock()
        mock_response.models = [mock_model]
        with patch("loctran.server.server.__import__", create=True):
            with patch.dict(
                "sys.modules",
                {"ollama": MagicMock(list=MagicMock(return_value=mock_response))},
            ):
                resp = client.get("/api/models")
        assert resp.status_code == 200

    def test_open_output_folder_unknown_job(self, client):
        resp = client.post("/open_output_folder/no-such-job")
        assert resp.status_code == 404

    def test_open_output_folder_valid_job(self, client, tmp_path):
        from loctran.server import server as srv

        job_id = "open-folder-test"
        srv.jobs[job_id] = {
            "id": job_id,
            "filename": "x.pdf",
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            with patch("loctran.server.server.subprocess.run"):
                resp = client.post(f"/open_output_folder/{job_id}")
            assert resp.status_code == 200
        finally:
            srv.jobs.pop(job_id, None)


class _DummyPendingTask:
    def __init__(self):
        self.cancel_called = False

    def done(self):
        return False

    def cancel(self):
        self.cancel_called = True


class _CapturedTask:
    def __init__(self, coro):
        self.coro = coro
        self.cancel_called = False

    def done(self):
        return False

    def cancel(self):
        self.cancel_called = True


class _FakeDisconnectWebSocket:
    async def accept(self):
        return None

    async def receive_text(self):
        raise WebSocketDisconnect(code=1001)


class TestDesktopHeartbeatShutdown:
    def test_disconnect_schedules_delayed_shutdown_and_requests_exit(self):
        from loctran.server import server as srv

        ws = _FakeDisconnectWebSocket()
        scheduled = []

        def _capture_task(coro):
            task = _CapturedTask(coro)
            scheduled.append(task)
            return task

        original_grace = srv.GRACE_PERIOD
        original_server_instance = srv._server_instance
        original_pending = srv._pending_shutdown_task
        original_connections = set(srv.active_connections)

        srv.GRACE_PERIOD = 0
        srv._pending_shutdown_task = None
        srv.active_connections.clear()
        srv.SHUTDOWN_EVENT.clear()

        mock_server = MagicMock()
        mock_server.should_exit = False
        srv._server_instance = mock_server

        try:
            with (
                patch("loctran.server.server._desktop_mode_enabled", return_value=True),
                patch(
                    "loctran.server.server.asyncio.create_task",
                    side_effect=_capture_task,
                ),
                patch.object(srv, "DIALOG_OPEN", False),
            ):
                asyncio.run(srv.websocket_heartbeat(ws))
                assert len(scheduled) == 1
                # Execute the captured delayed shutdown coroutine while desktop mode is enabled.
                asyncio.run(scheduled[0].coro)

            assert srv.SHUTDOWN_EVENT.is_set() is True
            assert mock_server.should_exit is True
        finally:
            for task in scheduled:
                coro = getattr(task, "coro", None)
                if coro is not None:
                    with suppress(Exception):
                        coro.close()
            srv.GRACE_PERIOD = original_grace
            srv._server_instance = original_server_instance
            srv._pending_shutdown_task = original_pending
            srv.active_connections.clear()
            srv.active_connections.update(original_connections)
            srv.SHUTDOWN_EVENT.clear()

    def test_new_heartbeat_connection_cancels_pending_shutdown(self):
        from loctran.server import server as srv

        ws = _FakeDisconnectWebSocket()
        original_pending = srv._pending_shutdown_task
        original_connections = set(srv.active_connections)
        pending = _DummyPendingTask()

        srv._pending_shutdown_task = pending
        srv.active_connections.clear()

        try:
            with (
                patch(
                    "loctran.server.server._desktop_mode_enabled", return_value=False
                ),
                patch.object(srv, "DIALOG_OPEN", False),
            ):
                asyncio.run(srv.websocket_heartbeat(ws))

            assert pending.cancel_called is True
            assert srv._pending_shutdown_task is None
        finally:
            srv._pending_shutdown_task = original_pending
            srv.active_connections.clear()
            srv.active_connections.update(original_connections)


class TestSanitizeFilename:
    """F4.6: _sanitize_filename strips path traversal and unsafe chars."""

    def test_strips_directory_components(self):
        from loctran.server.server import _sanitize_filename

        assert _sanitize_filename("../../etc/passwd") == "passwd"

    def test_replaces_unsafe_chars(self):
        from loctran.server.server import _sanitize_filename

        result = _sanitize_filename("my file (1).pdf")
        assert " " not in result
        assert "(" not in result
        assert result.endswith(".pdf")

    def test_empty_name_returns_upload(self):
        from loctran.server.server import _sanitize_filename

        assert _sanitize_filename("") == "upload"

    def test_safe_name_unchanged(self):
        from loctran.server.server import _sanitize_filename

        assert _sanitize_filename("report-2026.pdf") == "report-2026.pdf"


class TestChooseFolderFixedPrompt:
    """F4.8: choose_folder uses a fixed server-side prompt; ignores client input."""

    def test_prompt_param_not_injected_into_applescript(self):
        import sys

        if sys.platform != "darwin":
            pytest.skip("AppleScript only on macOS")

        injected = "$(rm -rf /)"
        captured = {}

        def fake_check_output(cmd, **kw):
            captured["cmd"] = cmd
            return b"/Users/test/Documents\n"

        with (
            patch("loctran.server.store.init_db"),
            patch("loctran.server.store.list_active_jobs", return_value=[]),
            patch("loctran.server.server.check_ai_engine"),
            patch(
                "loctran.server.server.subprocess.check_output",
                side_effect=fake_check_output,
            ),
        ):
            from fastapi.testclient import TestClient

            from loctran.server.server import app

            with TestClient(app) as c:
                c.get(f"/choose_folder?prompt={injected}")

        script = " ".join(captured.get("cmd", []))
        assert injected not in script
        assert "Choose output folder" in script


class TestRoleFilteredModels:
    """F5.5: /api/models?role= filters vision vs translation models."""

    def _make_fake_list(self, names):
        m = MagicMock()
        items = []
        for n in names:
            item = MagicMock()
            item.model = n
            items.append(item)
        m.models = items
        return m

    def test_role_vision_returns_only_vision_models(self, client):
        fake = self._make_fake_list(["llava:7b", "qwen2.5:3b", "moondream:latest"])
        with patch("ollama.list", return_value=fake):
            resp = client.get("/api/models?role=vision")
        assert resp.status_code == 200
        names = [m["name"] for m in resp.json()["models"]]
        assert "llava:7b" in names
        assert "moondream:latest" in names
        assert "qwen2.5:3b" not in names

    def test_role_translation_excludes_vision_models(self, client):
        fake = self._make_fake_list(["llava:7b", "qwen2.5:3b", "gemma3:4b"])
        with patch("ollama.list", return_value=fake):
            resp = client.get("/api/models?role=translation")
        assert resp.status_code == 200
        names = [m["name"] for m in resp.json()["models"]]
        assert "llava:7b" not in names
        assert "qwen2.5:3b" in names
        assert "gemma3:4b" in names

    def test_no_role_returns_all_models(self, client):
        fake = self._make_fake_list(["llava:7b", "qwen2.5:3b"])
        with patch("ollama.list", return_value=fake):
            resp = client.get("/api/models")
        assert resp.status_code == 200
        names = [m["name"] for m in resp.json()["models"]]
        assert len(names) == 2


class TestCleanupStaleUploads:
    def test_removes_old_files(self, tmp_path):
        from loctran.server import server as srv

        old = tmp_path / "old.pdf"
        old.write_bytes(b"%PDF")
        import os

        os.utime(old, (0, 0))
        new = tmp_path / "new.pdf"
        new.write_bytes(b"%PDF")

        with patch.object(srv, "UPLOAD_DIR", tmp_path):
            srv._cleanup_stale_uploads(max_age_seconds=86400)

        assert not old.exists()
        assert new.exists()

    def test_handles_permission_error(self, tmp_path):
        from loctran.server import server as srv

        f = tmp_path / "locked.pdf"
        f.write_bytes(b"%PDF")
        import os

        os.utime(f, (0, 0))

        with (
            patch.object(srv, "UPLOAD_DIR", tmp_path),
            patch("pathlib.Path.unlink", side_effect=PermissionError("denied")),
        ):
            srv._cleanup_stale_uploads(max_age_seconds=86400)


class TestReportOcrFallbacks:
    def test_counts_fallback_segments(self, tmp_path):
        from loctran.server import server as srv

        data = [
            {
                "segments": [
                    {"method": "AI OCR", "ai_ocr_fallback": True},
                    {"method": "AI OCR", "ai_ocr_fallback": False},
                    {"method": "Tesseract"},
                ]
            }
        ]
        (tmp_path / "input_data.json").write_text(json.dumps(data))
        job_id = "fallback-test"
        srv.jobs[job_id] = {"id": job_id, "status": "extracting"}
        progress_calls = []
        try:
            srv._report_ocr_fallbacks(
                tmp_path, job_id, lambda m, p: progress_calls.append((m, p))
            )
            assert srv.jobs[job_id]["ocr_fallback_count"] == 1
            assert len(progress_calls) == 1
        finally:
            srv.jobs.pop(job_id, None)

    def test_handles_missing_json(self, tmp_path):
        from loctran.server import server as srv

        srv._report_ocr_fallbacks(tmp_path, "nojob", lambda m, p: None)


class TestCancelJob:
    def test_cancel_queued_job(self, client):
        from loctran.server import server as srv

        job_id = "cancel-me"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "message": "",
            "created_at": time.time(),
        }
        try:
            with patch("loctran.server.server.upsert_job"):
                resp = client.post(f"/cancel/{job_id}")
            assert resp.status_code == 200
            assert resp.json()["status"] == "cancel_requested"
        finally:
            srv.jobs.pop(job_id, None)

    def test_cancel_completed_job_is_noop(self, client):
        from loctran.server import server as srv

        job_id = "already-done"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "message": "",
            "created_at": time.time(),
        }
        try:
            resp = client.post(f"/cancel/{job_id}")
            assert resp.status_code == 200
            assert resp.json()["status"] == "already_terminal"
        finally:
            srv.jobs.pop(job_id, None)

    def test_cancel_unknown_job_404(self, client):
        resp = client.post("/cancel/nonexistent-id")
        assert resp.status_code == 404


class TestPipelineCancellation:
    def test_cancel_before_extraction(self, tmp_path):
        from loctran.server import server as srv

        job_id = "cancel-pre-extract"
        f = tmp_path / "in.pdf"
        f.write_bytes(b"%PDF-1.4")
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        srv._cancel_requested.add(job_id)
        try:
            with patch("loctran.server.server.upsert_job"):
                srv.run_pipeline(job_id, f, "French", "qwen2.5:7b", "in.pdf", tmp_path)
            assert srv.jobs[job_id]["status"] == "cancelled"
        finally:
            srv.jobs.pop(job_id, None)
            srv._cancel_requested.discard(job_id)

    def test_cancel_between_stages(self, tmp_path):
        from loctran.server import server as srv

        job_id = "cancel-mid"
        f = tmp_path / "in.pdf"
        f.write_bytes(b"%PDF-1.4")
        doc_dir = tmp_path / "output"
        doc_dir.mkdir()
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }

        def add_cancel(*a, **kw):
            srv._cancel_requested.add(job_id)
            return doc_dir

        try:
            with (
                patch("loctran.server.server.process_file", side_effect=add_cancel),
                patch("loctran.server.server.upsert_job"),
            ):
                srv.run_pipeline(job_id, f, "French", "qwen2.5:7b", "in.pdf", tmp_path)
            assert srv.jobs[job_id]["status"] == "cancelled"
        finally:
            srv.jobs.pop(job_id, None)
            srv._cancel_requested.discard(job_id)


class TestConversionCancellation:
    def test_cancel_before_compression(self, tmp_path):
        from loctran.server import server as srv

        job_id = "cancel-conv"
        f = tmp_path / "in.pdf"
        f.write_bytes(b"%PDF-1.4")
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        srv._cancel_requested.add(job_id)
        try:
            with patch("loctran.server.server.upsert_job"):
                srv.run_conversion(job_id, f, "in.pdf", "1MB", tmp_path)
            assert srv.jobs[job_id]["status"] == "cancelled"
        finally:
            srv.jobs.pop(job_id, None)
            srv._cancel_requested.discard(job_id)


class TestLifecycleHelpers:
    def test_desktop_mode_enabled(self):
        from loctran.server import server as srv

        with patch.dict("os.environ", {"LOCTRAN_DESKTOP_MODE": "1"}):
            assert srv._desktop_mode_enabled() is True
        with patch.dict("os.environ", {"LOCTRAN_DESKTOP_MODE": "0"}):
            assert srv._desktop_mode_enabled() is False

    def test_has_active_jobs(self):
        from loctran.server import server as srv

        old_jobs = dict(srv.jobs)
        srv.jobs.clear()
        try:
            assert srv._has_active_jobs() is False
            srv.jobs["j1"] = {"status": "translating"}
            assert srv._has_active_jobs() is True
            srv.jobs["j1"]["status"] = "completed"
            assert srv._has_active_jobs() is False
        finally:
            srv.jobs.clear()
            srv.jobs.update(old_jobs)

    def test_has_active_connections(self):
        from loctran.server import server as srv

        old = set(srv.active_connections)
        srv.active_connections.clear()
        try:
            assert srv._has_active_connections() is False
            srv.active_connections.add(MagicMock())
            assert srv._has_active_connections() is True
        finally:
            srv.active_connections.clear()
            srv.active_connections.update(old)

    def test_request_graceful_shutdown(self):
        from loctran.server import server as srv

        srv.SHUTDOWN_EVENT.clear()
        mock_server = MagicMock()
        mock_server.should_exit = False
        old_server = srv._server_instance
        srv._server_instance = mock_server
        try:
            srv.request_graceful_shutdown("test")
            assert srv.SHUTDOWN_EVENT.is_set()
            assert mock_server.should_exit is True
            srv.request_graceful_shutdown("duplicate call")
        finally:
            srv._server_instance = old_server
            srv.SHUTDOWN_EVENT.clear()

    def test_cancel_pending_shutdown_task(self):
        from loctran.server import server as srv

        task = _DummyPendingTask()
        srv._pending_shutdown_task = task
        srv._cancel_pending_shutdown_task()
        assert task.cancel_called
        assert srv._pending_shutdown_task is None

    def test_cleanup_old_jobs_handles_exception(self):
        from loctran.server import server as srv

        with patch(
            "loctran.server.server._store_cleanup", side_effect=RuntimeError("db fail")
        ):
            srv.cleanup_old_jobs()


class TestOllamaStatusEndpoint:
    def test_returns_pull_status(self, client):
        from loctran.server import server as srv

        old = dict(srv._pull_status)
        srv._pull_status.clear()
        srv._pull_status.update({"status": "ready", "detail": "All models ready"})
        try:
            resp = client.get("/api/ollama-status")
            assert resp.status_code == 200
            assert resp.json()["status"] == "ready"
        finally:
            srv._pull_status.clear()
            srv._pull_status.update(old)


class TestPullModelEndpoint:
    def test_pull_model_starts_thread(self, client):
        from loctran.server import server as srv

        old = dict(srv._model_pull_status)
        try:
            with patch("loctran.server.server.threading.Thread"):
                resp = client.post("/api/pull-model", json={"model": "qwen2.5:7b"})
            assert resp.status_code == 200
            assert resp.json()["status"] == "pulling"
        finally:
            srv._model_pull_status.clear()
            srv._model_pull_status.update(old)

    def test_pull_model_missing_field(self, client):
        resp = client.post("/api/pull-model", json={})
        assert resp.status_code == 400

    def test_pull_model_invalid_name(self, client):
        resp = client.post("/api/pull-model", json={"model": "bad model!!"})
        assert resp.status_code == 400

    def test_pull_model_invalid_json(self, client):
        resp = client.post(
            "/api/pull-model",
            content=b"not json",
            headers={"content-type": "application/json"},
        )
        assert resp.status_code == 400

    def test_pull_model_already_pulling(self, client):
        from loctran.server import server as srv

        old = dict(srv._model_pull_status)
        srv._model_pull_status["test-model:latest"] = {
            "status": "pulling",
            "model": "test-model:latest",
        }
        try:
            resp = client.post("/api/pull-model", json={"model": "test-model:latest"})
            assert resp.status_code == 200
            assert resp.json()["status"] == "pulling"
        finally:
            srv._model_pull_status.clear()
            srv._model_pull_status.update(old)


class TestPullStatusEndpoint:
    def test_returns_status_for_known_model(self, client):
        from loctran.server import server as srv

        old = dict(srv._model_pull_status)
        srv._model_pull_status["test:latest"] = {
            "status": "done",
            "model": "test:latest",
        }
        try:
            resp = client.get("/api/pull-status/test:latest")
            assert resp.status_code == 200
            assert resp.json()["status"] == "done"
        finally:
            srv._model_pull_status.clear()
            srv._model_pull_status.update(old)

    def test_returns_unknown_for_missing_model(self, client):
        resp = client.get("/api/pull-status/nonexistent:latest")
        assert resp.status_code == 200
        assert resp.json()["status"] == "unknown"


class TestSetupEndpoints:
    def test_system_check(self, client):
        mock_result = {"all_ok": True, "tesseract": {"installed": True}}
        with patch("loctran.setup_deps.check_all", return_value=mock_result):
            resp = client.get("/api/system-check")
        assert resp.status_code == 200
        assert resp.json()["all_ok"] is True

    def test_setup_progress(self, client):
        resp = client.get("/api/setup/progress")
        assert resp.status_code == 200
        assert "running" in resp.json()

    def test_setup_install_starts(self, client):
        from loctran.server import server as srv

        old = dict(srv._setup_progress)
        srv._setup_progress["running"] = False
        try:
            with (
                patch("loctran.server.server.threading.Thread"),
                patch(
                    "loctran.setup_deps.install_all",
                    return_value={"success": True},
                ),
            ):
                resp = client.post("/api/setup/install", json={"component": "all"})
            assert resp.status_code == 200
            assert resp.json()["started"] is True
        finally:
            srv._setup_progress.clear()
            srv._setup_progress.update(old)

    def test_setup_install_already_running(self, client):
        from loctran.server import server as srv

        old = dict(srv._setup_progress)
        srv._setup_progress["running"] = True
        try:
            resp = client.post("/api/setup/install", json={"component": "all"})
            assert resp.status_code == 200
            assert resp.json()["error"] == "Setup already in progress"
        finally:
            srv._setup_progress.clear()
            srv._setup_progress.update(old)

    def test_setup_install_no_json_body(self, client):
        from loctran.server import server as srv

        old = dict(srv._setup_progress)
        srv._setup_progress["running"] = False
        try:
            with (
                patch("loctran.server.server.threading.Thread"),
                patch(
                    "loctran.setup_deps.install_all",
                    return_value={"success": True},
                ),
            ):
                resp = client.post("/api/setup/install")
            assert resp.status_code == 200
        finally:
            srv._setup_progress.clear()
            srv._setup_progress.update(old)


class TestViewResultSingleFile:
    def test_serves_matching_file(self, client, tmp_path):
        from loctran.server import server as srv

        result_file = tmp_path / "result.pdf"
        result_file.write_bytes(b"%PDF")
        job_id = "single-view"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": str(result_file),
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view_file/{job_id}/result.pdf")
            assert resp.status_code == 200
        finally:
            srv.jobs.pop(job_id, None)

    def test_rejects_wrong_filename(self, client, tmp_path):
        from loctran.server import server as srv

        result_file = tmp_path / "result.pdf"
        result_file.write_bytes(b"%PDF")
        job_id = "single-deny"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": str(result_file),
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view_file/{job_id}/wrong.pdf")
            assert resp.status_code == 403
        finally:
            srv.jobs.pop(job_id, None)

    def test_no_result_path_404(self, client):
        from loctran.server import server as srv

        job_id = "no-result"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": None,
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view_file/{job_id}/out.html")
            assert resp.status_code == 404
        finally:
            srv.jobs.pop(job_id, None)


class TestViewResultFileMissingPath:
    def test_no_result_path_404(self, client):
        from loctran.server import server as srv

        job_id = "no-result-view"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": None,
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view/{job_id}/out.html")
            assert resp.status_code == 404
        finally:
            srv.jobs.pop(job_id, None)

    def test_missing_file_404(self, client, tmp_path):
        from loctran.server import server as srv

        job_id = "missing-file"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view/{job_id}/nonexistent.html")
            assert resp.status_code == 404
        finally:
            srv.jobs.pop(job_id, None)


class TestOpenOutputFolder:
    def test_no_result_path_404(self, client):
        from loctran.server import server as srv

        job_id = "open-no-path"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": None,
            "created_at": time.time(),
        }
        try:
            resp = client.post(f"/open_output_folder/{job_id}")
            assert resp.status_code == 404
        finally:
            srv.jobs.pop(job_id, None)

    def test_handles_subprocess_error(self, client, tmp_path):
        from loctran.server import server as srv

        job_id = "open-fail"
        srv.jobs[job_id] = {
            "id": job_id,
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            with patch(
                "loctran.server.server.subprocess.run",
                side_effect=RuntimeError("no display"),
            ):
                resp = client.post(f"/open_output_folder/{job_id}")
            assert resp.status_code == 200
            assert "error" in resp.json()
        finally:
            srv.jobs.pop(job_id, None)


class TestStartupInfo:
    def test_returns_recommendation(self, client):
        with (
            patch("loctran.server.server.estimate_system_ram_gb", return_value=16.0),
            patch(
                "loctran.server.server.choose_startup_model",
                return_value="qwen2.5:7b",
            ),
            patch("loctran.server.server.should_warn_large_model", return_value=False),
        ):
            resp = client.get("/api/startup-info")
        assert resp.status_code == 200
        assert resp.json()["recommended_model"] == "qwen2.5:7b"
        assert resp.json()["ram_gb"] == 16.0

    # check_ai_engine tests live in test_server_ai_engine.py
    # (isolated from the module-scoped client fixture)


class TestInstallSignalHandlers:
    def test_installs_once(self):
        from loctran.server import server as srv

        old = srv._signal_handlers_installed
        srv._signal_handlers_installed = False
        try:
            with patch("loctran.server.server.signal.signal") as mock_signal:
                srv.install_signal_handlers()
            assert mock_signal.call_count == 2
            assert srv._signal_handlers_installed is True
            with patch("loctran.server.server.signal.signal") as mock_signal2:
                srv.install_signal_handlers()
            mock_signal2.assert_not_called()
        finally:
            srv._signal_handlers_installed = old


class TestStartOllamaEdgeCases:
    def test_ollama_host_set_skips_local(self):
        from loctran.server import server as srv

        with (
            patch(
                "loctran.server.server.check_ollama_connection",
                side_effect=Exception("no"),
            ),
            patch.dict("os.environ", {"OLLAMA_HOST": "http://remote:11434"}),
        ):
            srv._start_ollama_if_needed()

    def test_ollama_binary_not_found(self):
        from loctran.server import server as srv

        with (
            patch(
                "loctran.server.server.check_ollama_connection",
                side_effect=Exception("no"),
            ),
            patch.dict("os.environ", {}, clear=False),
            patch(
                "loctran.server.server.subprocess.Popen",
                side_effect=FileNotFoundError("no ollama"),
            ),
        ):
            old_host = os.environ.pop("OLLAMA_HOST", None)
            try:
                srv._start_ollama_if_needed()
            finally:
                if old_host is not None:
                    os.environ["OLLAMA_HOST"] = old_host

    def test_ollama_reachable_without_model_sets_preexisting(self, monkeypatch):
        """When check_ollama_connection returns False (model missing) but server is up, mark preexisting."""
        from loctran.server import server as srv

        monkeypatch.delenv("OLLAMA_HOST", raising=False)
        orig = srv.ollama_was_preexisting
        srv.ollama_was_preexisting = False
        try:
            with (
                patch(
                    "loctran.server.server.check_ollama_connection",
                    return_value=False,
                ),
                patch(
                    "loctran.server.server.is_ollama_reachable",
                    return_value=True,
                ),
                patch("loctran.server.server.subprocess.Popen") as mock_popen,
            ):
                srv._start_ollama_if_needed()
            assert srv.ollama_was_preexisting is True
            mock_popen.assert_not_called()
        finally:
            srv.ollama_was_preexisting = orig


class TestSecurityContracts:
    def test_process_and_convert_reject_saved_path_outside_upload_dir(
        self, client, tmp_path
    ):
        external = tmp_path / "secret.pdf"
        external.write_bytes(b"%PDF-1.4-secret")

        resp_proc = client.post(
            "/process",
            params={
                "filename": "secret.pdf",
                "saved_path": str(external),
                "lang": "French",
                "model": "qwen2.5:7b",
                "vision_model": "glm-ocr:latest",
            },
        )
        assert resp_proc.status_code == 403
        assert external.exists()

        resp_conv = client.post(
            "/convert",
            params={
                "filename": "secret.pdf",
                "saved_path": str(external),
                "target_size": "1MB",
                "output_format": "pdf",
            },
        )
        assert resp_conv.status_code == 403
        assert external.exists()

    def test_run_pipeline_and_conversion_never_delete_external_files(self, tmp_path):
        from loctran.server import server as srv

        external_pipe = tmp_path / "keep_me_pipe.pdf"
        external_pipe.write_bytes(b"%PDF-1.4")
        out_dir = tmp_path / "out_dir"
        out_dir.mkdir()

        srv.jobs["ext-pipe"] = {
            "id": "ext-pipe",
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": None,
            "created_at": time.time(),
        }
        try:
            with (
                patch("loctran.server.server.process_file", return_value=out_dir),
                patch("loctran.server.server.process_folder"),
            ):
                srv.run_pipeline(
                    "ext-pipe",
                    external_pipe,
                    "French",
                    "qwen2.5:7b",
                    "keep_me_pipe.pdf",
                    out_dir,
                )
            assert external_pipe.exists()
        finally:
            srv.jobs.pop("ext-pipe", None)

        external_conv = tmp_path / "keep_me_conv.pdf"
        external_conv.write_bytes(b"%PDF-1.4")
        srv.jobs["ext-conv"] = {
            "id": "ext-conv",
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": None,
            "created_at": time.time(),
        }
        try:
            with patch(
                "loctran.server.server.compress_file",
                return_value={
                    "original_size": 100,
                    "compressed_size": 80,
                    "output_path": str(out_dir / "keep_me_conv_compressed.pdf"),
                },
            ):
                srv.run_conversion(
                    "ext-conv",
                    external_conv,
                    "keep_me_conv.pdf",
                    "1MB",
                    out_dir,
                )
            assert external_conv.exists()
        finally:
            srv.jobs.pop("ext-conv", None)

    def test_csrf_origin_and_sec_fetch_site_protection(self, client):
        pdf_bytes = b"%PDF-1.4\n" + b"0" * 64

        # Cross-origin Origin header rejected on state-changing POST & /choose_folder
        resp_evil_post = client.post(
            "/upload",
            files={"file": ("a.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
            headers={"Origin": "https://evil.example"},
        )
        assert resp_evil_post.status_code == 403

        resp_evil_dialog = client.get(
            "/choose_folder",
            headers={"Origin": "https://evil.example"},
        )
        assert resp_evil_dialog.status_code == 403

        # Sec-Fetch-Site: cross-site rejected on POST & /choose_folder
        resp_cross_post = client.post(
            "/upload",
            files={"file": ("a.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert resp_cross_post.status_code == 403

        resp_cross_dialog = client.get(
            "/choose_folder",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert resp_cross_dialog.status_code == 403

        # Loopback and same-origin requests succeed
        for allowed_origin in (
            "http://testserver",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        ):
            resp_ok = client.post(
                "/upload",
                files={"file": ("ok.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
                headers={"Origin": allowed_origin, "Sec-Fetch-Site": "same-origin"},
            )
            assert resp_ok.status_code == 200

    def test_convert_jobs_isolated_from_view_and_root_output_path_rejected(
        self, client, tmp_path
    ):
        from loctran.server import server as srv

        secret_file = tmp_path / "secret.txt"
        secret_file.write_text("private", encoding="utf-8")
        conv_out = tmp_path / "doc_compressed.pdf"
        conv_out.write_bytes(b"%PDF-1.4")

        job_id = "conv-isolation-job"
        srv.jobs[job_id] = {
            "id": job_id,
            "job_type": "convert",
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            resp = client.get(f"/view/{job_id}/secret.txt")
            assert resp.status_code == 403
        finally:
            srv.jobs.pop(job_id, None)

        # Even without job_type="convert", a file result_path is rejected by /view/
        file_job_id = "file-result-job"
        srv.jobs[file_job_id] = {
            "id": file_job_id,
            "status": "completed",
            "result_path": str(conv_out),
            "created_at": time.time(),
        }
        try:
            resp_file = client.get(f"/view/{file_job_id}/secret.txt")
            assert resp_file.status_code == 403
        finally:
            srv.jobs.pop(file_job_id, None)

        # Root output_path="/" rejected with 400 on /process and /convert
        srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        uploaded = srv.UPLOAD_DIR / "root_test.pdf"
        uploaded.write_bytes(b"%PDF-1.4")

        resp_proc_root = client.post(
            "/process",
            params={
                "filename": "root_test.pdf",
                "saved_path": str(uploaded),
                "lang": "French",
                "model": "qwen2.5:7b",
                "vision_model": "glm-ocr:latest",
                "output_path": "/",
            },
        )
        assert resp_proc_root.status_code == 400

        resp_conv_root = client.post(
            "/convert",
            params={
                "filename": "root_test.pdf",
                "saved_path": str(uploaded),
                "target_size": "1MB",
                "output_format": "pdf",
                "output_path": "/",
            },
        )
        assert resp_conv_root.status_code == 400

    def test_security_headers_and_csp(self, client, tmp_path):
        from loctran.server import server as srv

        resp_root = client.get("/")
        assert resp_root.status_code == 200
        assert resp_root.headers["X-Content-Type-Options"] == "nosniff"
        assert resp_root.headers["X-Frame-Options"] == "SAMEORIGIN"
        assert resp_root.headers["Referrer-Policy"] == "no-referrer"
        csp_root = resp_root.headers["Content-Security-Policy"]
        assert "script-src 'self';" in csp_root
        assert "script-src 'self' 'unsafe-inline'" not in csp_root

        html_out = tmp_path / "translated.html"
        html_out.write_text("<html><body>ok</body></html>", encoding="utf-8")
        job_id = "csp-view-job"
        srv.jobs[job_id] = {
            "id": job_id,
            "job_type": "translate",
            "status": "completed",
            "result_path": str(tmp_path),
            "created_at": time.time(),
        }
        try:
            resp_view = client.get(f"/view/{job_id}/translated.html")
            assert resp_view.status_code == 200
            assert resp_view.headers["X-Content-Type-Options"] == "nosniff"
            assert resp_view.headers["X-Frame-Options"] == "SAMEORIGIN"
            assert resp_view.headers["Referrer-Policy"] == "no-referrer"
            csp_view = resp_view.headers["Content-Security-Policy"]
            assert "script-src 'self' 'unsafe-inline';" in csp_view
        finally:
            srv.jobs.pop(job_id, None)


class TestBackendRegressions:
    def test_multipage_pdf_to_jpg_conversion_serves_zip(self, client, tmp_path):
        import zipfile
        from PIL import Image as PILImage

        from loctran.server import server as srv

        srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        uploaded = srv.UPLOAD_DIR / "multipage.pdf"
        uploaded.write_bytes(b"%PDF-1.4\n" + b"0" * 256)
        out_dir = tmp_path / "conv_out"
        out_dir.mkdir()

        tiny = PILImage.new("RGB", (8, 8), color=(120, 180, 240))
        fake_page = MagicMock()
        fake_bitmap = MagicMock()
        fake_bitmap.to_pil.return_value = tiny
        fake_page.render.return_value = fake_bitmap
        fake_doc = MagicMock()
        fake_doc.__len__ = MagicMock(return_value=3)
        fake_doc.__getitem__ = MagicMock(return_value=fake_page)

        job_id = "multipage-zip-job"
        srv.jobs[job_id] = {
            "id": job_id,
            "job_type": "convert",
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": None,
            "created_at": time.time(),
        }
        try:
            with patch(
                "loctran.server.compress.pdfium.PdfDocument", return_value=fake_doc
            ):
                srv.run_conversion(
                    job_id,
                    uploaded,
                    "deck.pdf",
                    "1MB",
                    out_dir,
                    output_format="jpg",
                )

            job = srv.jobs[job_id]
            assert job["status"] == "completed"
            expected_zip_name = "deck_compressed_pages.zip"
            assert job["result_url"] == f"/view_file/{job_id}/{expected_zip_name}"
            zip_file = out_dir / expected_zip_name
            assert zip_file.exists()
            with zipfile.ZipFile(zip_file, "r") as zf:
                assert len(zf.namelist()) == 3

            resp = client.get(job["result_url"])
            assert resp.status_code == 200
            assert len(resp.content) > 0
        finally:
            srv.jobs.pop(job_id, None)

    def test_mid_pipeline_cancel_during_process_folder_preserves_cancelled(
        self, tmp_path
    ):
        from loctran.server import server as srv

        srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        uploaded = srv.UPLOAD_DIR / "cancel_during_trans.pdf"
        uploaded.write_bytes(b"%PDF-1.4")
        doc_dir = tmp_path / "extracted_doc"
        doc_dir.mkdir()

        job_id = "cancel-during-translate"
        srv.jobs[job_id] = {
            "id": job_id,
            "job_type": "translate",
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": None,
            "created_at": time.time(),
        }

        def cancel_mid_translation(*args, progress_callback=None, cancel_check=None):
            srv._cancel_requested.add(job_id)
            if progress_callback:
                progress_callback("Translating slide 1...", 50)
            if cancel_check:
                assert cancel_check() is True

        try:
            with (
                patch("loctran.server.server.process_file", return_value=doc_dir),
                patch(
                    "loctran.server.server.process_folder",
                    side_effect=cancel_mid_translation,
                ),
            ):
                srv.run_pipeline(
                    job_id,
                    uploaded,
                    "French",
                    "translategemma:4b",
                    "cancel_during_trans.pdf",
                    tmp_path,
                )

            assert srv.jobs[job_id]["status"] == "cancelled"
            assert srv.jobs[job_id]["result_url"] is None
        finally:
            srv.jobs.pop(job_id, None)
            srv._cancel_requested.discard(job_id)

    def test_static_ui_hygiene_and_app_js(self, client):
        from html.parser import HTMLParser

        from loctran.extract import _iso_to_tesseract_lang
        from loctran.server import server as srv

        static_dir = Path(srv.__file__).parent / "static"
        html_text = (static_dir / "index.html").read_text(encoding="utf-8")
        app_js_text = (static_dir / "app.js").read_text(encoding="utf-8")

        void_tags = {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }

        class _HygieneParser(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.stack: list[tuple[str, str | None]] = []
                self.in_script = False
                self.current_script_src: str | None = None
                self.inline_script_chunks: list[str] = []
                self.scripts_without_src = 0
                self.inline_handlers: list[tuple[str, str]] = []
                self.in_source_lang = False
                self.source_lang_values: list[str] = []
                self.found_error_panel = False
                self.found_upload_section = False
                self.error_panel_ancestors: list[str] = []

            def handle_starttag(
                self, tag: str, attrs: list[tuple[str, str | None]]
            ) -> None:
                attr_map = dict(attrs)
                el_id = attr_map.get("id")

                for attr_name, _ in attrs:
                    if attr_name.lower().startswith("on"):
                        self.inline_handlers.append((tag, attr_name))

                if el_id == "upload-section":
                    self.found_upload_section = True
                if el_id == "error-panel":
                    self.found_error_panel = True
                    self.error_panel_ancestors = [
                        aid for _, aid in self.stack if aid is not None
                    ]

                if tag == "script":
                    self.in_script = True
                    self.current_script_src = attr_map.get("src")
                    if not self.current_script_src:
                        self.scripts_without_src += 1

                if tag == "select" and el_id == "source-lang-select":
                    self.in_source_lang = True
                elif tag == "option" and self.in_source_lang:
                    val = attr_map.get("value")
                    if val is not None:
                        self.source_lang_values.append(val)

                if tag not in void_tags:
                    self.stack.append((tag, el_id))

            def handle_endtag(self, tag: str) -> None:
                if tag == "script":
                    self.in_script = False
                    self.current_script_src = None
                if tag == "select" and self.in_source_lang:
                    self.in_source_lang = False
                for idx in range(len(self.stack) - 1, -1, -1):
                    if self.stack[idx][0] == tag:
                        del self.stack[idx:]
                        break

            def handle_data(self, data: str) -> None:
                if self.in_script and data.strip():
                    self.inline_script_chunks.append(data.strip())

        parser = _HygieneParser()
        parser.feed(html_text)

        assert parser.scripts_without_src == 0
        assert parser.inline_script_chunks == []
        assert parser.inline_handlers == []
        assert parser.found_error_panel is True
        assert parser.found_upload_section is True
        assert "upload-section" not in parser.error_panel_ancestors

        assert "auto" in parser.source_lang_values
        assert "fr" in parser.source_lang_values
        assert "ja" in parser.source_lang_values
        assert "French" not in parser.source_lang_values
        assert "Japanese" not in parser.source_lang_values
        for code in parser.source_lang_values:
            if code != "auto":
                assert _iso_to_tesseract_lang(code) is not None, (
                    f"Unmapped source-lang option: {code}"
                )

        assert "innerHTML" not in app_js_text

        resp_js = client.get("/app.js")
        assert resp_js.status_code == 200
        assert "setupWebSocket" in resp_js.text

    def test_macos_appearance_control_muted_palette_and_zero_emojis(self, client):
        import re
        from html.parser import HTMLParser

        from loctran.server import server as srv

        static_dir = Path(srv.__file__).parent / "static"
        html_text = (static_dir / "index.html").read_text(encoding="utf-8")
        css_text = (static_dir / "style.css").read_text(encoding="utf-8")
        app_js_text = (static_dir / "app.js").read_text(encoding="utf-8")
        manifest_text = (static_dir / "manifest.json").read_text(encoding="utf-8")

        class _AppearanceParser(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.html_theme_pref: str | None = None
                self.in_appearance = False
                self.appearance_depth = 0
                self.appearance_role: str | None = None
                self.has_appearance_thumb = False
                self.radios: list[tuple[str | None, str | None]] = []
                self.has_pipeline_stages = False
                self.has_engine_led = False

            def handle_starttag(
                self, tag: str, attrs: list[tuple[str, str | None]]
            ) -> None:
                amap = dict(attrs)
                if tag == "html":
                    self.html_theme_pref = amap.get("data-theme-pref")
                if amap.get("id") == "appearance-control":
                    self.in_appearance = True
                    self.appearance_depth = 1
                    self.appearance_role = amap.get("role")
                elif self.in_appearance:
                    if tag not in {"area", "br", "hr", "img", "input", "link", "meta"}:
                        self.appearance_depth += 1
                    classes = (amap.get("class") or "").split()
                    if "segmented-thumb" in classes:
                        self.has_appearance_thumb = True
                    if amap.get("role") == "radio":
                        self.radios.append(
                            (amap.get("data-theme-opt"), amap.get("aria-checked"))
                        )
                if amap.get("id") == "pipeline-stages":
                    self.has_pipeline_stages = True
                if amap.get("id") == "engine-led":
                    self.has_engine_led = True

            def handle_endtag(self, tag: str) -> None:
                if self.in_appearance and tag not in {
                    "area",
                    "br",
                    "hr",
                    "img",
                    "input",
                    "link",
                    "meta",
                }:
                    self.appearance_depth -= 1
                    if self.appearance_depth <= 0:
                        self.in_appearance = False

        ap = _AppearanceParser()
        ap.feed(html_text)

        # 1. 3-way Light | Dark | System appearance segmented control
        assert ap.html_theme_pref == "system"
        assert ap.appearance_role == "radiogroup"
        assert ap.has_appearance_thumb is True
        assert ap.radios == [
            ("light", "false"),
            ("dark", "false"),
            ("system", "true"),
        ]
        assert ap.has_pipeline_stages is True
        assert ap.has_engine_led is True

        # JS appearance persistence, OS sync, and WAI-ARIA keyboard navigation
        assert "loctran-theme" in app_js_text
        assert "prefers-color-scheme: dark" in app_js_text
        assert "ArrowRight" in app_js_text and "ArrowLeft" in app_js_text
        assert "createElementNS" in app_js_text
        assert "outerHTML" not in app_js_text
        assert "insertAdjacentHTML" not in app_js_text

        # CSS color-scheme, 0.5px Retina hairlines, and reduced-motion support
        assert "color-scheme: light" in css_text
        assert "color-scheme: dark" in css_text
        assert "--hairline: 0.5px" in css_text
        assert "prefers-reduced-motion" in css_text
        assert "https://" not in css_text and "http://" not in css_text

        # 2. Unified logo-purple palette (#27): zero sharp Apple, indigo/navy, or
        # superseded slate-blue / blue-gray hexes from #17
        combined_lower = (
            html_text + "\n" + css_text + "\n" + app_js_text + "\n" + manifest_text
        ).lower()
        banned_hexes = (
            "#007aff",
            "#0a84ff",
            "#30d158",
            "#ff9f0a",
            "#ff453a",
            "#34c759",
            "#ff9500",
            "#ff3b30",
            "#4338ca",
            "#4f46e5",
            "#0b0f19",
            "#44566c",
            "#38485b",
            "#637a94",
            "#7289a3",
            "#f4f5f6",
            "#111315",
            "#17191c",
        )
        for bad_hex in banned_hexes:
            assert bad_hex not in combined_lower, f"Found saturated/stale hex {bad_hex}"

        css_lower = css_text.lower()
        for unified_hex in ("#f5f3f7", "#121016", "#18151e", "#6b5a8e", "#9e8ec2"):
            assert unified_hex in css_lower, (
                f"Missing unified palette hex {unified_hex}"
            )
        assert re.search(r"--accent:\s*#6b5a8e", css_lower)
        assert re.search(r"--accent:\s*#9e8ec2", css_lower)
        assert re.search(r"--bg:\s*#f5f3f7", css_lower)
        assert re.search(r"--bg:\s*#121016", css_lower)

        # WCAG AA --danger-fg on .error-btn-primary & green/grey live LED tokens (#32/#36)
        assert re.search(r"--danger-fg:\s*#faf8fc", css_lower)
        assert len(re.findall(r"--danger-fg:\s*#14111a", css_lower)) >= 2
        assert "var(--danger-fg)" in css_lower
        for led_hex in ("#2ea043", "#3fb950", "#8e8e93", "#7c7c80"):
            assert led_hex in css_lower, f"Missing live/idle LED hex {led_hex}"

        # theme-color meta + manifest synced to the unified palette
        assert 'content="#F5F3F7"' in html_text
        assert "#18151E" in app_js_text and "#F5F3F7" in app_js_text
        manifest = json.loads(manifest_text)
        assert manifest["background_color"].upper() == "#F5F3F7"
        assert manifest["theme_color"].upper() == "#6B5A8E"

        # 3. Zero emojis (numeric entities or Unicode emoji codepoints) across HTML, CSS, JS
        ui_bundle = html_text + "\n" + css_text + "\n" + app_js_text
        for entity in ("&#9989;", "&#10060;", "&#9888;", "&#9898;", "&#9675;"):
            assert entity not in ui_bundle
        assert not re.search(r"&#x1f[0-9a-f]+;", ui_bundle, re.IGNORECASE)
        emoji_re = re.compile(
            "[\U0001f300-\U0001faff\u2705\u274c\u26a0\u26aa\u2b50\u2728]"
        )
        assert emoji_re.search(ui_bundle) is None

        # Static assets served cleanly
        assert client.get("/style.css").status_code == 200
        assert client.get("/manifest.json").status_code == 200

    def test_vector_logo_brand_assets_and_ui_tokens(self, client):
        import xml.etree.ElementTree as ET
        from PIL import Image

        from loctran.server import server as srv

        static_dir = Path(srv.__file__).parent / "static"
        logo_svg_path = static_dir / "logo.svg"
        logo_mark_path = static_dir / "logo-mark.svg"
        logo_png_path = static_dir / "logo.png"

        assert logo_svg_path.is_file()
        assert logo_mark_path.is_file()
        assert logo_png_path.is_file()

        svg_ns = "{http://www.w3.org/2000/svg}"
        banned_svg_tags = {
            f"{svg_ns}text",
            f"{svg_ns}image",
            f"{svg_ns}filter",
            f"{svg_ns}linearGradient",
            f"{svg_ns}radialGradient",
        }

        for svg_path, expect_wordmark in (
            (logo_svg_path, True),
            (logo_mark_path, False),
        ):
            svg_text = svg_path.read_text(encoding="utf-8")
            assert "--logo-ink: #3F3552" in svg_text
            assert "--logo-mesh: #6B5A8E" in svg_text
            assert "prefers-color-scheme: dark" in svg_text
            assert "--logo-ink: #E2DDEC" in svg_text
            assert "--logo-mesh: #9E8EC2" in svg_text

            root = ET.fromstring(svg_text)
            all_tags = {el.tag for el in root.iter()}
            assert not (all_tags & banned_svg_tags)

            circles = list(root.iter(f"{svg_ns}circle"))
            lines = list(root.iter(f"{svg_ns}line"))
            paths = list(root.iter(f"{svg_ns}path"))
            assert len(circles) == 9
            assert len(lines) == 16
            if expect_wordmark:
                # 1 cursive L path + 7 geometric letterform paths (L-O-C-T-R-A-N)
                assert len(paths) == 8
            else:
                assert len(paths) == 1

        # 512x512 RGBA transparent PNG icon with zero outer crop border
        with Image.open(logo_png_path) as im:
            assert im.size == (512, 512)
            assert im.mode == "RGBA"
            for corner in ((0, 0), (511, 0), (0, 511), (511, 511)):
                assert im.getpixel(corner)[3] == 0

        # UI CSS & HTML wire adaptive --logo-ink / --logo-mesh tokens
        html_text = (static_dir / "index.html").read_text(encoding="utf-8")
        css_text = (static_dir / "style.css").read_text(encoding="utf-8").lower()
        assert "loctran-cursive-l" in html_text
        assert "loctran-mesh-nodes" in html_text
        assert "logo-mark.svg" in html_text
        for token in ("#3f3552", "#6b5a8e", "#e2ddec", "#9e8ec2"):
            assert token in css_text

        # Served via FastAPI static mount
        assert client.get("/logo.svg").status_code == 200
        assert client.get("/logo-mark.svg").status_code == 200
        assert client.get("/logo.png").status_code == 200

    def test_background_pull_setup_and_cross_platform_dialogs(self, client, tmp_path):
        import subprocess as sp

        from loctran.server import server as srv

        class _SyncThread:
            def __init__(self, target=None, **_kwargs):
                self._target = target

            def start(self):
                if self._target:
                    self._target()

        # 1. /api/pull-model worker execution (remaining missing -> ready -> failure -> error)
        old_pull = dict(srv._pull_status)
        old_mpull = dict(srv._model_pull_status)
        try:
            srv._pull_status.update(
                {"status": "models_missing", "missing": "qwen2.5:7b,glm-ocr"}
            )
            with (
                patch("loctran.server.server.threading.Thread", _SyncThread),
                patch("loctran.model_policy.pull_model", return_value=True),
            ):
                r1 = client.post("/api/pull-model", json={"model": "qwen2.5:7b"})
                assert r1.status_code == 200
                assert srv._model_pull_status["qwen2.5:7b"]["status"] == "done"
                assert srv._pull_status["missing"] == "glm-ocr"

                r2 = client.post("/api/pull-model", json={"model": "glm-ocr"})
                assert r2.status_code == 200
                assert srv._pull_status["status"] == "ready"
                assert "missing" not in srv._pull_status

            with (
                patch("loctran.server.server.threading.Thread", _SyncThread),
                patch("loctran.model_policy.pull_model", return_value=False),
            ):
                client.post("/api/pull-model", json={"model": "fail:1b"})
                assert srv._model_pull_status["fail:1b"]["status"] == "failed"

            with (
                patch("loctran.server.server.threading.Thread", _SyncThread),
                patch(
                    "loctran.model_policy.pull_model",
                    side_effect=RuntimeError("pull boom"),
                ),
            ):
                client.post("/api/pull-model", json={"model": "err:1b"})
                assert srv._model_pull_status["err:1b"]["status"] == "failed"
        finally:
            srv._pull_status.clear()
            srv._pull_status.update(old_pull)
            srv._model_pull_status.clear()
            srv._model_pull_status.update(old_mpull)

        # 2. /api/setup/install worker execution with progress callback
        old_setup = dict(srv._setup_progress)
        try:
            srv._setup_progress["running"] = False

            def _fake_install(prog):
                prog("Installing...", 50)
                return {"success": True}

            with (
                patch("loctran.server.server.threading.Thread", _SyncThread),
                patch("loctran.setup_deps.install_all", side_effect=_fake_install),
            ):
                rs = client.post("/api/setup/install", json={"component": "all"})
                assert rs.status_code == 200
                assert srv._setup_progress["done"] is True
                assert srv._setup_progress["running"] is False
        finally:
            srv._setup_progress.clear()
            srv._setup_progress.update(old_setup)

        # 3. Cross-platform /choose_folder and /open_output_folder branches
        with (
            patch.object(srv.sys, "platform", "win32"),
            patch(
                "loctran.server.server.subprocess.check_output",
                return_value=b"C:\\Docs\r\n",
            ),
        ):
            assert client.get("/choose_folder").json()["path"] == "C:\\Docs"

        with (
            patch.object(srv.sys, "platform", "linux"),
            patch(
                "loctran.server.server.subprocess.check_output",
                side_effect=[FileNotFoundError(), b"/home/u/Docs\n"],
            ),
        ):
            assert client.get("/choose_folder").json()["path"] == "/home/u/Docs"

        with (
            patch.object(srv.sys, "platform", "linux"),
            patch(
                "loctran.server.server.subprocess.check_output",
                side_effect=FileNotFoundError(),
            ),
        ):
            assert "No dialog tool" in client.get("/choose_folder").json()["error"]

        with (
            patch.object(srv.sys, "platform", "darwin"),
            patch(
                "loctran.server.server.subprocess.check_output",
                side_effect=sp.CalledProcessError(1, "osascript"),
            ),
        ):
            assert client.get("/choose_folder").json()["error"] == "Selection cancelled"

        out_file = tmp_path / "res.pdf"
        out_file.write_bytes(b"%PDF")
        srv.jobs["plat-open"] = {
            "id": "plat-open",
            "status": "completed",
            "result_path": str(out_file),
            "created_at": time.time(),
        }
        try:
            for plat in ("win32", "linux"):
                with (
                    patch.object(srv.sys, "platform", plat),
                    patch("loctran.server.server.subprocess.run") as mock_run,
                ):
                    ro = client.post("/open_output_folder/plat-open")
                    assert ro.status_code == 200
                    mock_run.assert_called_once()
        finally:
            srv.jobs.pop("plat-open", None)


class TestBatchProcessAndConvertEndpoints:
    def _stage_upload(self, srv_mod, name: str, content: bytes) -> Path:
        import uuid

        srv_mod.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        path = srv_mod.UPLOAD_DIR / f"{uuid.uuid4()}_{name}"
        path.write_bytes(content)
        return path

    def test_batch_endpoints_validation_confinement_csrf_and_txt_guard(
        self, client, tmp_path
    ):
        from loctran.server import server as srv

        valid_up = self._stage_upload(srv, "ok.pdf", b"%PDF-1.4\n" + b"0" * 64)
        outside = tmp_path / "outside_secret.pdf"
        outside.write_bytes(b"%PDF-1.4\nsecret")
        txt_up = self._stage_upload(srv, "notes.txt", b"Plain text notes")

        # 1. Empty files -> 400; > 50 files -> 400
        assert (
            client.post(
                "/process/batch",
                json={"files": [], "lang": "French", "model": "translategemma:4b"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/convert/batch",
                json={"files": [], "target_size": "1MB", "output_format": "pdf"},
            ).status_code
            == 400
        )

        too_many = [
            {"filename": f"f{i}.pdf", "saved_path": str(valid_up)} for i in range(51)
        ]
        assert (
            client.post(
                "/process/batch",
                json={
                    "files": too_many,
                    "lang": "French",
                    "model": "translategemma:4b",
                },
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/convert/batch",
                json={"files": too_many, "target_size": "1MB", "output_format": "pdf"},
            ).status_code
            == 400
        )

        # 2. Cross-origin CSRF rejected with 403
        for ep, payload in (
            (
                "/process/batch",
                {
                    "files": [{"filename": "ok.pdf", "saved_path": str(valid_up)}],
                    "lang": "French",
                    "model": "translategemma:4b",
                },
            ),
            (
                "/convert/batch",
                {
                    "files": [{"filename": "ok.pdf", "saved_path": str(valid_up)}],
                    "target_size": "1MB",
                    "output_format": "pdf",
                },
            ),
        ):
            assert (
                client.post(
                    ep, json=payload, headers={"Origin": "https://evil.example"}
                ).status_code
                == 403
            )
            assert (
                client.post(
                    ep, json=payload, headers={"Sec-Fetch-Site": "cross-site"}
                ).status_code
                == 403
            )

        # 3. UPLOAD_DIR confinement checked on EVERY file in batch (403 on 2nd item)
        mixed_files = [
            {"filename": "ok.pdf", "saved_path": str(valid_up)},
            {"filename": "outside.pdf", "saved_path": str(outside)},
        ]
        assert (
            client.post(
                "/process/batch",
                json={
                    "files": mixed_files,
                    "lang": "French",
                    "model": "translategemma:4b",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/convert/batch",
                json={
                    "files": mixed_files,
                    "target_size": "1MB",
                    "output_format": "pdf",
                },
            ).status_code
            == 403
        )
        assert outside.is_file()

        # 4. Missing file -> 400; .txt rejected on /convert/batch with 400
        assert (
            client.post(
                "/process/batch",
                json={
                    "files": [
                        {
                            "filename": "gone.pdf",
                            "saved_path": str(srv.UPLOAD_DIR / "missing.pdf"),
                        }
                    ],
                    "lang": "French",
                    "model": "translategemma:4b",
                },
            ).status_code
            == 400
        )
        r_txt = client.post(
            "/convert/batch",
            json={
                "files": [{"filename": "notes.txt", "saved_path": str(txt_up)}],
                "target_size": "1MB",
                "output_format": "pdf",
            },
        )
        assert r_txt.status_code == 400
        assert "Text (.txt)" in r_txt.json()["detail"]

    def test_process_batch_single_separate_merge_cancel_and_cleanup(
        self, client, tmp_path
    ):
        from loctran.server import server as srv

        out_root = tmp_path / "trans_batch_out"
        out_root.mkdir()

        def _fake_process_file(
            src_path, dest_root, folder_name=None, progress_callback=None, **_kw
        ):
            if progress_callback:
                progress_callback("Extracted", 50)
            stem = folder_name or Path(src_path).stem
            d = Path(dest_root) / stem
            d.mkdir(parents=True, exist_ok=True)
            (d / "input_data.json").write_text(
                json.dumps(
                    [{"slide_num": 1, "image_path": None, "segments": [{"text": "Hi"}]}]
                ),
                encoding="utf-8",
            )
            return d

        def _fake_process_folder(doc_dir, lang, model, progress_callback=None, **_kw):
            if progress_callback:
                progress_callback("Translated", 80)
            (Path(doc_dir) / f"{Path(doc_dir).name}.html").write_text(
                f"<html><body>Translated {Path(doc_dir).name} to {lang}</body></html>",
                encoding="utf-8",
            )

        # 1. Single-file batch delegation (merge=False)
        u_single = self._stage_upload(srv, "solo.pdf", b"%PDF-1.4")
        with (
            patch("loctran.server.server.process_file", side_effect=_fake_process_file),
            patch(
                "loctran.server.server.process_folder", side_effect=_fake_process_folder
            ),
        ):
            r_s = client.post(
                "/process/batch",
                json={
                    "files": [{"filename": "solo.pdf", "saved_path": str(u_single)}],
                    "lang": "French",
                    "model": "translategemma:4b",
                    "output_path": str(out_root),
                    "merge": False,
                },
            )
        assert r_s.status_code == 200
        jid_s = r_s.json()["job_id"]
        assert srv.jobs[jid_s]["status"] == "completed"
        assert srv.jobs[jid_s]["stats"] == {
            "file_count": 1,
            "merged": False,
            "saved_as": "solo",
        }
        assert not u_single.exists()
        assert client.get(srv.jobs[jid_s]["result_url"]).status_code == 200

        # 2. Multi-file separate default (merge=False) with duplicate filenames -> index.html
        u_a1 = self._stage_upload(srv, "dup1.pdf", b"%PDF-1.4")
        u_a2 = self._stage_upload(srv, "dup2.pdf", b"%PDF-1.4")
        with (
            patch("loctran.server.server.process_file", side_effect=_fake_process_file),
            patch(
                "loctran.server.server.process_folder", side_effect=_fake_process_folder
            ),
        ):
            r_sep = client.post(
                "/process/batch",
                json={
                    "files": [
                        {"filename": "deck.pdf", "saved_path": str(u_a1)},
                        {"filename": "deck.pdf", "saved_path": str(u_a2)},
                    ],
                    "lang": "French",
                    "model": "translategemma:4b",
                    "output_path": str(out_root),
                    "merge": False,
                },
            )
        assert r_sep.status_code == 200
        jid_sep = r_sep.json()["job_id"]
        assert srv.jobs[jid_sep]["status"] == "completed"
        assert srv.jobs[jid_sep]["stats"] == {
            "file_count": 2,
            "merged": False,
            "saved_as": "deck_batch",
        }
        assert srv.jobs[jid_sep]["result_url"] == f"/view/{jid_sep}/index.html"
        assert not u_a1.exists() and not u_a2.exists()

        resp_idx = client.get(f"/view/{jid_sep}/index.html")
        assert resp_idx.status_code == 200
        assert "2 documents translated to French" in resp_idx.text
        assert client.get(f"/view/{jid_sep}/deck/deck.html").status_code == 200
        assert client.get(f"/view/{jid_sep}/deck_2/deck_2.html").status_code == 200

        # 3. Multi-file merged mode (merge=True) -> single unified report with clean source_file
        u_m1 = self._stage_upload(srv, "m1.txt", b"Alpha Paris content.")
        u_m2 = self._stage_upload(srv, "m2.txt", b"Bravo Berlin content.")
        with patch(
            "loctran.server.server.process_folder", side_effect=_fake_process_folder
        ):
            r_m = client.post(
                "/process/batch",
                json={
                    "files": [
                        {"filename": "chapter1.txt", "saved_path": str(u_m1)},
                        {"filename": "chapter2.txt", "saved_path": str(u_m2)},
                    ],
                    "lang": "German",
                    "model": "translategemma:4b",
                    "output_path": str(out_root),
                    "merge": True,
                },
            )
        assert r_m.status_code == 200
        jid_m = r_m.json()["job_id"]
        assert srv.jobs[jid_m]["status"] == "completed"
        assert srv.jobs[jid_m]["stats"] == {
            "file_count": 2,
            "merged": True,
            "saved_as": "chapter1_merged",
        }
        assert not u_m1.exists() and not u_m2.exists()
        merged_slides = json.loads(
            (Path(srv.jobs[jid_m]["result_path"]) / "input_data.json").read_text(
                encoding="utf-8"
            )
        )
        assert [s["source_file"] for s in merged_slides] == [
            "chapter1.txt",
            "chapter2.txt",
        ]
        resp_m = client.get(srv.jobs[jid_m]["result_url"])
        assert resp_m.status_code == 200
        assert "chapter1_merged" in resp_m.text

        # Favicon route serves brand icon with 200 (zero console 404s on generated reports)
        resp_fav = client.get("/favicon.ico")
        assert resp_fav.status_code == 200
        assert resp_fav.headers.get("content-type", "").startswith("image/")
        assert len(resp_fav.content) > 100

        # 4. Cooperative cancellation in run_batch_pipeline still cleans staged uploads
        u_c1 = self._stage_upload(srv, "c1.pdf", b"%PDF-1.4")
        u_c2 = self._stage_upload(srv, "c2.pdf", b"%PDF-1.4")
        cancel_jid = "batch-trans-cancel"
        srv.jobs[cancel_jid] = {
            "id": cancel_jid,
            "job_type": "translate",
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": None,
            "created_at": time.time(),
        }
        srv._cancel_requested.add(cancel_jid)
        srv.run_batch_pipeline(
            cancel_jid,
            [(u_c1, "c1.pdf"), (u_c2, "c2.pdf")],
            "French",
            "translategemma:4b",
            out_root,
            merge=False,
        )
        assert srv.jobs[cancel_jid]["status"] == "cancelled"
        assert not u_c1.exists() and not u_c2.exists()

    def test_convert_batch_single_separate_merge_cancel_and_cleanup(
        self, client, tmp_path
    ):
        import zipfile
        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server import server as srv

        out_root = tmp_path / "conv_batch_out"
        out_root.mkdir()

        def _stage_img(name: str, size: tuple[int, int] = (100, 140)) -> Path:
            buf = io.BytesIO()
            fmt = "PNG" if name.endswith(".png") else "JPEG"
            PILImage.new("RGB", size, (110, 150, 190)).save(buf, fmt)
            return self._stage_upload(srv, name, buf.getvalue())

        # 1. Single-file /convert/batch
        c1 = _stage_img("single.jpg")
        r_single = client.post(
            "/convert/batch",
            json={
                "files": [{"filename": "single.jpg", "saved_path": str(c1)}],
                "target_size": "500KB",
                "output_format": "pdf",
                "output_path": str(out_root),
                "merge": False,
            },
        )
        assert r_single.status_code == 200
        jid_1 = r_single.json()["job_id"]
        assert srv.jobs[jid_1]["status"] == "completed"
        assert srv.jobs[jid_1]["stats"]["file_count"] == 1
        assert srv.jobs[jid_1]["stats"]["merged"] is False
        assert not c1.exists()
        assert client.get(srv.jobs[jid_1]["result_url"]).content[:4] == b"%PDF"

        # 2. Multi-file separate default (merge=False) -> _converted_batch.zip
        s1 = _stage_img("page_a.jpg", (90, 110))
        s2 = _stage_img("page_b.png", (120, 130))
        r_sep = client.post(
            "/convert/batch",
            json={
                "files": [
                    {"filename": "page_a.jpg", "saved_path": str(s1)},
                    {"filename": "page_b.png", "saved_path": str(s2)},
                ],
                "target_size": "500KB",
                "output_format": "pdf",
                "output_path": str(out_root),
                "merge": False,
            },
        )
        assert r_sep.status_code == 200
        jid_sep = r_sep.json()["job_id"]
        assert srv.jobs[jid_sep]["status"] == "completed"
        assert srv.jobs[jid_sep]["stats"]["file_count"] == 2
        assert srv.jobs[jid_sep]["stats"]["merged"] is False
        assert not s1.exists() and not s2.exists()

        # /view/ remains blocked (403) for convert batch jobs; /view_file/ serves the ZIP
        assert client.get(f"/view/{jid_sep}/page_a_compressed.pdf").status_code == 403
        resp_zip = client.get(srv.jobs[jid_sep]["result_url"])
        assert resp_zip.status_code == 200
        with zipfile.ZipFile(io.BytesIO(resp_zip.content), "r") as zf:
            assert set(zf.namelist()) == {
                "page_a_compressed.pdf",
                "page_b_compressed.pdf",
            }

        # 3. Multi-file merged mode (merge=True) -> single 2-page PDF within budget
        m1 = _stage_img("part1.jpg", (100, 120))
        m2 = _stage_img("part2.png", (150, 180))
        r_merge = client.post(
            "/convert/batch",
            json={
                "files": [
                    {"filename": "part1.jpg", "saved_path": str(m1)},
                    {"filename": "part2.png", "saved_path": str(m2)},
                ],
                "target_size": "1MB",
                "output_format": "pdf",
                "output_path": str(out_root),
                "merge": True,
            },
        )
        assert r_merge.status_code == 200
        jid_m = r_merge.json()["job_id"]
        assert srv.jobs[jid_m]["status"] == "completed"
        assert srv.jobs[jid_m]["stats"]["merged"] is True
        assert not m1.exists() and not m2.exists()

        resp_pdf = client.get(srv.jobs[jid_m]["result_url"])
        assert resp_pdf.status_code == 200
        doc = pdfium.PdfDocument(resp_pdf.content)
        try:
            assert len(doc) == 2
        finally:
            doc.close()

        # 4. Mid-run InterruptedError marks batch conversion cancelled & cleans uploads
        k1 = _stage_img("cancel_conv.jpg")
        cancel_jid = "batch-conv-cancel"
        srv.jobs[cancel_jid] = {
            "id": cancel_jid,
            "job_type": "convert",
            "status": "queued",
            "progress": 0,
            "message": "",
            "result_url": None,
            "result_path": None,
            "created_at": time.time(),
        }
        with patch(
            "loctran.server.server.merge_and_compress_files",
            side_effect=InterruptedError("Cancelled"),
        ):
            srv.run_batch_conversion(
                cancel_jid,
                [(k1, "cancel_conv.jpg")],
                "500KB",
                out_root,
                output_format="pdf",
                merge=True,
            )
        assert srv.jobs[cancel_jid]["status"] == "cancelled"
        assert not k1.exists()

    def test_static_ui_multi_file_queue_and_merge_toggle_controls(self):
        from html.parser import HTMLParser

        from loctran.server import server as srv

        static_dir = Path(srv.__file__).parent / "static"
        html_text = (static_dir / "index.html").read_text(encoding="utf-8")
        app_js_text = (static_dir / "app.js").read_text(encoding="utf-8")

        class _QueueDomParser(HTMLParser):
            def __init__(self) -> None:
                super().__init__()
                self.ids: dict[str, dict[str, str | None]] = {}

            def handle_starttag(
                self, tag: str, attrs: list[tuple[str, str | None]]
            ) -> None:
                amap = dict(attrs)
                el_id = amap.get("id")
                if el_id:
                    amap["__tag__"] = tag
                    self.ids[el_id] = amap

        qp = _QueueDomParser()
        qp.feed(html_text)

        assert "file-input" in qp.ids
        assert "multiple" in qp.ids["file-input"]
        for req_id in (
            "add-more-files-btn",
            "file-queue-list",
            "merge-files-row",
            "merge-files-checkbox",
            "merge-files-title",
            "merge-files-subtitle",
            "output-name-row",
            "output-name-input",
            "output-name-ext",
            "output-name-hint",
        ):
            assert req_id in qp.ids, f"Missing UI element #{req_id} in index.html"

        # Merge checkbox is unchecked by default in markup; output-name maxlength=120
        assert "checked" not in qp.ids["merge-files-checkbox"]
        assert qp.ids["output-name-input"].get("maxlength") == "120"

        # App JS wires batch endpoints, Output Name helpers, saved_as, and labels cleanly
        for expected_token in (
            "/process/batch",
            "/convert/batch",
            "Files Separately",
            "Merge & Translate",
            "Merge & Compress to PDF",
            "suggestDefaultStem",
            "syncOutputNameRow",
            "output_name",
            "saved_as",
            "Saved as ",
        ):
            assert expected_token in app_js_text

    def test_custom_output_name_series_defaults_non_overwriting_and_saved_as(
        self, client, tmp_path
    ):
        from PIL import Image as PILImage

        from loctran.server import server as srv

        # 1. Shared numbered-series stem suggestion & custom name cleaning helpers
        assert (
            srv.suggest_output_stem(["invoice_01.pdf", "invoice_02.pdf"]) == "invoice"
        )
        assert srv.suggest_output_stem(["scan-1.jpg", "SCAN-2.jpg"]) == "scan"
        assert (
            srv.suggest_output_stem(["clean_alpha.txt", "clean_bravo.txt"])
            == "clean_alpha"
        )
        assert srv.suggest_output_stem(["ab_1.pdf", "ab_2.pdf"]) == "ab_1"
        assert srv.suggest_output_stem([]) == "document"

        assert srv._clean_custom_output_stem("  Board Deck.pdf ") == "Board_Deck"
        assert srv._clean_custom_output_stem("q4_pack/index.html") == "q4_pack"
        assert srv._clean_custom_output_stem("bundle.ZIP") == "bundle"
        assert srv._clean_custom_output_stem("   ") is None
        assert srv._clean_custom_output_stem(".pdf") is None
        assert srv._clean_custom_output_stem("..") is None

        out_root = tmp_path / "named_outputs"
        out_root.mkdir()

        def _stage_jpg(name: str) -> Path:
            buf = io.BytesIO()
            PILImage.new("RGB", (80, 100), (120, 150, 180)).save(buf, "JPEG")
            return self._stage_upload(srv, name, buf.getvalue())

        # 2. Single-file /convert with custom output_name (strips .pdf, no _compressed, _2 increment)
        for expected_saved in ("ClientPacket.pdf", "ClientPacket_2.pdf"):
            up = _stage_jpg("raw.jpg")
            rc = client.post(
                "/convert",
                params={
                    "filename": "raw.jpg",
                    "saved_path": str(up),
                    "target_size": "500KB",
                    "output_format": "pdf",
                    "output_path": str(out_root),
                    "output_name": "ClientPacket.pdf",
                },
            )
            assert rc.status_code == 200
            j_c = srv.jobs[rc.json()["job_id"]]
            assert j_c["status"] == "completed"
            assert j_c["stats"]["saved_as"] == expected_saved
            assert (out_root / expected_saved).is_file()

        # 3. Single-file /process with custom output_name + _2 increment
        def _fake_pfold(doc_dir, lang, model, **_kw):
            (Path(doc_dir) / f"{Path(doc_dir).name}.html").write_text(
                "<html>ok</html>", encoding="utf-8"
            )

        with patch("loctran.server.server.process_folder", side_effect=_fake_pfold):
            for expected_dir in ("ExecBrief", "ExecBrief_2"):
                up_t = self._stage_upload(srv, "src.txt", b"Paragraph content.")
                rp = client.post(
                    "/process",
                    params={
                        "filename": "src.txt",
                        "saved_path": str(up_t),
                        "lang": "French",
                        "model": "translategemma:4b",
                        "output_path": str(out_root),
                        "output_name": "ExecBrief.html",
                    },
                )
                assert rp.status_code == 200
                j_p = srv.jobs[rp.json()["job_id"]]
                assert j_p["status"] == "completed"
                assert j_p["stats"]["saved_as"] == expected_dir
                assert (out_root / expected_dir).is_dir()

        # 4. Batch /convert/batch: numbered series default + custom exact_zip_stem + merge _2
        s1, s2 = _stage_jpg("invoice_01.jpg"), _stage_jpg("invoice_02.jpg")
        rb_series = client.post(
            "/convert/batch",
            json={
                "files": [
                    {"filename": "invoice_01.jpg", "saved_path": str(s1)},
                    {"filename": "invoice_02.jpg", "saved_path": str(s2)},
                ],
                "target_size": "500KB",
                "output_format": "pdf",
                "output_path": str(out_root),
                "merge": False,
            },
        )
        assert rb_series.status_code == 200
        assert (
            srv.jobs[rb_series.json()["job_id"]]["stats"]["saved_as"]
            == "invoice_converted_batch.zip"
        )

        for expected_zip in ("Q4_Archive.zip", "Q4_Archive_2.zip"):
            z1, z2 = _stage_jpg("a.jpg"), _stage_jpg("b.jpg")
            rb_cz = client.post(
                "/convert/batch",
                json={
                    "files": [
                        {"filename": "a.jpg", "saved_path": str(z1)},
                        {"filename": "b.jpg", "saved_path": str(z2)},
                    ],
                    "target_size": "500KB",
                    "output_format": "pdf",
                    "output_path": str(out_root),
                    "merge": False,
                    "output_name": "Q4_Archive.zip",
                },
            )
            assert rb_cz.status_code == 200
            assert srv.jobs[rb_cz.json()["job_id"]]["stats"]["saved_as"] == expected_zip
            assert (out_root / expected_zip).is_file()

        for expected_mpdf in ("MergedLedger.pdf", "MergedLedger_2.pdf"):
            m1, m2 = _stage_jpg("invoice_01.jpg"), _stage_jpg("invoice_02.jpg")
            rb_cm = client.post(
                "/convert/batch",
                json={
                    "files": [
                        {"filename": "invoice_01.jpg", "saved_path": str(m1)},
                        {"filename": "invoice_02.jpg", "saved_path": str(m2)},
                    ],
                    "target_size": "500KB",
                    "output_format": "pdf",
                    "output_path": str(out_root),
                    "merge": True,
                    "output_name": "MergedLedger.pdf",
                },
            )
            assert rb_cm.status_code == 200
            assert (
                srv.jobs[rb_cm.json()["job_id"]]["stats"]["saved_as"] == expected_mpdf
            )
            assert (out_root / expected_mpdf).is_file()

        # 5. Batch /process/batch: numbered series default + custom separate & merge _2
        with patch("loctran.server.server.process_folder", side_effect=_fake_pfold):
            t1 = self._stage_upload(srv, "l1.txt", b"Lesson one.")
            t2 = self._stage_upload(srv, "l2.txt", b"Lesson two.")
            rt_ser = client.post(
                "/process/batch",
                json={
                    "files": [
                        {"filename": "lesson_01.txt", "saved_path": str(t1)},
                        {"filename": "lesson_02.txt", "saved_path": str(t2)},
                    ],
                    "lang": "French",
                    "model": "translategemma:4b",
                    "output_path": str(out_root),
                    "merge": False,
                },
            )
            assert rt_ser.status_code == 200
            assert (
                srv.jobs[rt_ser.json()["job_id"]]["stats"]["saved_as"] == "lesson_batch"
            )

            for expected_bdir in ("CoursePack", "CoursePack_2"):
                b1 = self._stage_upload(srv, "c1.txt", b"Part one.")
                b2 = self._stage_upload(srv, "c2.txt", b"Part two.")
                rt_cb = client.post(
                    "/process/batch",
                    json={
                        "files": [
                            {"filename": "c1.txt", "saved_path": str(b1)},
                            {"filename": "c2.txt", "saved_path": str(b2)},
                        ],
                        "lang": "French",
                        "model": "translategemma:4b",
                        "output_path": str(out_root),
                        "merge": False,
                        "output_name": "CoursePack/index.html",
                    },
                )
                assert rt_cb.status_code == 200
                assert (
                    srv.jobs[rt_cb.json()["job_id"]]["stats"]["saved_as"]
                    == expected_bdir
                )
                assert (out_root / expected_bdir / "index.html").is_file()

            for expected_mdir in ("FullCourse", "FullCourse_2"):
                u1 = self._stage_upload(srv, "u1.txt", b"Unit one.")
                u2 = self._stage_upload(srv, "u2.txt", b"Unit two.")
                rt_cm = client.post(
                    "/process/batch",
                    json={
                        "files": [
                            {"filename": "u1.txt", "saved_path": str(u1)},
                            {"filename": "u2.txt", "saved_path": str(u2)},
                        ],
                        "lang": "French",
                        "model": "translategemma:4b",
                        "output_path": str(out_root),
                        "merge": True,
                        "output_name": "FullCourse.html",
                    },
                )
                assert rt_cm.status_code == 200
                assert (
                    srv.jobs[rt_cm.json()["job_id"]]["stats"]["saved_as"]
                    == expected_mdir
                )

    def test_positive_only_reduction_stats_and_ui_guard(self, client, tmp_path):
        import io

        import pypdfium2 as pdfium
        from PIL import Image as PILImage

        from loctran.server import server as srv

        # 1. Direct unit tests for _format_reduction: never negative or zero
        assert srv._format_reduction(27_400, 54_400) == ""
        assert srv._format_reduction(10_000, 10_000) == ""
        assert srv._format_reduction(100_000, 99_990) == ""
        assert srv._format_reduction(0, 0) == ""
        assert srv._format_reduction(0, 512) == ""
        assert srv._format_reduction(100_000, 40_000) == "60.0%"

        out_root = tmp_path / "reduction_checks"
        out_root.mkdir(parents=True, exist_ok=True)

        # 2. Single /convert where PDF container bytes >= tiny JPEG bytes -> reduction == ""
        tiny_buf = io.BytesIO()
        tiny_im = PILImage.new("RGB", (16, 16), (120, 150, 180))
        try:
            tiny_im.save(tiny_buf, "JPEG", quality=60)
        finally:
            tiny_im.close()
        tiny_jpg_bytes = tiny_buf.getvalue()

        u_single = self._stage_upload(srv, "tiny.jpg", tiny_jpg_bytes)
        r_single = client.post(
            "/convert",
            params={
                "filename": "tiny.jpg",
                "saved_path": str(u_single),
                "target_size": "1MB",
                "output_format": "pdf",
                "output_path": str(out_root),
            },
        )
        assert r_single.status_code == 200
        j_single = srv.jobs[r_single.json()["job_id"]]
        assert j_single["status"] == "completed"
        assert j_single["stats"]["reduction"] == ""

        # 3. Batch /convert/batch where merged PDF >= sum of tiny JPEGs -> reduction == ""
        u_b1 = self._stage_upload(srv, "tiny_a.jpg", tiny_jpg_bytes)
        u_b2 = self._stage_upload(srv, "tiny_b.jpg", tiny_jpg_bytes)
        r_batch = client.post(
            "/convert/batch",
            json={
                "files": [
                    {"filename": "tiny_a.jpg", "saved_path": str(u_b1)},
                    {"filename": "tiny_b.jpg", "saved_path": str(u_b2)},
                ],
                "target_size": "1MB",
                "output_format": "pdf",
                "output_path": str(out_root),
                "merge": True,
            },
        )
        assert r_batch.status_code == 200
        j_batch = srv.jobs[r_batch.json()["job_id"]]
        assert j_batch["status"] == "completed"
        assert j_batch["stats"]["reduction"] == ""

        # 4. Single /convert where compressed_size < original_size -> positive "XX.X%"
        pdf_buf = io.BytesIO()
        pdoc = pdfium.PdfDocument.new()
        try:
            pdoc.new_page(200, 200)
            pdoc.save(pdf_buf)
        finally:
            pdoc.close()
        bloated_pdf_bytes = pdf_buf.getvalue() + b"\n%" + (b"0" * 40_000)

        u_bloat = self._stage_upload(srv, "bloated.pdf", bloated_pdf_bytes)
        r_pos = client.post(
            "/convert",
            params={
                "filename": "bloated.pdf",
                "saved_path": str(u_bloat),
                "target_size": "10KB",
                "output_format": "pdf",
                "output_path": str(out_root),
            },
        )
        assert r_pos.status_code == 200
        j_pos = srv.jobs[r_pos.json()["job_id"]]
        assert j_pos["status"] == "completed"
        red_val = j_pos["stats"]["reduction"]
        assert red_val.endswith("%")
        assert not red_val.startswith("-")
        assert float(red_val.rstrip("%")) > 0.0

        # 5. Static UI app.js showResult guards against negative / zero stats.reduction
        static_app_js = Path(srv.__file__).resolve().parent / "static" / "app.js"
        app_js_src = static_app_js.read_text(encoding="utf-8")
        show_idx = app_js_src.index("function showResult(")
        show_block = app_js_src[show_idx : show_idx + 2800]
        assert "!rawReduction.startsWith('-')" in show_block
        assert "rawReduction !== '0%'" in show_block
        assert "rawReduction !== '0.0%'" in show_block
        assert "reductionPct > 0" in show_block

    def test_model_catalog_streaming_pull_tesseract_langs_and_ui_setup_downloader(
        self, client
    ):
        import re
        import threading
        import time

        from loctran.server import server as srv

        # 1. GET /api/model-catalog: RAM-aware recommended & normalized installed flags + tesseract_langs
        with (
            patch("loctran.server.server.estimate_system_ram_gb", return_value=8.0),
            patch(
                "loctran.setup_deps.check_tesseract",
                return_value={
                    "installed": True,
                    "detail": "5.5.0",
                    "langs": ["eng", "osd"],
                },
            ),
            patch(
                "loctran.setup_deps.check_ollama",
                return_value={"installed": True, "running": True, "detail": "ok"},
            ),
            patch(
                "loctran.server.server.list_local_models",
                return_value=["translategemma:4b", "glm-ocr"],
            ),
        ):
            r_cat8 = client.get("/api/model-catalog")
        assert r_cat8.status_code == 200
        cat8 = r_cat8.json()
        assert cat8["ram_gb"] == 8.0
        assert cat8["ollama_running"] is True
        assert cat8["tesseract_installed"] is True
        assert cat8["tesseract_langs"] == ["eng", "osd"]
        by_name8 = {p["name"]: p for p in cat8["presets"]}
        assert by_name8["translategemma:4b"]["recommended"] is True
        assert by_name8["translategemma:4b"]["installed"] is True
        assert by_name8["translategemma:12b"]["recommended"] is False
        assert by_name8["translategemma:12b"]["installed"] is False
        assert by_name8["glm-ocr:latest"]["recommended"] is True
        assert by_name8["glm-ocr:latest"]["installed"] is True

        with (
            patch("loctran.server.server.estimate_system_ram_gb", return_value=32.0),
            patch(
                "loctran.setup_deps.check_tesseract",
                return_value={"installed": False, "detail": "no", "langs": []},
            ),
            patch(
                "loctran.setup_deps.check_ollama",
                return_value={"installed": False, "running": False, "detail": "no"},
            ),
        ):
            r_cat32 = client.get("/api/model-catalog")
        assert r_cat32.status_code == 200
        cat32 = r_cat32.json()
        by_name32 = {p["name"]: p for p in cat32["presets"]}
        assert by_name32["translategemma:12b"]["recommended"] is True
        assert by_name32["translategemma:4b"]["recommended"] is False
        assert all(p["installed"] is False for p in cat32["presets"])

        # 2. Streaming POST /api/pull-model + GET /api/pull-status/{model}
        mid_emitted = threading.Event()
        allow_finish = threading.Event()

        def _fake_stream_pull(model_name: str, progress_callback=None) -> bool:
            if progress_callback is not None:
                progress_callback(
                    {
                        "model": model_name,
                        "status": "downloading",
                        "completed": 1_200_000_000,
                        "total": 3_300_000_000,
                        "percent": 36,
                        "detail": f"Downloading {model_name} — 1.1 GB / 3.1 GB (36%)",
                    }
                )
            mid_emitted.set()
            allow_finish.wait(timeout=3.0)
            return True

        saved_global_pull = dict(srv._pull_status)
        srv._model_pull_status.pop("translategemma:4b", None)
        srv._pull_status.update(
            {
                "status": "models_missing",
                "detail": "Missing: translategemma:4b",
                "missing": "translategemma:4b",
            }
        )
        try:
            with patch(
                "loctran.model_policy.pull_model", side_effect=_fake_stream_pull
            ):
                rp = client.post("/api/pull-model", json={"model": "translategemma:4b"})
                assert rp.status_code == 200
                assert mid_emitted.wait(timeout=2.0)

                mid_st = client.get("/api/pull-status/translategemma:4b").json()
                assert mid_st["status"] == "pulling"
                assert mid_st["percent"] == 36
                assert mid_st["completed"] == 1_200_000_000
                assert mid_st["total"] == 3_300_000_000
                assert "36%" in mid_st["detail"]

                # Duplicate POST while pulling returns current in-flight state idempotently
                rp_dup = client.post(
                    "/api/pull-model", json={"model": "translategemma:4b"}
                )
                assert rp_dup.status_code == 200
                assert rp_dup.json()["status"] == "pulling"

                allow_finish.set()
                for _ in range(40):
                    done_st = client.get("/api/pull-status/translategemma:4b").json()
                    if done_st.get("status") == "done":
                        break
                    time.sleep(0.02)
                assert done_st["status"] == "done"
                assert done_st["percent"] == 100
                assert done_st["completed"] == 3_300_000_000
                assert done_st["total"] == 3_300_000_000
                assert srv._pull_status["status"] == "ready"
                assert "missing" not in srv._pull_status
        finally:
            allow_finish.set()
            srv._model_pull_status.pop("translategemma:4b", None)
            srv._pull_status.clear()
            srv._pull_status.update(saved_global_pull)

        # 3. POST /api/setup/install {component: "tesseract-langs"}
        srv._setup_progress["running"] = False
        with patch(
            "loctran.setup_deps.install_tesseract_langs",
            return_value={
                "success": True,
                "detail": "Installed tesseract-lang via Homebrew",
            },
        ) as mock_inst_langs:
            r_inst = client.post(
                "/api/setup/install", json={"component": "tesseract-langs"}
            )
            assert r_inst.status_code == 200
            assert r_inst.json() == {
                "started": True,
                "component": "tesseract-langs",
            }
            for _ in range(40):
                sp = client.get("/api/setup/progress").json()
                if sp.get("done") is True and not sp.get("running"):
                    break
                time.sleep(0.02)
            assert sp["done"] is True
            assert sp["percent"] == 100
            assert sp["result"]["success"] is True
            mock_inst_langs.assert_called_once()

        # 4. Static UI DOM & JS assertions (#183)
        static_dir = Path(srv.__file__).resolve().parent / "static"
        html_src = (static_dir / "index.html").read_text(encoding="utf-8")
        js_src = (static_dir / "app.js").read_text(encoding="utf-8")

        for dom_id in (
            "toolbar-setup-btn",
            "toolbar-setup-dot",
            "si-tesseract-langs",
            "tesseract-status",
            "open-model-manager-btn",
            "model-manager-panel",
            "custom-model-input",
            "model-pull-progress",
        ):
            assert f'id="{dom_id}"' in html_src, f"Missing #{dom_id} in index.html"

        assert 'data-comp="tesseract-langs"' in html_src
        for js_token in (
            "toolbar-setup-btn",
            "toolbar-setup-dot",
            "tesseract-langs",
            "tesseract-status",
            "open-model-manager-btn",
            "model-manager-panel",
            "custom-model-input",
            "model-pull-progress",
            "/api/model-catalog",
        ):
            assert js_token in js_src, f"Missing {js_token} wiring in app.js"

        for forbidden_sink in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert forbidden_sink not in js_src

        assert not re.search(r"\bon[a-z]+\s*=", html_src, re.IGNORECASE)
        emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
        assert not emoji_re.search(html_src)
        assert not emoji_re.search(js_src)

    def test_cache_control_revalidation_asset_versioning_and_setup_modal_ui(
        self, client, tmp_path
    ):
        import re
        import sys

        if sys.version_info >= (3, 11):
            import tomllib
        else:
            import tomli as tomllib  # type: ignore[no-redef]

        import loctran
        from loctran.server import server as srv

        # 1. Cache-Control: no-cache only on UI shell + script/stylesheet/manifest routes
        for revalidate_path in (
            "/",
            "/index.html",
            "/app.js",
            "/style.css",
            "/manifest.json",
        ):
            r_rv = client.get(revalidate_path)
            assert r_rv.status_code == 200, revalidate_path
            assert r_rv.headers.get("cache-control") == "no-cache", revalidate_path

        for plain_path in ("/logo.png", "/health"):
            r_plain = client.get(plain_path)
            assert r_plain.status_code == 200, plain_path
            assert "cache-control" not in r_plain.headers, plain_path

        # Query-string cache-busted URLs map to the same static files
        assert client.get("/app.js?v=0.1.8").status_code == 200
        assert client.get("/style.css?v=0.1.8").status_code == 200

        view_dir = tmp_path / "view_job_dir"
        view_dir.mkdir()
        (view_dir / "report.html").write_text("<html>ok</html>", encoding="utf-8")
        view_jid = "cache-view-job"
        srv.jobs[view_jid] = {
            "id": view_jid,
            "job_type": "translate",
            "status": "completed",
            "result_path": str(view_dir),
            "created_at": time.time(),
        }
        try:
            r_view = client.get(f"/view/{view_jid}/report.html")
            assert r_view.status_code == 200
            assert "cache-control" not in r_view.headers
        finally:
            srv.jobs.pop(view_jid, None)

        # 2. index.html cache-busting ?v= versions equal pyproject.toml / loctran.__version__
        static_dir = Path(srv.__file__).resolve().parent / "static"
        html_src = (static_dir / "index.html").read_text(encoding="utf-8")
        js_src = (static_dir / "app.js").read_text(encoding="utf-8")

        css_versions = re.findall(r'href="style\.css\?v=([^"]+)"', html_src)
        js_versions = re.findall(r'src="app\.js\?v=([^"]+)"', html_src)
        assert css_versions and js_versions
        assert set(css_versions) == set(js_versions) == {loctran.__version__}

        pyproject_path = Path(loctran.__file__).resolve().parent.parent / (
            "pyproject.toml"
        )
        if pyproject_path.is_file():
            py_ver = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))[
                "project"
            ]["version"]
            assert set(css_versions) == {py_ver}

        # 3. Setup modal UI: shortcut button, title switch, failure message, silent re-check
        assert 'id="setup-open-models-btn"' in html_src
        assert 'id="setup-wizard-title">First-Run Setup<' in html_src
        assert "setup-open-models-btn" in js_src
        assert "'First-Run Setup'" in js_src
        assert "'System Setup'" in js_src
        assert (
            "Could not query local server (/api/system-check). "
            "Restart loctran in your terminal and click Re-check." in js_src
        )
        assert "setupCheck('silent')" in js_src
        for forbidden_sink in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
            assert forbidden_sink not in js_src
