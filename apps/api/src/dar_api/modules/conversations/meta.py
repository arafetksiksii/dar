"""Pure rules about Meta's WhatsApp Cloud API: signatures, payload shapes, the window, statuses."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from dar_api.modules.conversations.models import MessageKind, MessageStatus

# Meta lets a business answer free-form for 24 hours after the customer's last message.
SERVICE_WINDOW = timedelta(hours=24)

MEDIA_KINDS = {
    "image": MessageKind.IMAGE,
    "audio": MessageKind.AUDIO,
    "video": MessageKind.VIDEO,
    "document": MessageKind.DOCUMENT,
}

# Callbacks arrive out of order; a status only ever moves forward.
STATUS_RANK = {
    MessageStatus.QUEUED: 0,
    MessageStatus.UNKNOWN: 0,
    MessageStatus.SENT: 1,
    MessageStatus.FAILED: 1,
    MessageStatus.DELIVERED: 2,
    MessageStatus.READ: 3,
}


def signature_valid(body: bytes, header: str | None, app_secret: str) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def window_open(last_inbound_at: datetime | None, now: datetime) -> bool:
    return last_inbound_at is not None and now - last_inbound_at < SERVICE_WINDOW


def status_advances(current: MessageStatus, new: MessageStatus) -> bool:
    if current not in STATUS_RANK or new not in STATUS_RANK:
        return False
    # A failure after delivery is noise; a failure before it is the truth.
    if new is MessageStatus.FAILED:
        return STATUS_RANK[current] <= STATUS_RANK[MessageStatus.SENT]
    return STATUS_RANK[new] > STATUS_RANK[current]


@dataclass(frozen=True)
class WebhookItem:
    """One message or status from a webhook, with the number it arrived on."""

    phone_number_id: str
    kind: str  # "message" or "status"
    event_key: str
    provider_message_id: str
    payload: dict[str, Any]


def webhook_items(body: dict[str, Any]) -> list[WebhookItem]:
    """Flattens entry[].changes[].value into items; anything not about messages is skipped."""
    items: list[WebhookItem] = []
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            if change.get("field") != "messages":
                continue
            value = change.get("value", {})
            number = str(value.get("metadata", {}).get("phone_number_id", ""))
            names = {
                c.get("wa_id"): c.get("profile", {}).get("name")
                for c in value.get("contacts", [])
            }
            for message in value.get("messages", []):
                payload = {**message, "profile_name": names.get(message.get("from"))}
                items.append(
                    WebhookItem(
                        number, "message", message["id"], message["id"], payload
                    )
                )
            for status in value.get("statuses", []):
                key = f"{status['id']}:{status['status']}"
                items.append(WebhookItem(number, "status", key, status["id"], status))
    return items


@dataclass(frozen=True)
class InboundContent:
    kind: MessageKind
    body: str | None
    media: dict[str, Any] | None


def inbound_content(message: dict[str, Any]) -> InboundContent:
    kind = message.get("type", "")
    if kind == "text":
        return InboundContent(MessageKind.TEXT, message["text"]["body"], None)
    if kind in MEDIA_KINDS:
        media = message[kind]
        return InboundContent(MEDIA_KINDS[kind], media.get("caption"), media)
    if kind == "location":
        return InboundContent(MessageKind.LOCATION, None, message["location"])
    if reply := _button_text(message):
        return InboundContent(MessageKind.TEXT, reply, {kind: message.get(kind)})
    return InboundContent(MessageKind.OTHER, None, {kind: message.get(kind)})


def _button_text(message: dict[str, Any]) -> str | None:
    """Quick-reply buttons and list picks read as the words the customer tapped."""
    if message.get("type") == "button":
        return str(message["button"].get("text") or "") or None
    if message.get("type") == "interactive":
        picked = message["interactive"]
        reply = picked.get("button_reply") or picked.get("list_reply") or {}
        return str(reply.get("title") or "") or None
    return None


def provider_time(timestamp: str | int) -> datetime:
    return datetime.fromtimestamp(int(timestamp), UTC)


def status_error(status: dict[str, Any]) -> str | None:
    errors = status.get("errors") or []
    if not errors:
        return None
    first = errors[0]
    details = first.get("error_data", {}).get("details")
    return f"{first.get('code')}: {first.get('title')}" + (
        f" ({details})" if details else ""
    )
