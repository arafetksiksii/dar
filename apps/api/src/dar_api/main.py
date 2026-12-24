from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from dar_api.core import observability
from dar_api.core.config import get_settings
from dar_api.core.db import SessionLocal
from dar_api.modules.agencies.router import router as agencies_router
from dar_api.modules.agent.router import router as agent_router
from dar_api.modules.alerts.router import router as alerts_router
from dar_api.modules.automation.notifications import router as notifications_router
from dar_api.modules.compliance.aml import router as aml_router
from dar_api.modules.compliance.router import router as compliance_router
from dar_api.modules.conversations.router import router as conversations_router
from dar_api.modules.conversations.webhook import router as whatsapp_webhook
from dar_api.modules.customers.router import router as customers_router
from dar_api.modules.finance.router import router as finance_router
from dar_api.modules.finance.sales import router as sales_router
from dar_api.modules.listings.public import router as feeds_router
from dar_api.modules.listings.router import router as listings_router
from dar_api.modules.memory.router import router as memory_router
from dar_api.modules.properties.router import router as properties_router
from dar_api.modules.rentals.payments import router as payments_router
from dar_api.modules.rentals.router import router as leases_router
from dar_api.modules.settings.router import router as settings_router
from dar_api.modules.viewings.router import router as viewings_router

settings = get_settings()
observability.setup(settings.environment, settings.sentry_dsn)

app = FastAPI(title="Dar API", version="0.1.0")
app.middleware("http")(observability.track_request)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.web_origins,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "X-Agency-Id", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.include_router(agencies_router)
app.include_router(properties_router)
app.include_router(customers_router)
app.include_router(conversations_router)
app.include_router(whatsapp_webhook)
app.include_router(memory_router)
app.include_router(agent_router)
app.include_router(settings_router)
app.include_router(viewings_router)
app.include_router(leases_router)
app.include_router(payments_router)
app.include_router(sales_router)
app.include_router(finance_router)
app.include_router(alerts_router)
app.include_router(notifications_router)
app.include_router(listings_router)
app.include_router(feeds_router)
if settings.media_storage == "local":
    # Development only: S3 or R2 serve the photos themselves everywhere else.
    Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")
app.include_router(compliance_router)
app.include_router(aml_router)


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/health/db")
async def health_db() -> dict[str, str]:
    async with SessionLocal() as session:
        version = (await session.execute(text("select version()"))).scalar_one()
    return {"postgres": version.split(",")[0]}
