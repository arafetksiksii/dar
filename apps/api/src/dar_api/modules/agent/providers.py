"""Which model does which job. Tests swap the whole bundle for fakes; nothing else builds a model."""

import os
from dataclasses import dataclass
from functools import lru_cache

from google.genai.types import HttpRetryOptions
from pydantic_ai.models import Model
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider

from dar_api.core.config import get_settings
from dar_api.modules.memory.embeddings import Embedder, GeminiEmbedder

# Pydantic AI prints a banner and checks for updates on its first run: noise in logs, a call out.
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

# Rate limits and outages pass in seconds; a longer wait falls over to the fallback model instead.
RETRIES = HttpRetryOptions(attempts=3, initial_delay=1.0, max_delay=8.0)


class NotConfigured(RuntimeError):
    """A model the turn needs has no key; the turn is handed to a person."""


@dataclass(frozen=True)
class Models:
    operator: Model
    extractor: Model
    # None without an OpenAI key: Derja replies then go to a person.
    derja: Model | None
    embedder: Embedder


@lru_cache
def current_models() -> Models:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise NotConfigured("GEMINI_API_KEY is not set, so the agent cannot run.")
    google = GoogleProvider(api_key=settings.gemini_api_key, retry_options=RETRIES)
    derja = None
    if settings.openai_api_key:
        derja = OpenAIResponsesModel(
            settings.derja_model,
            provider=OpenAIProvider(api_key=settings.openai_api_key),
        )
    return Models(
        operator=FallbackModel(
            GoogleModel(settings.agent_model, provider=google),
            GoogleModel(settings.agent_fallback_model, provider=google),
        ),
        extractor=GoogleModel(settings.extractor_model, provider=google),
        derja=derja,
        embedder=GeminiEmbedder(settings.gemini_api_key),
    )
