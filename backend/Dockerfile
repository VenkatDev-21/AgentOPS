# ---------------------------------------------------------------------------
# AgentOps Intelligence - backend image
# Runs migrations, seeds demo data outside production, then starts Uvicorn.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Build-only packages are not needed at runtime: every dependency ships wheels.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY docker-entrypoint.sh ./

# storage/code-intelligence is the code-artifacts volume mount point in
# docker-compose.yml. The directory must exist in the image and belong to the
# runtime user, otherwise Docker creates the named volume's root as root:root
# and the non-root worker silently cannot write scan artifacts.
RUN addgroup --system app \
    && adduser --system --ingroup app app \
    && mkdir -p storage/uploads storage/code-intelligence \
    && chmod +x docker-entrypoint.sh \
    && chown -R app:app /app

USER app

# EXPOSE is documentation only; the listening port comes from PORT (Render
# assigns 10000 by default, Compose leaves it unset so the entrypoint uses 8000).
EXPOSE 8000

# The probe must follow the same PORT as the server, otherwise the container is
# reported unhealthy on any platform that assigns a different port.
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import os,sys,urllib.request; p=os.environ.get('PORT','8000'); sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+p+'/health', timeout=4).status == 200 else 1)"

ENTRYPOINT ["./docker-entrypoint.sh"]
