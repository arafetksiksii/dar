# Dar API

FastAPI on PostgreSQL 18. Every agency-owned table has row-level security; the app connects as `dar_app`, migrations run as the owner.

```sh
uv sync
uv run alembic upgrade head
uv run uvicorn dar_api.main:app --reload
```
