import enum
from datetime import datetime

from sqlalchemy import DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import (
    AgencyOwned,
    Base,
    CreatedMixin,
    IdMixin,
    UpdatedMixin,
    pg_enum,
)


class Language(enum.StrEnum):
    TN_DERJA = "tn_derja"
    FR = "fr"
    AR = "ar"
    EN = "en"


class Script(enum.StrEnum):
    ARABIC = "arabic"
    LATIN = "latin"


class Customer(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """Anyone the agency deals with: buyers, renters, tenants and owners alike."""

    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("agency_id", "phone"),)

    full_name: Mapped[str] = mapped_column(Text)
    # E.164 ("+21620123456"), the key WhatsApp messages arrive under.
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(Text)
    # Set from what the customer asked for or wrote in, never guessed from a name.
    language: Mapped[Language | None] = mapped_column(pg_enum(Language, "language"))
    script: Mapped[Script | None] = mapped_column(pg_enum(Script, "script"))
    source: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    # Law 2004-63 Art. 30: advertising needs its own express consent, recorded with its date.
    marketing_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # Set by an erasure: the row stays for the legal ledgers, the identity on it is gone.
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
