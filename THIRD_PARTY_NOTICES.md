# Third-Party Notices and License Inventory

Loctran is Copyright (C) 2026 Anzal K. Shahul and is dual-licensed under the [GNU Affero General Public License v3.0 or later](LICENSE) (`AGPL-3.0-or-later`) and a commercial license (`anzal.ks@gmail.com`).

Every runtime Python dependency, optional development dependency, and out-of-process system tool integrated with Loctran uses a permissive open-source license compatible with `AGPL-3.0-or-later`. Loctran bundles zero proprietary libraries, zero GPLv2-only packages, and zero unattributed third-party static assets.

## 1. Core Runtime Python Dependencies

Installed automatically via `pip install loctran` (10 packages on Python 3.11 through 3.13, plus `tomli` on Python 3.10):

| Package | Version Constraint | Upstream Project / Copyright Holder | SPDX License | AGPL-3.0-or-later Compatible |
| --- | --- | --- | --- | --- |
| `click` | `>=8.0.0` | Pallets Projects | `BSD-3-Clause` | Yes |
| `fastapi` | `>=0.100.0` | Sebastián Ramírez and contributors | `MIT` | Yes |
| `langdetect` | `>=1.0.9` | Michal Danilák / Nakatani Shuyo | `Apache-2.0` | Yes |
| `ollama` | `>=0.3.0` | Ollama Inc. | `MIT` | Yes |
| `Pillow` | `>=10.0.0` | Jeffrey A. Clark (Alex) and contributors | `MIT-CMU` (HPND) | Yes |
| `pydantic` | `>=2.0.0` | Pydantic Services Inc. and contributors | `MIT` | Yes |
| `pypdfium2` | `>=4.0.0` | pypdfium2-team (wraps Google PDFium without V8/XFA) | `Apache-2.0 OR BSD-3-Clause` | Yes |
| `pytesseract` | `>=0.3.10` | Matthias Lee and contributors | `Apache-2.0` | Yes |
| `python-multipart` | `>=0.0.6` | Andrew Dunham and Marcelo Trylesinski | `Apache-2.0` | Yes |
| `tomli` | `>=2.0.0` (`python_version < '3.11'`) | Taneli Hukkinen | `MIT` | Yes |
| `uvicorn` | `>=0.23.0` | Encode OSS Ltd. | `BSD-3-Clause` | Yes |

## 2. Optional Test, Development, and Documentation Dependencies

Installed only when requested via `pip install "loctran[test]"`, `pip install "loctran[dev]"`, or `pip install "loctran[docs]"`:

| Group | Package | Version Constraint | SPDX License |
| --- | --- | --- | --- |
| `docs` | `sphinx` | `>=7.0` | `BSD-2-Clause` |
| `docs` | `furo` | `>=2024.1.29` | `MIT` |
| `docs` | `myst-parser` | `>=2.0` | `MIT` |
| `docs` | `sphinx-copybutton` | `>=0.5` | `MIT` |
| `test` | `pytest` | `>=7.0.0` | `MIT` |
| `test` | `pytest-cov` | `>=4.0.0` | `MIT` |
| `test` | `httpx` | `>=0.24.0` | `BSD-3-Clause` |
| `test` | `mypy` | `>=1.0.0` | `MIT` |
| `test` | `types-Pillow` | Any | `Apache-2.0` |
| `dev` | `playwright` | Any | `Apache-2.0` |

## 3. External Out-of-Process System Runtimes

Loctran communicates with two local system binaries installed separately on the host operating system and never redistributes their binaries inside PyPI wheels or source tarballs:

| System Runtime | Invocation Boundary | Upstream License | Source |
| --- | --- | --- | --- |
| Tesseract OCR (`tesseract` and `tessdata`) | Local CLI subprocess via `pytesseract` | `Apache-2.0` | [github.com/tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) |
| Ollama (`ollama`) | Local HTTP API (`127.0.0.1:11434`) | `MIT` | [github.com/ollama/ollama](https://github.com/ollama/ollama) |

## 4. Recommended Local AI Model Checkpoints

Loctran does not bundle or redistribute model weights. End users pull model checkpoints directly from the Ollama registry onto their own hardware, and each checkpoint is governed by its upstream model license (also summarized in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)):

- **GLM-OCR (`glm-ocr`, THUDM / Tsinghua University)**: Model weights are released under the `MIT` License and accompanying code under `Apache-2.0` ([huggingface.co/zai-org/GLM-OCR](https://huggingface.co/zai-org/GLM-OCR)).
- **TranslateGemma (`translategemma:4b`, `translategemma:12b`, Google)**: Distributed under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms) and the [Gemma Prohibited Use Policy](https://ai.google.dev/gemma/prohibited_use_policy). Commercial and research use are permitted, Google claims zero ownership over generated translations, and any party redistributing TranslateGemma weights or derivatives must include the Gemma Terms of Use.

## 5. Bundled First-Party Static Assets

All files shipped under `loctran/server/static/` (`index.html`, `style.css`, `app.js`, `manifest.json`, `logo.svg`, `logo-mark.svg`, and `logo.png`) are first-party works authored for Loctran under `AGPL-3.0-or-later` (and commercial dual-license terms). Vector brand marks are generated deterministically by `scripts/generate_logo.py`, interface icons are constructed inline via W3C SVG DOM primitives (`document.createElementNS`), and typography uses native operating-system font stacks with zero bundled or remote third-party web fonts, icon libraries, or CDN scripts.
