# CodeArena / Compiler — online judge (FastAPI)
# Toolchains for all 5 languages: Python, Node.js, g++, gcc, JDK.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

RUN apt-get update && apt-get install -y --no-install-recommends \
        nodejs \
        g++ \
        gcc \
        default-jdk-headless \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# SQLite DB lives in /app (ephemeral on free hosts — reseeded on boot).
EXPOSE 8000

# Seed is idempotent and also runs on app startup (lifespan); run it once
# here so first boot is warm, then serve on $PORT (Render/Railway set it).
CMD ["sh", "-c", "python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
