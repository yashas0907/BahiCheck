# syntax=docker/dockerfile:1
# BahiCheck — single image: React/Vite UI built in stage 1, served by FastAPI in stage 2.

# ---------- Stage 1: build the frontend ----------
FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx tsc -p tsconfig.json && npx vite build

# ---------- Stage 2: Python API + static files ----------
FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    BAHICHECK_DB_PATH=/data/bahicheck.db \
    BAHICHECK_STATIC_DIR=/app/static \
    PORT=8000

WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/app ./app
COPY --from=web /web/dist ./static

RUN useradd --create-home --uid 10001 bahi \
    && mkdir -p /data && chown -R bahi:bahi /data /app
USER bahi
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT', '8000'), timeout=2).status == 200 else 1)"

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --no-server-header"]
