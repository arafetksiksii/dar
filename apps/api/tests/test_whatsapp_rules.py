from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet, InvalidToken

from dar_api.core.config import get_settings
from dar_api.core.sealing import seal, unseal
from dar_api.modules.conversations.meta import (
    inbound_content,
    signature_valid,
    status_advances,
    webhook_items,
    window_open,
)
from dar_api.modules.conversations.models import MessageKind
from dar_api.modules.conversations.models import MessageStatus as S
from tests.whatsapp_payloads import envelope, signed, status, text_message

SECRET = "app-secret"
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


def test_a_body_signed_with_the_app_secret_is_accepted() -> None:
    raw, headers = signed({"a": 1}, SECRET)
    assert signature_valid(raw, headers["X-Hub-Signature-256"], SECRET)


@pytest.mark.parametrize(
    "header",
    [None, "", "sha256=00", "sha1=abc"],
    ids=["missing", "empty", "wrong-digest", "wrong-scheme"],
)
def test_a_bad_signature_is_refused(header: str | None) -> None:
    raw, _ = signed({"a": 1}, SECRET)
    assert not signature_valid(raw, header, SECRET)


def test_a_body_changed_after_signing_is_refused() -> None:
    raw, headers = signed({"a": 1}, SECRET)
    assert not signature_valid(raw + b" ", headers["X-Hub-Signature-256"], SECRET)


def test_the_window_is_open_for_24_hours_after_the_customer_wrote() -> None:
    assert window_open(NOW - timedelta(hours=23, minutes=59), NOW)
    assert not window_open(NOW - timedelta(hours=24), NOW)
    assert not window_open(None, NOW)


@pytest.mark.parametrize(
    ("current", "new", "advances"),
    [
        (S.QUEUED, S.SENT, True),
        (S.SENT, S.DELIVERED, True),
        (S.DELIVERED, S.READ, True),
        (S.UNKNOWN, S.DELIVERED, True),  # a callback settles an unclear send
        (S.READ, S.DELIVERED, False),  # late callback
        (S.DELIVERED, S.SENT, False),
        (S.SENT, S.FAILED, True),
        (S.DELIVERED, S.FAILED, False),
        (S.RECEIVED, S.READ, False),  # inbound messages have no delivery states
    ],
)
def test_a_status_only_moves_forward(current: S, new: S, advances: bool) -> None:
    assert status_advances(current, new) is advances


def test_a_webhook_is_split_into_messages_and_statuses() -> None:
    body = text_message(
        "111", wa_id="21620123456", wamid="wamid.A", body="Salam", timestamp=1
    )
    body["entry"].append(
        status("111", wamid="wamid.B", state="read", wa_id="21620123456", timestamp=2)[
            "entry"
        ][0]
    )
    items = webhook_items(body)
    assert [(i.kind, i.event_key) for i in items] == [
        ("message", "wamid.A"),
        ("status", "wamid.B:read"),
    ]
    assert items[0].phone_number_id == "111"
    assert items[0].payload["profile_name"] == "Sami"


def test_changes_that_are_not_messages_are_skipped() -> None:
    body = envelope("111", {})
    body["entry"][0]["changes"][0]["field"] = "account_update"
    assert webhook_items(body) == []


def test_a_voice_note_keeps_its_media_reference() -> None:
    content = inbound_content(
        {
            "type": "audio",
            "audio": {
                "id": "MEDIA_ID",
                "mime_type": "audio/ogg; codecs=opus",
                "voice": True,
            },
        }
    )
    assert content.kind is MessageKind.AUDIO
    assert content.media == {
        "id": "MEDIA_ID",
        "mime_type": "audio/ogg; codecs=opus",
        "voice": True,
    }


def test_a_tapped_button_reads_as_its_words() -> None:
    content = inbound_content(
        {
            "type": "interactive",
            "interactive": {
                "type": "button_reply",
                "button_reply": {"id": "yes", "title": "Oui"},
            },
        }
    )
    assert (content.kind, content.body) == (MessageKind.TEXT, "Oui")


def test_an_unknown_type_is_kept_not_dropped() -> None:
    content = inbound_content({"type": "sticker", "sticker": {"id": "S1"}})
    assert content.kind is MessageKind.OTHER
    assert content.media == {"sticker": {"id": "S1"}}


def test_a_sealed_token_opens_only_with_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "sealing_key", Fernet.generate_key().decode())
    sealed = seal("EAAG-token")
    assert "EAAG" not in sealed
    assert unseal(sealed) == "EAAG-token"
    monkeypatch.setattr(get_settings(), "sealing_key", Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        unseal(sealed)
