# ALIP v3 API and worker image (one image, two commands).
# NOT BUILT ON THE DEVELOPMENT MACHINE: Docker could not run there (docs/ENVIRONMENT.md). Build and test this
# image on the server before relying on it; record the result in docs/BUILD_LOG.md.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Tesseract with the four languages of the papers. `tesseract --list-langs` is run at build time so a missing
# language fails the build instead of being discovered later (prompts Step 5: "do not assume").
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-mar tesseract-ocr-guj tesseract-ocr-osd \
        libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && tesseract --list-langs | tee /tesseract-langs.txt \
    && for l in eng hin mar guj; do grep -qx "$l" /tesseract-langs.txt || { echo "missing Tesseract language: $l"; exit 1; }; done

WORKDIR /app
COPY requirements.lock pyproject.toml ./
RUN pip install -r requirements.lock
# OCR and embedding extras. Versions are not pinned yet because they were never installed on the development
# machine: after the first successful build run `pip freeze` in the image and pin them here (docs/BUILD_STATUS.md).
ARG WITH_SECOND_OCR=1
RUN pip install "pytesseract>=0.3.10" "pillow>=10" \
    && pip install "anthropic>=2.14,<3"     && if [ "$WITH_SECOND_OCR" = "1" ]; then pip install "rapidocr>=3.0" "onnxruntime>=1.18" "tokenizers>=0.19"; fi
# Fetch the second engine's model files NOW, at build time, so the running container never downloads anything
# (its file system is read-only and the only outbound call it may make is the Claude API when switched on).
RUN if [ "$WITH_SECOND_OCR" = "1" ]; then python -c "from rapidocr import RapidOCR; RapidOCR(); print('rapidocr models ready')"; fi

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

# Run as an unprivileged user; only /data is writable.
RUN useradd --system --uid 10001 --home /app alip && mkdir -p /data /models && chown -R alip:alip /data /models
USER alip
ENV ALIP_DATA_DIR=/data ALIP_EMBED_MODEL_DIR=/models HOME=/tmp

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--limit-concurrency", "100", "--timeout-keep-alive", "30"]
