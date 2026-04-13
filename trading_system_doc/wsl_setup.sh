#!/usr/bin/env bash
# ===========================================================
# WSL2 Quick-Start Helper
# Run this inside WSL2 (Ubuntu) after cloning the repo.
# ===========================================================
set -euo pipefail

echo "=== Trading System — WSL2 Setup ==="

# 1. Docker availability check
if ! command -v docker &>/dev/null; then
  echo "Docker not found. Install Docker Desktop and enable WSL2 integration."
  exit 1
fi

# 2. Copy env template if not present
[[ -f .env ]] || cp .env.template .env && echo "Created .env from template – fill in credentials!"

# 3. Build image and start services
docker compose build --parallel
docker compose up -d

# 4. Wait for Postgres to be ready
echo "Waiting for PostgreSQL..."
until docker compose exec db pg_isready -U postgres; do sleep 2; done

# 5. Auto-apply schema (idempotent via docker-entrypoint-initdb.d)
echo "Schema applied via docker-entrypoint-initdb.d on first start."

echo ""
echo "=== Done! App running at http://localhost:8000 ==="
echo "Logs: docker compose logs -f app"
