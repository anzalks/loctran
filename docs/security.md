# Security & Privacy Architecture

Loctran is designed for confidential scientific, legal, and medical documents that cannot leave a local workstation. Every processing stage executes on the host machine, and the FastAPI server enforces strict filesystem, origin, and script-execution boundaries against untrusted browser tabs on the same workstation.

## Local-Only Data Flow and Zero Telemetry

- **No cloud network calls**: Page rasterization and digital PDF text extraction (pypdfium2), Optical Character Recognition (Tesseract), and adaptive image thresholding and format conversion (Pillow) execute in-process with zero network access.
- **Local Ollama boundary**: Vision OCR and text translation requests go exclusively to `OLLAMA_HOST` (`http://127.0.0.1:11434` by default). Loctran includes zero analytics SDKs, crash reporters, remote web fonts, or CDN asset references.
- **Loopback server binding**: `loctran` and `loctran serve` bind to `127.0.0.1` by default so the HTTP API is unreachable from adjacent machines on the local network unless the operator explicitly passes `--host 0.0.0.0`.

## Upload Confinement and Output Isolation

- **Sanitized filenames and 50 MB upload cap**: Uploaded files pass through `_sanitize_filename()` (stripping directory components and replacing characters outside `[a-zA-Z0-9._-]` with `_`) and are stored under `$LOCTRAN_HOME/uploads/<uuid>_<safe_name>`. Uploads exceeding 50 MB are rejected both in the client and at the `/upload` endpoint.
- **`saved_path` directory confinement**: Both `POST /process` and `POST /convert` resolve `saved_path` and verify `Path.is_relative_to(UPLOAD_DIR.resolve())`, returning HTTP `403` if a caller attempts to submit an arbitrary host file path outside `$LOCTRAN_HOME/uploads`.
- **Confinement-checked cleanup**: Pipeline `finally` blocks unlink temporary source files only after verifying the resolved file resides inside `UPLOAD_DIR`, preventing accidental deletion of user files outside the staging directory. Stale staged files older than 24 hours (`86400` seconds) are purged automatically.
- **Scoped output viewing**: Job records initialize with `result_path = None` and record `job_type` (`"translate"` or `"convert"`). `result_path` is populated only after extraction or conversion produces an actual output path, filesystem-root `output_path` arguments (`/` or drive roots) are rejected with HTTP `400`, and `GET /view/{job_id}/{relative_path}` blocks conversion jobs (`403`) as well as any path traversal outside the resolved translation directory.

## Same-Origin Cross-Site Request Forgery (CSRF) Protection

Because a local browser can visit arbitrary external websites while `loctran serve` is listening on `127.0.0.1:8000`, Loctran enforces origin-checking HTTP middleware across all state-changing routes (`POST`, `PUT`, `DELETE`, `PATCH`, and `GET /choose_folder`):

- Requests carrying `Sec-Fetch-Site: cross-site` are denied immediately with HTTP `403` (`"Cross-site request denied"`).
- Requests carrying an `Origin` header have their parsed hostname compared against the target server hostname (treating loopback aliases `127.0.0.1`, `localhost`, and `::1` equivalently when the server itself is bound to loopback). Mismatched origins are rejected with HTTP `403` (`"Cross-origin request denied"`).
- Non-browser local clients (`curl`, Python scripts, CLI health checks) that omit `Origin` and `Sec-Fetch-Site: cross-site` continue to work without API tokens.

## Content Security Policy (CSP) and Response Headers

Every HTTP response emitted by the FastAPI server includes defensive browser headers:

- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: SAMEORIGIN`
- `Referrer-Policy: no-referrer`
- `Content-Security-Policy` restricting `default-src 'self'`, `img-src 'self' data:`, `font-src 'self'`, and `connect-src 'self' ws: wss:`

On all application UI and API routes, `Content-Security-Policy` enforces `script-src 'self'`. The Web UI contains zero inline `<script>` blocks, zero inline `onclick` or `onchange` attributes, and zero `innerHTML`, `outerHTML`, or `insertAdjacentHTML` DOM sinks: dynamic model lists, error banners, and vector status icons are constructed exclusively with `document.createElement`, `document.createElementNS`, and `textContent`. Only `/view/` routes serving standalone exported HTML translation reports allow `'unsafe-inline'` under `script-src` so the self-contained `fitBox` layout script continues to run when the report is viewed in-browser or opened offline from disk.

## Ollama Daemon Lifecycle Safety

When Loctran starts and detects that Ollama is not yet listening on `OLLAMA_HOST`, it can launch `ollama serve` as a managed child subprocess (`_ollama_proc`). Before spawning anything, Loctran probes both model availability and base daemon reachability (`is_ollama_reachable()`). If an Ollama daemon is already running on the machine (even before any models are pulled), Loctran sets `ollama_was_preexisting = True` and never terminates that external daemon on shutdown. When Loctran did spawn `_ollama_proc` itself, shutdown terminates only that specific child PID handle rather than issuing broad process-name signals.

## Reporting a Security Vulnerability

Do not report security vulnerabilities through public GitHub issues. Submit findings privately through GitHub Security Advisories under the **Security -> Report a vulnerability** tab at [github.com/anzalks/loctran](https://github.com/anzalks/loctran/security), where maintainers target an initial response within 14 days.
