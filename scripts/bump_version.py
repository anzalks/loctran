#!/usr/bin/env python3
"""Bump package version, commit, tag, and push in one non-interactive flow.

Usage:
    python scripts/bump_version.py 0.1.7

The script:
  1. Validates the version string and that it is greater than the current one.
  2. Runs preflight checks: clean tree, right branch, not behind origin,
     tag doesn't already exist, CHANGELOG has a section for the new version,
     then lint / format / mypy / tests / build validation.
  3. Updates pyproject.toml and version references in README/docs.
     (loctran/__init__.py needs no edit — since 0.1.6 the version is
     single-sourced from package metadata.)
  4. Commits, pushes, tags vX.Y.Z, and pushes the tag — which triggers the
     release pipeline in CI.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?(?:\.dev\d+)?$")
PYPROJECT_VERSION_RE = re.compile(r'^version\s*=\s*"([^"]+)"', flags=re.MULTILINE)
DOCTOR_SAMPLE_RE = re.compile(
    r"loctran-doctor v\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?(?:\.dev\d+)?"
)


def run(cmd: list[str], cwd: Path, capture: bool = False) -> str:
    """Run a shell command and fail fast with context."""
    print("+", " ".join(cmd))
    result = subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=capture, text=capture
    )
    return result.stdout.strip() if capture else ""


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")


def _version_sort_key(version: str) -> tuple:
    """Comparable key for validated version strings (PEP 440 subset)."""
    try:
        from packaging.version import Version

        return (Version(version),)
    except ImportError:
        m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?(?:\.dev(\d+))?$", version)
        assert m is not None  # guaranteed by VERSION_RE
        major, minor, patch = int(m[1]), int(m[2]), int(m[3])
        # A final release sorts after any of its pre-releases
        pre_rank = {"a": 0, "b": 1, "rc": 2, None: 3}[m[4]]
        pre_num = int(m[5]) if m[5] else 0
        dev_rank = 0 if m[6] else 1
        dev_num = int(m[6]) if m[6] else 0
        return (major, minor, patch, pre_rank, pre_num, dev_rank, dev_num)


def get_current_version(pyproject_path: Path) -> str:
    match = PYPROJECT_VERSION_RE.search(read_text(pyproject_path))
    if not match:
        raise RuntimeError(f"Version field not found in {pyproject_path}")
    return match.group(1)


def update_pyproject(pyproject_path: Path, new_version: str) -> None:
    content = read_text(pyproject_path)
    updated = PYPROJECT_VERSION_RE.sub(f'version = "{new_version}"', content, count=1)
    if updated == content:
        raise RuntimeError("pyproject.toml version did not change")
    write_text(pyproject_path, updated)


def update_docs(repo_root: Path, old_version: str, new_version: str) -> list[Path]:
    """Update version references in docs and README.

    Only replaces version strings that appear in pip install commands
    or loctran-doctor sample output — not arbitrary occurrences.
    """
    changed_files: list[Path] = []
    doc_files = [repo_root / "README.md", *sorted((repo_root / "docs").rglob("*.md"))]

    pip_re = re.compile(r"(pip install\s+loctran==)" + re.escape(old_version))
    badge_re = re.compile(r"(loctran[/-])" + re.escape(old_version))

    for path in doc_files:
        if not path.exists():
            continue
        content = read_text(path)
        updated = pip_re.sub(rf"\g<1>{new_version}", content)
        updated = badge_re.sub(rf"\g<1>{new_version}", updated)
        updated = DOCTOR_SAMPLE_RE.sub(f"loctran-doctor v{new_version}", updated)
        if updated != content:
            write_text(path, updated)
            changed_files.append(path)

    security_path = repo_root / "SECURITY.md"
    ver_parts = new_version.split(".")
    if security_path.exists() and len(ver_parts) >= 2:
        sec_line = f"- {ver_parts[0]}.{ver_parts[1]}.x"
        sec_content = read_text(security_path)
        sec_updated = re.sub(
            r"^-\s*\d+\.\d+\.x\b", sec_line, sec_content, count=1, flags=re.MULTILINE
        )
        if sec_updated != sec_content:
            write_text(security_path, sec_updated)
            changed_files.append(security_path)

    return changed_files


def update_static_asset_versions(
    repo_root: Path, old_version: str, new_version: str
) -> list[Path]:
    """Rotate ``style.css?v=`` / ``app.js?v=`` cache-busting query strings.

    Only touches ``loctran/server/static/index.html`` and only replaces the
    exact old version string, so unrelated query parameters stay intact.
    """
    index_html = repo_root / "loctran" / "server" / "static" / "index.html"
    if not index_html.exists():
        return []
    asset_re = re.compile(
        r"((?:style\.css|app\.js)\?v=)" + re.escape(old_version) + r"(?![\w.])"
    )
    content = read_text(index_html)
    updated = asset_re.sub(rf"\g<1>{new_version}", content)
    if updated == content:
        return []
    write_text(index_html, updated)
    return [index_html]


def check_changelog(repo_root: Path, new_version: str) -> Path:
    """Require a CHANGELOG section for the new version before releasing."""
    changelog = repo_root / "CHANGELOG.md"
    if not changelog.exists():
        raise RuntimeError("CHANGELOG.md not found")
    content = read_text(changelog)
    header_re = re.compile(
        r"^##\s*\[?" + re.escape(new_version) + r"\]?\b", flags=re.MULTILINE
    )
    if not header_re.search(content):
        raise RuntimeError(
            f"CHANGELOG.md has no '## {new_version}' section. "
            f"Add release notes for {new_version} first, commit, then re-run."
        )
    return changelog


def preflight_checks(repo_root: Path, branch: str, tag_name: str) -> None:
    """Abort early on dirty tree, wrong branch, stale branch, existing tag,
    or failing checks."""
    status = run(["git", "status", "--porcelain"], cwd=repo_root, capture=True)
    if status:
        raise RuntimeError(
            f"Working tree is not clean. Commit or stash changes first.\n{status}"
        )

    current_branch = run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, capture=True
    )
    if current_branch != branch:
        raise RuntimeError(
            f"Currently on branch '{current_branch}', expected '{branch}'. "
            f"Switch branches or pass --branch {current_branch}."
        )

    # Refuse to release from a branch that is behind origin
    run(["git", "fetch", "origin", branch, "--tags"], cwd=repo_root)
    behind = run(
        ["git", "rev-list", "--count", f"HEAD..origin/{branch}"],
        cwd=repo_root,
        capture=True,
    )
    if behind != "0":
        raise RuntimeError(
            f"Branch '{branch}' is {behind} commit(s) behind origin/{branch}. "
            f"Pull first."
        )

    # Refuse to reuse an existing tag (local or remote)
    if run(["git", "tag", "-l", tag_name], cwd=repo_root, capture=True):
        raise RuntimeError(f"Tag '{tag_name}' already exists. Pick a newer version.")
    remote_tag = run(
        ["git", "ls-remote", "--tags", "origin", tag_name],
        cwd=repo_root,
        capture=True,
    )
    if remote_tag:
        raise RuntimeError(f"Tag '{tag_name}' already exists on origin.")

    print("\n=== Running pre-release checks ===\n")

    py = sys.executable  # always use the interpreter running this script

    print("--- Lint ---")
    run([py, "-m", "ruff", "check", "loctran/"], cwd=repo_root)
    run([py, "-m", "ruff", "format", "--check", "loctran/"], cwd=repo_root)

    print("\n--- Type check ---")
    run([py, "-m", "mypy", "loctran/", "--ignore-missing-imports"], cwd=repo_root)

    print("\n--- Tests ---")
    run(
        [py, "-m", "pytest", "--cov=loctran", "--cov-fail-under=90", "-q"],
        cwd=repo_root,
    )

    if importlib.util.find_spec("sphinx") is not None:
        print("\n--- Docs validation ---")
        with tempfile.TemporaryDirectory(prefix="loctran-docs-") as docs_tmp:
            run(
                [py, "-m", "sphinx", "-E", "-a", "-W", "-b", "html", "docs", docs_tmp],
                cwd=repo_root,
            )

    print("\n--- Build validation ---")
    # Build into a temp dir so stale artifacts in dist/ can't fail the check
    with tempfile.TemporaryDirectory(prefix="loctran-build-") as tmp:
        run([py, "-m", "build", "--outdir", tmp], cwd=repo_root)
        artifacts = sorted(str(p) for p in Path(tmp).iterdir())
        if not artifacts:
            raise RuntimeError("Build produced no artifacts")
        run([py, "-m", "twine", "check", *artifacts], cwd=repo_root)

    print("\n=== All pre-release checks passed ===\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bump loctran version and release tag."
    )
    parser.add_argument(
        "new_version",
        nargs="?",
        default=None,
        help="New version, e.g. 0.1.7 (omit with --release-current)",
    )
    parser.add_argument(
        "--release-current",
        action="store_true",
        help=(
            "Tag and release the version already in pyproject.toml "
            "without bumping anything"
        ),
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Branch to push after commit (default: main)",
    )
    args = parser.parse_args()
    if args.release_current and args.new_version:
        parser.error("Pass either a new version or --release-current, not both.")
    if not args.release_current and not args.new_version:
        parser.error("Pass a new version, or --release-current to tag as-is.")
    return args


def bump_version(
    new_version: str | None, branch: str, release_current: bool = False
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    pyproject_path = repo_root / "pyproject.toml"
    current_version = get_current_version(pyproject_path)

    if release_current:
        new_version = current_version
    else:
        assert new_version is not None  # enforced by parse_args
        if not VERSION_RE.fullmatch(new_version):
            raise ValueError(
                f"Invalid version format '{new_version}'. "
                f"Expected like 0.1.2, 0.1.2a1, 0.1.2b1, or 0.1.2rc1"
            )
        if _version_sort_key(new_version) <= _version_sort_key(current_version):
            raise RuntimeError(
                f"New version {new_version} must be greater than "
                f"current version {current_version}. "
                f"To tag the current version as-is, use --release-current."
            )

    tag_name = f"v{new_version}"

    check_changelog(repo_root, new_version)
    preflight_checks(repo_root, branch, tag_name)

    if not release_current:
        update_pyproject(pyproject_path, new_version)
        changed_docs = update_docs(repo_root, current_version, new_version)
        changed_assets = update_static_asset_versions(
            repo_root, current_version, new_version
        )

        # NOTE: loctran/__init__.py is intentionally not touched — it reads
        # the version from installed package metadata (importlib.metadata).
        files_to_stage = sorted({pyproject_path, *changed_docs, *changed_assets})

        run(
            [
                "git",
                "add",
                *[str(p.relative_to(repo_root)) for p in files_to_stage],
            ],
            cwd=repo_root,
        )
        run(
            ["git", "commit", "-m", f"chore: bump version to {new_version}"],
            cwd=repo_root,
        )

    run(["git", "push", "origin", branch], cwd=repo_root)
    run(["git", "tag", tag_name], cwd=repo_root)
    run(["git", "push", "origin", tag_name], cwd=repo_root)

    if release_current:
        print(f"Tagged current version {new_version} without bumping.")
    else:
        print(f"Version bump complete: {current_version} -> {new_version}")
    print(f"Tag {tag_name} pushed — the CI release pipeline will take it from here.")


def main() -> int:
    args = parse_args()
    try:
        bump_version(args.new_version, args.branch, args.release_current)
    except subprocess.CalledProcessError as err:
        print(f"Command failed with exit code {err.returncode}")
        return err.returncode
    except Exception as err:  # noqa: BLE001
        print(f"Error: {err}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
