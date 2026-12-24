"""Every model call runs through `run_recorded`, which writes one ai_runs row whatever happens."""

import time
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from genai_prices import Usage, calc_price
from pydantic_ai import Agent
from pydantic_ai.agent import AgentRunResult
from pydantic_ai.messages import UserContent
from pydantic_ai.models import Model

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, AiRun, RunPurpose, RunStatus


@dataclass(frozen=True)
class RunRefs:
    agency_id: UUID
    conversation_id: UUID | None = None
    message_id: UUID | None = None


def cost_usd(
    provider: str, model: str, tokens_in: int, tokens_out: int
) -> Decimal | None:
    """From the price list Pydantic AI ships; None for a model it does not know (or a fake)."""
    try:
        price = calc_price(
            Usage(input_tokens=tokens_in, output_tokens=tokens_out),
            model_ref=model,
            provider_id=provider,
        )
    except LookupError:
        return None
    return Decimal(str(price.total_price)).quantize(Decimal("0.000001"))


async def record(
    refs: RunRefs,
    purpose: RunPurpose,
    *,
    provider: str,
    model: str,
    tokens_in: int,
    tokens_out: int,
    latency_ms: int,
    error: str | None = None,
) -> None:
    # Its own transaction, so a run is kept even when the turn that made it rolls back.
    async with scoped_session(
        user_id=AGENT_USER_ID, agency_id=refs.agency_id
    ) as session:
        session.add(
            AiRun(
                agency_id=refs.agency_id,
                purpose=purpose,
                provider=provider,
                model=model,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                cost_usd=cost_usd(provider, model, tokens_in, tokens_out),
                latency_ms=latency_ms,
                status=RunStatus.ERROR if error else RunStatus.OK,
                error=error[:2000] if error else None,
                conversation_id=refs.conversation_id,
                message_id=refs.message_id,
            )
        )


async def run_recorded[DepsT, OutT](
    agent: Agent[DepsT, OutT],
    prompt: str | Sequence[UserContent],
    *,
    model: Model,
    purpose: RunPurpose,
    refs: RunRefs,
    deps: DepsT,
    **options: Any,
) -> AgentRunResult[OutT]:
    # A fallback model names its members ("fallback:google,google"); the first is the usual one.
    provider = model.system.removeprefix("fallback:").split(",")[0]
    started = time.perf_counter()
    try:
        result = await agent.run(prompt, model=model, deps=deps, **options)
    except Exception as error:
        await record(
            refs,
            purpose,
            provider=provider,
            model=model.model_name,
            tokens_in=0,
            tokens_out=0,
            latency_ms=int((time.perf_counter() - started) * 1000),
            error=f"{type(error).__name__}: {error}",
        )
        raise
    usage = result.usage
    await record(
        refs,
        purpose,
        provider=result.response.provider_name or provider,
        # With a fallback model, the one that answered.
        model=result.response.model_name or model.model_name,
        tokens_in=usage.input_tokens,
        tokens_out=usage.output_tokens,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    return result
