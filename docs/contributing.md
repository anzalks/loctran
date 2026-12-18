# Contributing

Contributions to Loctran are welcome across extraction accuracy, translation prompt handling, browser accessibility, packaging, and documentation.

## Contributor License Agreement (CLA)

Submitting a pull request signifies acceptance of the project [Contributor License Agreement](https://github.com/anzalks/loctran/blob/main/CLA.md). Because Loctran is dual-licensed under AGPL-3.0-or-later and a commercial license, contributors retain copyright to their work while granting the maintainer permission to distribute contributions under both license tracks.

## Development Setup

Clone the repository and install Loctran in editable mode with the `test`, `dev`, and `docs` dependency groups:

```bash
git clone https://github.com/anzalks/loctran.git
cd loctran
python -m pip install --upgrade pip
pip install -e ".[test,dev,docs]"
pip install ruff mypy
```

## Running Tests and Coverage

Run the hermetic pytest suite from the repository root. Tests isolate runtime state away from `~/.loctran` and enforce a 90% minimum coverage gate in Continuous Integration (CI).

```bash
pytest -q
pytest --cov=loctran --cov-fail-under=90 -q
```

## Static Analysis and Formatting

CI runs `ruff` for linting and formatting and `mypy` for static type checking across Python 3.10 through 3.13 on Linux, macOS, and Windows:

```bash
ruff check loctran/ tests/ scripts/
ruff format --check loctran/ tests/
mypy loctran/ --ignore-missing-imports
```

## Regenerating Logos, Screenshots, and Documentation

The root `Makefile` defines deterministic targets for vector brand assets, headless Playwright screenshots, demo animations, and strict Sphinx builds (`-W` treats any warning as an error) matching the hosted site at [loctran.readthedocs.io/en/latest/](https://loctran.readthedocs.io/en/latest/):

```bash
# Regenerate loctran/server/static/{logo.svg,logo-mark.svg,logo.png}
make logo

# Regenerate docs/screenshots/*.png via headless Chromium
python -m playwright install chromium
make screenshots

# Build HTML documentation with fail-on-warning enabled
make docs
```

## Pull Request Workflow

Name feature and fix branches by scope:

- `fix/<short-description>` for bug fixes
- `feat/<short-description>` for new capabilities
- `docs/<short-description>` for documentation updates
- `test/<short-description>` for regression or coverage tests

Before opening a pull request against `main`, confirm that `pytest`, `ruff check`, `ruff format --check`, `mypy`, and `make docs` pass locally, and record user-visible changes under `## [Unreleased]` in `CHANGELOG.md`. For open design questions, start a thread in [GitHub Discussions](https://github.com/anzalks/loctran/discussions).
