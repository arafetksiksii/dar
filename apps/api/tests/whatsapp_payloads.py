"""Webhook bodies in the shapes Meta documents for the WhatsApp Cloud API."""

import hashlib
import hmac
import json
from typing import Any


def envelope(phone_number_id: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "102290129340398",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "21671000000",
                                "phone_number_id": phone_number_id,
                            },
                            **value,
                        },
                    }
                ],
            }
        ],
    }


def text_message(
    phone_number_id: str,
    *,
    wa_id: str,
    wamid: str,
    body: str,
    timestamp: int,
    name: str = "Sami",
) -> dict[str, Any]:
    return envelope(
        phone_number_id,
        {
            "contacts": [{"profile": {"name": name}, "wa_id": wa_id}],
            "messages": [
                {
                    "from": wa_id,
                    "id": wamid,
                    "timestamp": str(timestamp),
                    "type": "text",
                    "text": {"body": body},
                }
            ],
        },
    )


def voice_message(
    phone_number_id: str, *, wa_id: str, wamid: str, media_id: str, timestamp: int
) -> dict[str, Any]:
    return envelope(
        phone_number_id,
        {
            "contacts": [{"profile": {"name": "Sami"}, "wa_id": wa_id}],
            "messages": [
                {
                    "from": wa_id,
                    "id": wamid,
                    "timestamp": str(timestamp),
                    "type": "audio",
                    "audio": {
                        "id": media_id,
                        "mime_type": "audio/ogg; codecs=opus",
                        "voice": True,
                    },
                }
            ],
        },
    )


def image_message(
    phone_number_id: str,
    *,
    wa_id: str,
    wamid: str,
    media_id: str,
    caption: str,
    timestamp: int,
) -> dict[str, Any]:
    return envelope(
        phone_number_id,
        {
            "contacts": [{"profile": {"name": "Sami"}, "wa_id": wa_id}],
            "messages": [
                {
                    "from": wa_id,
                    "id": wamid,
                    "timestamp": str(timestamp),
                    "type": "image",
                    "image": {
                        "id": media_id,
                        "mime_type": "image/jpeg",
                        "caption": caption,
                    },
                }
            ],
        },
    )


def status(
    phone_number_id: str,
    *,
    wamid: str,
    state: str,
    wa_id: str,
    timestamp: int,
    errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": wamid,
        "status": state,
        "timestamp": str(timestamp),
        "recipient_id": wa_id,
    }
    if errors:
        item["errors"] = errors
    return envelope(phone_number_id, {"statuses": [item]})


def signed(body: dict[str, Any], secret: str) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    digest = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {
        "X-Hub-Signature-256": f"sha256={digest}",
        "Content-Type": "application/json",
    }
