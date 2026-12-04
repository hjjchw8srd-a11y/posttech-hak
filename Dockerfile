# syntax=docker/dockerfile:1

FROM node:24-bookworm-slim AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
COPY output/pdf/ /app/output/pdf/
RUN npm run build

FROM python:3.12-slim-bookworm AS backend-base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app/backend
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock
COPY backend/app/ ./app/
COPY data/synthetic/ /app/data/synthetic/

FROM backend-base AS demo-seed
RUN python -m app.seed.dataset --synthetic-dir /app/data/synthetic --data-dir /bootstrap

FROM backend-base AS backend
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-rus \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o 10001 -g 10001 /app/state
COPY --from=demo-seed --chown=10001:10001 /bootstrap/demo-state.json /bootstrap/dataset-2.1.zip /app/state/
ENV DATA_DIR=/app/state
USER 10001:10001
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"]

FROM nginx:stable-alpine AS frontend
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /app/frontend/dist/ /usr/share/nginx/html/
