# Docker Deployment

The repository `Dockerfile` packages Loctran on `python:3.11-slim` with `tesseract-ocr` and 9 default language packs (`eng`, `fra`, `deu`, `spa`, `ita`, `por`, `chi-sim`, `jpn`, `ara`), exposing the Web UI on port `8000` with `--no-desktop --no-browser --host 0.0.0.0`.

## Build the Image

Build the container image from the root of the repository. `.dockerignore` excludes local virtual environments, git history, test caches, and local `uploads/` or `outputs/` directories from the build context.

```bash
docker build -t loctran:latest .
```

The default `TESSERACT_LANGS` build argument installs 9 common language packs, keeping the image over 350 MB smaller than installing every Tesseract pack. Pass `--build-arg TESSERACT_LANGS=...` when you need custom packs or all ~160 language packs:

```bash
# Install all available Tesseract language packs
docker build --build-arg TESSERACT_LANGS="tesseract-ocr-all" -t loctran:all-langs .
```

## Connect to Ollama on the Host

Loctran delegates LLM and Vision OCR inference to an Ollama server rather than embedding GPU drivers inside the web container. Because `127.0.0.1` inside a container refers to the container namespace itself, pass `OLLAMA_HOST` pointing to the host machine.

### macOS and Windows (Docker Desktop)

Docker Desktop resolves `host.docker.internal` automatically. Make sure Ollama is running on the host and has `glm-ocr` and `translategemma:4b` pulled, then start the container:

```bash
docker run --rm -p 127.0.0.1:8000:8000 \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  -v loctran_data:/root/.loctran \
  -v loctran_reports:/root/Documents \
  loctran:latest
```

Open `http://127.0.0.1:8000` in your host browser. Binding `-p 127.0.0.1:8000:8000` restricts container access to the host loopback interface rather than exposing port `8000` to external LAN peers.

### Linux (Docker Engine)

On native Linux Docker Engine, add `--add-host=host.docker.internal:host-gateway` and ensure the host Ollama service listens on the Docker bridge address (for example, `OLLAMA_HOST=0.0.0.0:11434` on the host service unit restricted by host firewall rules).

```bash
docker run --rm -p 127.0.0.1:8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  -v loctran_data:/root/.loctran \
  -v loctran_reports:/root/Documents \
  loctran:latest
```

## Volume Mounts and Persistence

Loctran stores runtime state under `LOCTRAN_HOME` (`/root/.loctran` inside the container by default):

- `/root/.loctran/config.toml`: Default model tags, target language, and batch size.
- `/root/.loctran/jobs.db`: Write-ahead-logged (WAL) SQLite database tracking active and recent jobs across container restarts.
- `/root/.loctran/uploads/`: Temporary staged uploads (cleaned after each job and swept every 24 hours).

Jobs started from the Web UI without a custom output folder write results to the home `Documents` directory:

- `/root/Documents/Loctran_Translations/`: Single-file (`<stem>/`), separate batch (`<base>_batch/index.html`), and merged (`<base>_merged/`) translation folders.
- `/root/Documents/Loctran_Conversions/`: Compressed PDFs/images, merged PDFs, and batch `.zip` archives from the Converter workspace (incrementing `_2`, `_3` without overwriting).

Mount named volumes or host directories at both `/root/.loctran` and `/root/Documents` to keep job history and translated reports across container recreations.

## Run Headless CLI Translations and Conversions in Docker

Override the container command to run one-off batch translations, merges, or byte-budget conversions against a mounted host document directory without starting the web server:

```bash
docker run --rm \
  --add-host=host.docker.internal:host-gateway \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  -v "$(pwd)/documents:/docs" \
  loctran:latest \
  loctran translate /docs/cover.png /docs/input.pdf --lang English --source-lang fr --merge --output /docs/outputs
```
