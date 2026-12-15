#!/bin/sh
# Container entrypoint: migrate first, then start the API.
# Demo accounts are skipped when APP_ENV=production (the seed module refuses them).
set -e

echo "Applying database migrations..."
alembic upgrade head

if [ "${APP_ENV:-development}" = "production" ]; then
    echo "APP_ENV=production: skipping demo data seed."
else
    echo "Seeding demo identity (idempotent)..."
    python -m app.seed || echo "Demo seed skipped (already present or refused)."
fi

# Managed platforms inject PORT and route to it; Compose leaves it unset, so
# 8000 keeps the existing port mapping valid. --forwarded-allow-ips="*" is
# acceptable because the container port is only reachable through the
# platform's proxy, which is what sets X-Forwarded-For; which hop of that
# header identifies the caller is decided in app.core.rate_limit.client_ip
# (CLIENT_IP_HOP), not by uvicorn.
echo "Starting Uvicorn on port ${PORT:-8000}..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --proxy-headers \
    --forwarded-allow-ips="*"
