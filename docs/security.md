# Security & Privacy

Loctran is built for confidential scientific, legal, financial, and medical documents that must not leave a local workstation. Every processing stage executes on the host machine, and the local FastAPI server enforces filesystem, origin, and script-execution boundaries against untrusted browser tabs open on the same computer.

## Local-Only Data Flow and Zero Telemetry

- **In-process document handling**: Page rasterization and digital PDF text extraction (pypdfium2), Optical Character Recognition (Tesseract), and adaptive thresholding and format conversion (Pillow) execute locally with zero network calls.
- **Local Ollama socket**: Vision OCR and translation requests communicate exclusively with `OLLAMA_HOST` (`http://127.0.0.1:11434` by default). Loctran embeds zero analytics SDKs, crash reporters, remote fonts, or CDN assets.
- **Loopback binding by default**: `loctran` and `loctran serve` bind to `127.0.0.1` so the HTTP API is unreachable from other machines on the local network unless an operator explicitly passes `--host 0.0.0.0` (such as inside an isolated container mapped to `127.0.0.1:8000:8000`).

## Upload Confinement and Output Isolation

- **Filename sanitization and 50 MB limit**: Uploaded filenames are stripped of directory components, restricted to `[a-zA-Z0-9._-]`, and staged under `$LOCTRAN_HOME/uploads/<uuid>_<safe_name>`. Files larger than 50 MB are rejected both in the browser and at `POST /upload`.
- **Upload directory confinement**: `POST /process` and `POST /convert` verify that `saved_path` resolves inside `$LOCTRAN_HOME/uploads`, rejecting arbitrary host file paths with HTTP `403`.
- **Safe temporary cleanup**: Job `finally` handlers delete staged uploads only after confirming the resolved path sits inside `$LOCTRAN_HOME/uploads`. Abandoned staged uploads older than 24 hours (`86400` seconds) are swept automatically.
- **Isolated result serving**: Filesystem-root output destinations (`/` or drive roots) are rejected with HTTP `400`. `GET /view/{job_id}/{relative_path}` serves files strictly from completed translation directories, rejecting conversion jobs and any `..` path traversal outside the resolved output directory with HTTP `403`.

## Same-Origin Cross-Site Request Forgery (CSRF) Guards

Because a user's browser can visit external websites while `loctran serve` listens on `127.0.0.1:8000`, HTTP middleware validates origin headers on every state-changing route (`POST`, `PUT`, `DELETE`, `PATCH`, and `GET /choose_folder`):

- Requests carrying `Sec-Fetch-Site: cross-site` are rejected immediately with HTTP `403`.
- Requests carrying an `Origin` header must match the server's target host (treating loopback aliases `127.0.0.1`, `localhost`, and `::1` equivalently when bound to loopback), returning HTTP `403` on any mismatch.
- Non-browser local tools (`curl`, Python scripts, CLI health probes) that omit browser `Origin` and `Sec-Fetch-Site: cross-site` headers continue to operate without API tokens.

## Content Security Policy (CSP) and Defensive Headers

Every FastAPI response sets defensive browser headers:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN`
- `Referrer-Policy: no-referrer`
- `Content-Security-Policy` restricting `default-src 'self'`, `img-src 'self' data:`, `font-src 'self'`, and `connect-src 'self' ws: wss:`

Application UI and API routes enforce `script-src 'self'`. The Web UI contains zero inline `<script>` blocks, zero inline DOM event attributes, and zero `innerHTML` sinks, building all dynamic elements via `document.createElement`, `document.createElementNS`, and `textContent`. Only `/view/` routes serving self-contained HTML translation reports permit `'unsafe-inline'` under `script-src` so the embedded `fitBox` layout script runs both in-browser and when opened offline from disk.

## Pre-Existing Ollama Daemon Protection

Before spawning a managed `ollama serve` child process, Loctran checks whether an Ollama daemon is already reachable on `OLLAMA_HOST`. If an external instance is running (even with zero models pulled yet), Loctran marks it as pre-existing and leaves it untouched on shutdown. When Loctran starts its own `ollama serve` subprocess, shutdown terminates only that child PID handle.

## Reporting a Vulnerability

Do not file security vulnerabilities in public GitHub issues. Report security findings privately through GitHub Security Advisories under **Security -> Report a vulnerability** at [github.com/anzalks/loctran/security](https://github.com/anzalks/loctran/security). Maintainers target an initial response within 14 days.
