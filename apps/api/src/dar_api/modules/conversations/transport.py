"""How a message physically leaves: Meta's Graph API in production, a fake everywhere else.

Only the send guard calls a transport.
"""

import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

import httpx

from dar_api.core.config import get_settings

TIMEOUT_S = 15.0


class TransportRefused(Exception):
    """Meta definitely did not accept the message: safe to call it failed."""


class TransportUnknown(Exception):
    """No clear answer (timeout, 5xx): the message may have gone, so it is never resent blindly."""


class Transport(Protocol):
    async def send(
        self, *, phone_number_id: str, token: str, payload: dict[str, Any]
    ) -> str:
        """Returns Meta's message id (wamid)."""
        ...

    async def fetch_media(self, *, media_id: str, token: str) -> tuple[bytes, str]:
        """An inbound attachment's bytes and MIME type."""
        ...


class MetaTransport:
    def __init__(self, graph_version: str) -> None:
        self.base = f"https://graph.facebook.com/{graph_version}"

    async def send(
        self, *, phone_number_id: str, token: str, payload: dict[str, Any]
    ) -> str:
        url = f"{self.base}/{phone_number_id}/messages"
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
                response = await client.post(
                    url, json=payload, headers={"Authorization": f"Bearer {token}"}
                )
        except httpx.ConnectError as error:
            raise TransportRefused(f"Could not reach Meta: {error}") from error
        except httpx.HTTPError as error:
            raise TransportUnknown(f"No answer from Meta: {error}") from error
        if response.status_code >= 500:
            raise TransportUnknown(f"Meta answered {response.status_code}.")
        data = response.json()
        if response.status_code >= 400:
            problem = data.get("error", {})
            raise TransportRefused(f"{problem.get('code')}: {problem.get('message')}")
        return str(data["messages"][0]["id"])

    async def fetch_media(self, *, media_id: str, token: str) -> tuple[bytes, str]:
        # Meta hands out a short-lived URL first; the download needs the same token.
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            found = await client.get(f"{self.base}/{media_id}", headers=headers)
            found.raise_for_status()
            info = found.json()
            media = await client.get(info["url"], headers=headers)
            media.raise_for_status()
        return media.content, str(info["mime_type"])


@dataclass
class FakeTransport:
    """Records what would have been sent; tests read `sent` and may set `fail_with`."""

    sent: list[dict[str, Any]] = field(default_factory=list)
    fail_with: Exception | None = None

    async def send(
        self, *, phone_number_id: str, token: str, payload: dict[str, Any]
    ) -> str:
        if self.fail_with:
            raise self.fail_with
        self.sent.append({"phone_number_id": phone_number_id, **payload})
        return f"wamid.fake.{uuid.uuid4().hex}"

    async def fetch_media(self, *, media_id: str, token: str) -> tuple[bytes, str]:
        return f"fake audio {media_id}".encode(), "audio/ogg; codecs=opus"


FAKE = FakeTransport()


@lru_cache
def current_transport() -> Transport:
    settings = get_settings()
    if settings.sends_for_real:
        return MetaTransport(settings.whatsapp_graph_version)
    return FAKE
