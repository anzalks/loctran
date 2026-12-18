FROM python:3.11-slim

# Default installs 9 common Tesseract language packs (~350 MB smaller than tesseract-ocr-all).
# Pass --build-arg TESSERACT_LANGS="tesseract-ocr-all" when all ~160 language packs are needed.
ARG TESSERACT_LANGS="tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa tesseract-ocr-ita tesseract-ocr-por tesseract-ocr-chi-sim tesseract-ocr-jpn tesseract-ocr-ara"

RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        ${TESSERACT_LANGS} \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir .

# Point to a running Ollama instance; defaults to localhost which is
# unreachable from inside the container. Override at runtime:
#   docker run -e OLLAMA_HOST=http://host.docker.internal:11434 ...
ENV OLLAMA_HOST=http://host.docker.internal:11434

EXPOSE 8000
CMD ["loctran", "serve", "--no-desktop", "--no-browser", "--host", "0.0.0.0"]
