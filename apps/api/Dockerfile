FROM python:3.11-slim

# OCR_ENGINE: RapidOCR peaks near 380 MB per page on top of the app, too much for Render's 512 MB
# instances, so the image reads scans with Tesseract. A 1 GB+ host can set OCR_ENGINE=rapid.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RUN_MIGRATIONS=true \
    OCR_ENGINE=tesseract

WORKDIR /app

# Tesseract reads scanned pages RapidOCR is unsure of (Hindi). Apache-2.0; see docs/deploy.md.
RUN apt-get update     && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin     && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# RapidOCR pulls in desktop OpenCV, which needs X11/GL libraries a slim image lacks; the headless
# build has the same API. The models (~15 MB) ship inside the wheel: no download at runtime.
RUN pip install -r requirements.txt \
    && pip uninstall -y opencv-python \
    && pip install "opencv-python-headless>=4.8"

COPY . .

RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000
# Free hosts have no pre-deploy hook, so migrations run on start (idempotent).
CMD ["sh", "-c", "if [ \"$RUN_MIGRATIONS\" = \"true\" ]; then alembic upgrade head; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*' --no-server-header"]
