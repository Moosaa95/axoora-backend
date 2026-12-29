#!/usr/bin/env bash
# =============================================================================
# Axoora Backend — One-Command DigitalOcean Production Deploy / Update Script
# =============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

COMPOSE_FILE="docker-compose.prod.yml"
ENV_FILE=".env.production"

echo "=========================================================="
echo "==> Axoora Backend — DigitalOcean Production Deployment"
echo "=========================================================="

# 1. Verify .env.production exists
if [ ! -f "$ENV_FILE" ]; then
    echo "ERROR: $ENV_FILE not found!"
    echo "Run: cp .env.production.example .env.production && nano .env.production"
    exit 1
fi

# Guard against placeholder secrets
if grep -q "REPLACE_WITH_" "$ENV_FILE"; then
    echo "ERROR: $ENV_FILE still contains REPLACE_WITH_ placeholders."
    echo "Please set real SECRET_KEY, POSTGRES_PASSWORD, and DJANGO_SUPERUSER_PASSWORD."
    exit 1
fi

# 2. Pull latest code from Git if inside a git repo (skip with --no-pull)
if [ "${1:-}" != "--no-pull" ] && [ -d ".git" ]; then
    echo "==> [1/4] Pulling latest main branch from GitHub..."
    git pull --ff-only origin main
else
    echo "==> [1/4] Skipping git pull."
fi

# 3. Automatic pre-deploy PostgreSQL backup (if db container is already running)
if docker ps --format '{{.Names}}' | grep -q '^axoora-postgres$'; then
    echo "==> [2/4] Backing up PostgreSQL before migrations..."
    mkdir -p backups
    # shellcheck disable=SC1090
    set -a && source "$ENV_FILE" && set +a
    BACKUP_FILE="backups/axooradb-$(date +%Y%m%d-%H%M%S).sql.gz"
    docker exec axoora-postgres pg_dump -U "${POSTGRES_USER:-axoora}" "${POSTGRES_DB:-axooradb}" | gzip > "$BACKUP_FILE"
    # Keep last 14 backups
    ls -1t backups/axooradb-*.sql.gz 2>/dev/null | tail -n +15 | xargs -r rm -f
    echo "    Saved backup: $BACKUP_FILE"
else
    echo "==> [2/4] Fresh install detected (no existing DB container to back up)."
fi

# 4. Build & start production stack (Postgres + Django + Caddy SSL)
echo "==> [3/4] Building & starting Docker Compose production stack..."
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" up -d --build --remove-orphans

# 5. Wait for health check
echo "==> [4/4] Verifying backend health..."
for i in $(seq 1 20); do
    if docker exec axoora-backend curl -fsS http://localhost:8000/health/ >/dev/null 2>&1; then
        echo ""
        echo "=========================================================="
        echo "==> SUCCESS: Axoora Backend is LIVE and healthy!"
        echo "=========================================================="
        docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" ps
        exit 0
    fi
    sleep 2
done

echo "WARNING: Backend did not pass /health/ within 40s. Recent logs:"
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" logs --tail=50 backend
exit 1
