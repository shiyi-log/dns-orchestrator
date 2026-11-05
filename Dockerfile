FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    DJANGO_DATABASE_PATH=/app/data/db.sqlite3

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /uvx /bin/
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

COPY --chown=10001:10001 backend ./backend
COPY --chown=10001:10001 docker/backend-entrypoint.sh /usr/local/bin/backend-entrypoint
RUN mkdir -p /app/data \
    && chmod 0755 /usr/local/bin/backend-entrypoint \
    && chown 10001:10001 /app/data

ENV PATH="/app/.venv/bin:${PATH}"
USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

ENTRYPOINT ["/usr/local/bin/backend-entrypoint"]
CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=1", "--threads=4", "--access-logfile=-", "--error-logfile=-", "backend.config.wsgi:application"]
