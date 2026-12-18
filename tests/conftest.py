# Loctran — Private AI PDF Translator
# Copyright (C) 2026 Anzal K Shahul
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared pytest fixtures for 100% hermetic filesystem and database isolation."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterator

import pytest

_SESSION_HOME: Path | None = None
_ORIG_ENV: dict[str, str | None] = {}
_ORIG_PATH_HOME = Path.home
_REAL_STORE_INIT_DB = None


def pytest_configure(config: pytest.Config) -> None:
    """Redirect HOME and LOCTRAN_HOME before collection and module-scoped fixtures."""
    global _SESSION_HOME, _REAL_STORE_INIT_DB
    _SESSION_HOME = Path(tempfile.mkdtemp(prefix="loctran_pytest_session_"))
    session_loctran = _SESSION_HOME / ".loctran"
    for key in ("HOME", "USERPROFILE", "LOCTRAN_HOME"):
        _ORIG_ENV[key] = os.environ.get(key)
    os.environ["HOME"] = str(_SESSION_HOME)
    os.environ["USERPROFILE"] = str(_SESSION_HOME)
    os.environ["LOCTRAN_HOME"] = str(session_loctran)
    session_home = _SESSION_HOME
    Path.home = classmethod(lambda cls: session_home)  # type: ignore[method-assign,assignment]

    from loctran.server import store

    _REAL_STORE_INIT_DB = store.init_db


def pytest_unconfigure(config: pytest.Config) -> None:
    """Restore original environment and remove session temp directory."""
    global _SESSION_HOME
    Path.home = _ORIG_PATH_HOME  # type: ignore[method-assign]
    for key, val in _ORIG_ENV.items():
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val
    if _SESSION_HOME is not None:
        shutil.rmtree(_SESSION_HOME, ignore_errors=True)
        _SESSION_HOME = None


@pytest.fixture(autouse=True)
def isolated_loctran_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """Isolate LOCTRAN_HOME, config, SQLite store, server dirs, and Path.home()."""
    loctran_home = tmp_path / ".loctran"
    loctran_home.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("LOCTRAN_HOME", str(loctran_home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    import loctran.config as cfg
    from loctran.server import store

    monkeypatch.setattr(cfg, "CONFIG_PATH", loctran_home / "config.toml")
    monkeypatch.setattr(store, "DB_PATH", loctran_home / "jobs.db")
    store._cache.clear()
    init_fn = _REAL_STORE_INIT_DB or store.init_db
    init_fn()

    srv = sys.modules.get("loctran.server.server")
    if srv is not None:
        upload_dir = loctran_home / "uploads"
        output_dir = loctran_home / "outputs"
        upload_dir.mkdir(parents=True, exist_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(srv, "LOCTRAN_HOME", loctran_home, raising=False)
        monkeypatch.setattr(srv, "UPLOAD_DIR", upload_dir, raising=False)
        monkeypatch.setattr(srv, "OUTPUT_DIR", output_dir, raising=False)
        srv.jobs.clear()
        srv._cancel_requested.clear()

    yield loctran_home

    if srv is not None:
        srv.jobs.clear()
        srv._cancel_requested.clear()
    store._cache.clear()
