FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencies first, in their own layer: a code change then rebuilds in seconds.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
RUN uv sync --frozen --no-dev

# The app creates media/ at start when MEDIA_STORAGE=local, so the non-root user must own it.
RUN useradd --create-home dar && mkdir media && chown dar media
USER dar
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
# One image, three commands. Migrations run as the owner (MIGRATION_DATABASE_URL), before a deploy:
#   alembic upgrade head
# The worker, as its own service on DATABASE_URL (dar_app):
#   python -m dar_api.worker
CMD ["sh", "-c", "exec uvicorn dar_api.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
