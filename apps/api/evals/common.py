"""What both evals share: models by name, token capture instead of ai_runs rows, script checks."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pydantic_ai.agent import AgentRunResult
from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.providers.openai import OpenAIProvider

from dar_api.core.config import get_settings
from dar_api.modules.agent import runs
from dar_api.modules.agent.providers import RETRIES
from dar_api.modules.customers.models import Script

RESULTS = Path(__file__).parent / "results"

_ARABIC = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")
_LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
_LINK = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
ARABIC_SHARE = (
    0.7  # French loanwords ("visite", "S+3") are fine; a mostly French reply is not
)


def model_named(name: str) -> Model:
    """ "gemini-*" runs on the Gemini key, anything else on the OpenAI key, as in production."""
    settings = get_settings()
    if name.startswith("gemini"):
        if not settings.gemini_api_key:
            raise SystemExit("GEMINI_API_KEY is not set.")
        provider = GoogleProvider(
            api_key=settings.gemini_api_key, retry_options=RETRIES
        )
        return GoogleModel(name, provider=provider)
    if not settings.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set.")
    return OpenAIResponsesModel(
        name, provider=OpenAIProvider(api_key=settings.openai_api_key)
    )


@dataclass(frozen=True)
class Call:
    purpose: str
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal | None


@contextmanager
def captured_runs() -> Iterator[list[Call]]:
    """Every run_recorded call lands in the list, not in ai_runs: an eval needs no database."""
    calls: list[Call] = []

    async def capture(
        refs: runs.RunRefs,
        purpose: Any,
        *,
        provider: str,
        model: str,
        tokens_in: int,
        tokens_out: int,
        latency_ms: int,
        error: str | None = None,
    ) -> None:
        cost = runs.cost_usd(provider, model, tokens_in, tokens_out)
        calls.append(Call(str(purpose), model, tokens_in, tokens_out, cost))

    with patch.object(runs, "record", capture):
        yield calls


def cost_of(calls: list[Call]) -> Decimal | None:
    """None when any call's price is unknown (a fake, or a model missing from the price list)."""
    costs = [c.cost_usd for c in calls]
    if not costs or any(c is None for c in costs):
        return None
    return sum((c for c in costs if c is not None), Decimal(0))


def judge_cost(result: AgentRunResult[Any]) -> Decimal | None:
    usage = result.usage
    return runs.cost_usd(
        result.response.provider_name or "",
        result.response.model_name or "",
        usage.input_tokens,
        usage.output_tokens,
    )


def script_ok(text: str, script: Script) -> bool:
    """Pure: Latin means no Arabic letter at all; Arabic means most lettered words are Arabic."""
    text = _LINK.sub(" ", text)
    if script is Script.LATIN:
        return not _ARABIC.search(text) and bool(_LATIN.search(text))
    words = [w for w in text.split() if _ARABIC.search(w) or _LATIN.search(w)]
    arabic = sum(1 for w in words if _ARABIC.search(w))
    return bool(words) and arabic / len(words) >= ARABIC_SHARE


def usd(value: Decimal | None, places: int = 5) -> str:
    return "n/a" if value is None else f"${value:.{places}f}"


def table(header: list[str], rows: list[list[str]]) -> str:
    def line(cells: list[str]) -> str:
        return (
            "| "
            + " | ".join(c.replace("|", "/").replace("\n", " ") for c in cells)
            + " |"
        )

    return "\n".join([line(header), line(["--"] * len(header)), *map(line, rows)])


def write_report(name: str, text: str) -> Path:
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.md"
    path.write_text(text, encoding="utf-8")
    return path
