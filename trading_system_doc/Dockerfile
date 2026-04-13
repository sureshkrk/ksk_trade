# ============================================================
# Trading System – Dockerfile
# Base: python:3.12-slim (works in WSL2 + native Docker)
# ============================================================

FROM python:3.12-slim AS base

# System packages (needed for psycopg2-binary, Selenium deps, etc.)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    chromium \
    chromium-driver \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Chrome / Selenium environment
ENV CHROME_BIN=/usr/bin/chromium
ENV CHROMEDRIVER_PATH=/usr/bin/chromedriver

WORKDIR /app

# ── Python dependencies ──────────────────────────────────────
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ── Copy source ──────────────────────────────────────────────
COPY . .

# ── Ensure log / model directories exist ────────────────────
RUN mkdir -p logs models_saved

# ── Non-root user for security ───────────────────────────────
RUN useradd -m appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

# ── Entry point ──────────────────────────────────────────────
CMD ["python", "app.py"]
