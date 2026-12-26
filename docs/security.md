# Security & Privacy

Loctran is built for confidential scientific, legal, financial, and medical documents that must not leave a local workstation. Every processing stage executes on the host machine, and the local FastAPI server enforces filesystem, origin, certificate, and script-execution boundaries against untrusted browser tabs open on the same computer.

## Local-Only Data Flow and Zero Telemetry

- **In-process document handling**: Page rasterization and digital PDF text extraction (pypdfium2), Optical Character Recognition (Tesseract), and adaptive thresholding and format conversion (Pillow) execute locally with zero network calls.
- **Local Ollama socket**: Vision OCR and translation requests communicate exclusively with `OLLAMA_HOST` (`http://127.0.0.1:11434` by default). Loctran embeds zero analytics SDKs, crash reporters, remote fonts, or CDN assets.
- **Loopback binding by default**: `loctran` and `loctran serve` bind to `127.0.0.1` so the HTTP API is unreachable from other machines on the local network unless an operator explicitly passes `--host 0.0.0.0` (such as inside an isolated container mapped to `127.0.0.1:8000:8000`).

## Upload Confinement, Batch Limits, and Output Isolation

- **Filename sanitization, 50 MB file cap, and 50-file batch cap**: Uploaded filenames are stripped of directory components, restricted to `[a-zA-Z0-9._-]`, and staged under `$LOCTRAN_HOME/uploads/<uuid>_<safe_name>`. Files larger than 50 MB are rejected both in the browser and at `POST /upload`, and batch endpoints cap queues at 50 files per request (`HTTP 400`).
- **Upload directory confinement on single and batch jobs**: `POST /process`, `POST /convert`, `POST /process/batch`, and `POST /convert/batch` verify that every submitted `saved_path` resolves inside `$LOCTRAN_HOME/uploads`, rejecting arbitrary host file paths with HTTP `403`.
- **Non-overwriting output paths and safe cleanup**: Single, batch, and merged outputs auto-increment sequential suffixes (`_2`, `_3`, ...) rather than overwriting existing files, folders, or `.zip` archives. Job `finally` handlers delete staged uploads only after confirming each resolved path sits inside `$LOCTRAN_HOME/uploads`, and abandoned staged uploads older than 24 hours (`86400` seconds) are swept automatically.
- **Isolated result serving**: Filesystem-root output destinations (`/` or drive roots) are rejected with HTTP `400`. `GET /view/{job_id}/{relative_path}` serves files strictly from completed translation directories, rejecting conversion jobs and any `..` path traversal outside the resolved output directory with HTTP `403`.

## Same-Origin Cross-Site Request Forgery (CSRF) Guards

Because a user's browser can visit external websites while `loctran serve` listens on `127.0.0.1:8000`, HTTP middleware validates origin headers on every state-changing route (`POST`, `PUT`, `DELETE`, `PATCH`, and `GET /choose_folder`):

- Requests carrying `Sec-Fetch-Site: cross-site` are rejected immediately with HTTP `403`.
- Requests carrying an `Origin` header must match the server's target host (treating loopback aliases `127.0.0.1`, `localhost`, and `::1` equivalently when bound to loopback), returning HTTP `403` on any mismatch.
- Non-browser local tools (`curl`, Python scripts, CLI health probes) that omit browser `Origin` and `Sec-Fetch-Site: cross-site` headers continue to operate without API tokens.

## Content Security Policy (CSP) and Air-Gapped HTML Reports

Every FastAPI response sets defensive browser headers:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN`
- `Referrer-Policy: no-referrer`
- `Content-Security-Policy` restricting `default-src 'self'`, `img-src 'self' data:`, `font-src 'self'`, and `connect-src 'self' ws: wss:`

Application UI and API routes enforce `script-src 'self'`. The Web UI contains zero inline `<script>` blocks, zero inline DOM event attributes, and zero `innerHTML` sinks, building all dynamic elements via `document.createElement`, `document.createElementNS`, and `textContent`. Generated single-file and merged `<stem>.html` overlay reports as well as multi-file batch `index.html` summaries are 100% air-gapped (loading zero external scripts, web fonts, or CDN stylesheets, and escaping all filenames and relative links with `html.escape`). Only `/view/` routes permit `'unsafe-inline'` under `script-src` so the self-contained `fitBox` DOM sizing script runs both in-browser and when opened offline from disk.

## TLS Certificate Verification and Sample-Data Hygiene

- **Strict TLS / X.509 certificate verification**: Loctran contains zero disabled TLS or SSL certificate checks (`verify=False`, `CERT_NONE`, or unverified SSL contexts are absent across `loctran/`, `setup_deps.py`, and `scripts/`). All package-manager, documentation, and Ollama model downloads rely on OS-verified X.509 trust stores.
- **Zero personal data in fixtures**: Repository screenshots, demo animations (`demo/loctran_demo.gif`), and test fixtures use synthetic generated documents (such as `paris_sample_fr.pdf`) with zero real user documents or Personally Identifiable Information (PII).

## Pre-Existing Ollama Daemon Protection

Before spawning a managed `ollama serve` child process, Loctran checks whether an Ollama daemon is already reachable on `OLLAMA_HOST`. If an external instance is running (even with zero models pulled yet), Loctran marks it as pre-existing and leaves it untouched on shutdown. When Loctran starts its own `ollama serve` subprocess, shutdown terminates only that child PID handle.

## License and Third-Party Attribution Compliance

Loctran is dual-licensed under `AGPL-3.0-or-later` ([LICENSE](https://github.com/anzalks/loctran/blob/main/LICENSE)) and a commercial license. Every runtime Python package (`click`, `fastapi`, `langdetect`, `ollama`, `Pillow`, `pydantic`, `pypdfium2`, `pytesseract`, `python-multipart`, `tomli`, `uvicorn`) and external system runtime (`Tesseract OCR` under `Apache-2.0`, `Ollama` under `MIT`) uses a permissive license compatible with `AGPL-3.0-or-later`, and all bundled `loctran/server/static/*` files are first-party assets. Full attribution tables and upstream model terms are maintained in [THIRD_PARTY_NOTICES.md](https://github.com/anzalks/loctran/blob/main/THIRD_PARTY_NOTICES.md).

## Reporting a Vulnerability

Do not file security vulnerabilities in public GitHub issues. Report security findings privately through GitHub Security Advisories under **Security -> Report a vulnerability** at [github.com/anzalks/loctran/security](https://github.com/anzalks/loctran/security). Maintainers target an initial response within 14 days.
