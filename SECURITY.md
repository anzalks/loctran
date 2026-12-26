# Security Policy

## Supported Versions

Currently supported version line:
- 0.1.x

## Security Architecture Summary

Loctran processes documents strictly on the local host and applies defense-in-depth controls across its local FastAPI server and generated artifacts:

- **Local-only execution and loopback binding**: `loctran` and `loctran serve` bind to `127.0.0.1` by default, execute PDF/image rendering and Tesseract OCR in-process or via local subprocesses, send LLM requests solely to `OLLAMA_HOST` (`http://127.0.0.1:11434` by default), and include zero telemetry or analytics calls.
- **Upload confinement and isolated output views**: Single and batch endpoints (`POST /process`, `POST /convert`, `POST /process/batch`, `POST /convert/batch`) enforce `$LOCTRAN_HOME/uploads` path confinement (`HTTP 403` outside `UPLOAD_DIR`), cap individual files at `50 MB` and batches at `50` files, sanitize filenames to `[a-zA-Z0-9._-]`, and serve translation views exclusively from completed translation directories.
- **Same-origin CSRF and strict air-gapped CSP**: State-changing routes reject cross-origin `Origin` headers and `Sec-Fetch-Site: cross-site` browser requests with `HTTP 403`. UI routes send `Content-Security-Policy` with `script-src 'self'` (zero inline scripts, zero inline event handlers, zero `innerHTML` sinks), and neither the Web UI nor generated single, merged, or batch `index.html` reports reference external scripts, web fonts, or CDN stylesheets.
- **TLS / X.509 certificate verification**: Loctran never disables TLS certificate validation (`verify=False`, `CERT_NONE`, or unverified SSL contexts are absent across the entire codebase and dependency installer). All package-manager and model-registry downloads rely on operating-system trust stores.

See [docs/security.md](docs/security.md) for full architectural details and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for dependency license disclosures.

## Reporting a Vulnerability

Please use GitHub private vulnerability reporting rather than public issues:
1. Open the **Security** tab of [github.com/anzalks/loctran](https://github.com/anzalks/loctran/security).
2. Click **Report a vulnerability**.

You can expect an initial response within 14 days.
