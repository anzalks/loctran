# Contributing to Loctran

Contributions to Loctran are welcome across extraction accuracy, translation prompt routing, compression quality, browser accessibility, packaging, and documentation.

## Contributor License Agreement and Origin Rules

Submitting a pull request signifies acceptance of the project [Contributor License Agreement](CLA.md). Because Loctran is dual-licensed (`AGPL-3.0-or-later` and commercial), you retain copyright to your contribution while granting the maintainer permission to distribute it under both license tracks.

All contributions must also satisfy three compliance rules:

- **Original work and compatible dependencies**: Any new third-party dependency must carry a permissive open-source license compatible with `AGPL-3.0-or-later` (`MIT`, `BSD`, or `Apache-2.0`) and be recorded in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Verified TLS and strict CSP**: Never disable TLS/SSL certificate verification (`verify=False` or `CERT_NONE`) and never introduce external CDN URLs, inline scripts, inline DOM event handlers, or `innerHTML` sinks in Web UI assets.
- **Synthetic test fixtures only**: Never commit real personal documents, personal certificates, or Personally Identifiable Information (PII) in `tests/`, `scripts/`, `docs/`, or `demo/`. Use synthetic generated fixtures (such as `paris_sample_fr.pdf`) exclusively.

## Development Setup

```bash
git clone https://github.com/anzalks/loctran.git
cd loctran
python -m pip install --upgrade pip
pip install -e ".[test,dev,docs]"
pip install ruff mypy
```

## Running Tests and Coverage

Run the hermetic pytest suite from the repository root (`HOME` and `LOCTRAN_HOME` are isolated automatically by `tests/conftest.py`):

```bash
pytest -q
pytest --cov=loctran --cov-fail-under=90 -q
```

## Static Analysis and Formatting

Continuous Integration (CI) enforces `ruff` and `mypy` across Python 3.10 through 3.13 on Linux, macOS, and Windows:

```bash
ruff check loctran/ tests/ scripts/ docs/
ruff format --check loctran/ tests/ scripts/ docs/
mypy loctran/ --ignore-missing-imports
```

## Regenerating Brand Assets, Screenshots, Demo GIF, and Docs

```bash
# Regenerate loctran/server/static/{logo.svg,logo-mark.svg,logo.png}
make logo

# Regenerate docs/screenshots/*.png and demo/loctran_demo.gif via headless Chromium
python -m playwright install chromium
make screenshots
make demo

# Build Sphinx HTML documentation with fail-on-warning (-W) enabled
make docs
```

## Submitting a Pull Request

**Branch naming**

- `fix/<short-description>` for bug fixes
- `feat/<short-description>` for new capabilities
- `docs/<short-description>` for documentation updates
- `test/<short-description>` for test additions

**Pull request checklist**

- [ ] Tests pass (`pytest --cov=loctran --cov-fail-under=90 -q`)
- [ ] Linting and type checks pass (`ruff check`, `ruff format --check`, `mypy`)
- [ ] Documentation builds with zero warnings (`make docs`)
- [ ] `CHANGELOG.md` updated under `## [Unreleased]`
- [ ] `THIRD_PARTY_NOTICES.md` updated if dependencies changed

## Documentation and Discussions

Published documentation lives at [https://loctran.readthedocs.io/en/latest/](https://loctran.readthedocs.io/en/latest/). For open design questions, start a [GitHub Discussion](https://github.com/anzalks/loctran/discussions).
