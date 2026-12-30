# CodeArena judge service — FastAPI app + all five language toolchains.
# The same image doubles as the per-run sandbox image when
# CODEARENA_SANDBOX=docker (see docker-compose.yml).
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc g++ clang lld nodejs default-jdk-headless \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY mylat-integration ./mylat-integration

# Non-root runtime user; DB lives on a volume in compose.
RUN useradd --create-home --uid 10001 arena && mkdir -p /data \
    && chown -R arena:arena /app /data
USER arena
ENV CODEARENA_DB_PATH=/data/codearena.db \
    CODEARENA_CACHE_DIR=/data/compile-cache \
    PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
