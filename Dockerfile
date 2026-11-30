FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Tesseract is optional at runtime, but shipping it makes the photo-scan
# fallback useful without host setup.  Hindi traineddata is included when the
# distro provides it; English remains the minimum requirement.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr openssl \
    && (apt-get install -y --no-install-recommends tesseract-ocr-hin || true) \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY web ./web
COPY tools ./tools

ENV PORT=3000
EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '3000') + '/health', timeout=3)"

CMD ["python", "-m", "app.main"]
