from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def asyncpg_url(url: str) -> str:
    """Neon hands out libpq URLs; asyncpg needs its own scheme and takes `ssl`, not `sslmode`."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)
    if sslmode and sslmode != "disable":
        query["ssl"] = "require"
    return urlunsplit(
        (
            "postgresql+asyncpg",
            parts.netloc,
            parts.path,
            urlencode(query),
            parts.fragment,
        )
    )


class Settings(BaseSettings):
    """Every setting comes from the environment (or a local .env), never from code."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The app's role, which row-level security applies to. Never the table owner.
    database_url: str
    # The owner, for migrations only. Falls back to database_url where one role does both (CI).
    migration_database_url: str | None = None
    environment: str = "development"
    # Any OIDC or Better Auth issuer: its issuer, our audience, its public keys.
    auth_issuer: str | None = None
    auth_audience: str | None = None
    auth_jwks_url: str | None = None
    sentry_dsn: str | None = None
    # Embeddings for memory recall; without it, indexing and search refuse with a 503.
    gemini_api_key: str | None = None
    # Browser origins allowed to call the API, comma-separated (the web app's URLs).
    allowed_origins: str = "http://localhost:5000"
    # Fernet key that seals channel credentials at rest. Losing it loses every stored token.
    sealing_key: str | None = None
    # The Meta app's secret signs every webhook; the verify token answers Meta's subscription check.
    whatsapp_app_secret: str | None = None
    whatsapp_verify_token: str | None = None
    whatsapp_graph_version: str = "v24.0"
    # Outside production, sends go to a fake unless this is set on purpose.
    whatsapp_send_for_real: bool = False
    # The cheap model does all reasoning, tool calls, drafting and fact extraction; the fallback
    # answers when the first is down. Ids live here only, so a swap is a config change.
    agent_model: str = "gemini-3.1-flash-lite"
    agent_fallback_model: str = "gemini-3.5-flash-lite"
    extractor_model: str = "gemini-3.1-flash-lite"
    # OpenAI only turns the final text into Derja for Derja customers. Without a key, Derja
    # replies go to a person instead of being sent.
    openai_api_key: str | None = None
    derja_model: str = "gpt-6-luna"
    # Listing photos: "local" writes under media_dir for development, "s3" uses any
    # S3-compatible store (Cloudflare R2 in production). Portals and Meta fetch photos from
    # media_public_url, so in production it must be reachable from the internet.
    media_storage: str = "local"
    media_dir: str = "media"
    media_public_url: str = "http://localhost:8000/media"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str = "auto"
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    # Where this API is reached from outside, for the feed URLs handed to Mubawab and websites.
    public_api_url: str = "http://localhost:8000"
    tayara_api_url: str = "https://marketplace-api.tayara.tn"
    # Outside production, publications go to fakes unless this is set on purpose.
    publish_for_real: bool = False

    @property
    def sends_for_real(self) -> bool:
        return self.environment == "production" or self.whatsapp_send_for_real

    @property
    def publishes_for_real(self) -> bool:
        return self.environment == "production" or self.publish_for_real

    @property
    def web_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def migrations_url(self) -> str:
        return self.migration_database_url or self.database_url

    @field_validator("database_url", "migration_database_url")
    @classmethod
    def use_asyncpg(cls, url: str | None) -> str | None:
        return asyncpg_url(url) if url else url


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values are read from the environment
