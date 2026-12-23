"""Meta's WhatsApp webhook: the subscription check and the signed event receiver."""

import json
import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
)

from dar_api.core.config import get_settings
from dar_api.modules.agent.turn import run_turn
from dar_api.modules.conversations.inbound import receive
from dar_api.modules.conversations.meta import signature_valid, webhook_items

router = APIRouter(prefix="/webhooks/whatsapp", tags=["webhooks"])
log = logging.getLogger("dar.webhook")


@router.get("")
async def verify(
    mode: Annotated[str, Query(alias="hub.mode")],
    token: Annotated[str, Query(alias="hub.verify_token")],
    challenge: Annotated[str, Query(alias="hub.challenge", max_length=200)],
) -> Response:
    expected = get_settings().whatsapp_verify_token
    if mode != "subscribe" or not expected or token != expected:
        raise HTTPException(403, "Verification failed.")
    return Response(challenge, media_type="text/plain")


@router.post("")
async def receive_events(
    request: Request,
    background: BackgroundTasks,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> dict[str, bool]:
    secret = get_settings().whatsapp_app_secret
    if not secret:
        raise HTTPException(503, "WhatsApp is not configured.")
    body = await request.body()
    if not signature_valid(body, x_hub_signature_256, secret):
        raise HTTPException(401, "Bad signature.")
    try:
        payload = json.loads(body)
    except ValueError as error:
        raise HTTPException(400, "Body is not JSON.") from error
    # ponytail: applied inline (a few small writes); move to a DBOS step if Meta's timeout is ever near.
    # Messages are committed before Meta gets its 200; the agent answers after, off the request.
    # TODO: run turns as DBOS workflows so a process that dies after the 200 resumes them; until
    # then a turn left pending or running by a crash waits for run_turn to be called again.
    for agency_id, message_id in await receive(webhook_items(payload)):
        background.add_task(run_turn, agency_id, message_id)
    return {"ok": True}
