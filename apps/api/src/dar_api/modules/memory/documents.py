"""Versioned markdown documents: which paths exist, checked bullet edits, and version writes.

Paths name subjects by id, never by a name or phone number, so erasing a customer never leaves
their name in a path.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import column, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.memory.facts import Author
from dar_api.modules.memory.models import Document

# Small enough that every document the agent reads fits its prompt whole.
MAX_DOC_CHARS = 8000
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_SLUG = r"[a-z0-9]+(?:-[a-z0-9]+){0,5}"
PATHS = re.compile(
    rf"^(agency/(rules|style)\.md"
    rf"|agency/playbooks/{_SLUG}\.md"
    rf"|customers/{_UUID}/profile\.md"
    rf"|properties/{_UUID}/notes\.md)$"
)

# The current version of every document, as a view so SQL readers need no DISTINCT ON of their own.
heads = table("memory_document_heads", column("id"))

Line = Annotated[str, Field(min_length=2, max_length=300)]
Path = Annotated[str, Field(pattern=PATHS.pattern)]


class AddLine(BaseModel):
    op: Literal["add"]
    path: Path
    heading: Annotated[str, Field(min_length=1, max_length=80)]
    line: Line


class UpdateLine(BaseModel):
    op: Literal["update"]
    path: Path
    old: Line
    new: Line


class RemoveLine(BaseModel):
    op: Literal["remove"]
    path: Path
    old: Line


AnyEdit = AddLine | UpdateLine | RemoveLine
Edit = Annotated[AnyEdit, Field(discriminator="op")]


class EditRejected(ValueError):
    """The edit does not fit the document as it is; nothing was changed."""


def check_path(path: str) -> str:
    if not PATHS.match(path):
        raise EditRejected(f"{path} is not a memory document")
    return path


def _bullet(text: str) -> str:
    return "- " + text.strip().removeprefix("- ").strip()


def _find(lines: list[str], target: str) -> int:
    wanted = _bullet(target)
    matches = [i for i, line in enumerate(lines) if line.strip() == wanted]
    # The agent may only change a line that is really there, and only one.
    if len(matches) != 1:
        found = "not found" if not matches else "found more than once"
        raise EditRejected(f"line {found}: {wanted!r}")
    return matches[0]


def _add(lines: list[str], heading: str, line: str) -> None:
    bullet = _bullet(line)
    if any(existing.strip() == bullet for existing in lines):
        raise EditRejected(f"already there: {bullet!r}")
    title = f"## {heading.strip()}"
    if title not in lines:
        lines.extend(["", title] if lines else [title])
    start = lines.index(title)
    end = start + 1
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    # After the section's last bullet, before the blank lines that separate sections.
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, bullet)


def apply_edit(body: str, edit: AnyEdit) -> str:
    """Pure: the document after one edit, or EditRejected. No database, no model."""
    lines = body.splitlines()
    match edit:
        case AddLine():
            _add(lines, edit.heading, edit.line)
        case UpdateLine():
            lines[_find(lines, edit.old)] = _bullet(edit.new)
        case RemoveLine():
            del lines[_find(lines, edit.old)]
    return check_size("\n".join(lines).strip() + "\n")


def check_size(body: str) -> str:
    if len(body) > MAX_DOC_CHARS:
        raise EditRejected(f"longer than {MAX_DOC_CHARS} characters; shorten it first")
    return body


async def head(session: AsyncSession, agency_id: UUID, path: str) -> Document | None:
    return await session.scalar(
        select(Document)
        .where(Document.agency_id == agency_id, Document.path == path)
        .order_by(Document.version.desc())
        .limit(1)
    )


async def write_version(
    session: AsyncSession,
    agency_id: UUID,
    path: str,
    body: str,
    *,
    author: Author,
    reason: str,
) -> Document | None:
    """Adds the next version, or nothing when the body is unchanged.

    Two writers on one path collide on (agency, path, version); the loser's transaction fails
    rather than silently overwriting.
    """
    check_size(body)
    latest = await head(session, agency_id, check_path(path))
    if latest is not None and latest.body == body:
        return None
    doc = Document(
        agency_id=agency_id,
        path=path,
        version=(latest.version + 1) if latest else 1,
        body=body,
        author_kind=author.kind,
        author_id=author.id,
        reason=reason[:500],
    )
    session.add(doc)
    await session.flush()
    await session.refresh(doc)
    return doc


@dataclass(frozen=True)
class AppliedEdits:
    written: list[Document]
    rejected: list[tuple[AnyEdit, str]]


async def apply_edits(
    session: AsyncSession,
    agency_id: UUID,
    edits: Sequence[AnyEdit],
    *,
    author: Author,
    reason: str,
) -> AppliedEdits:
    """Applies what fits, rejects what does not, and writes one version per changed document."""
    bodies: dict[str, str] = {}
    for path in dict.fromkeys(e.path for e in edits):
        latest = await head(session, agency_id, path)
        bodies[path] = latest.body if latest else ""
    rejected: list[tuple[AnyEdit, str]] = []
    for edit in edits:
        try:
            bodies[edit.path] = apply_edit(bodies[edit.path], edit)
        except EditRejected as error:
            rejected.append((edit, str(error)))
    written = [
        doc
        for path, body in bodies.items()
        if (
            doc := await write_version(
                session, agency_id, path, body, author=author, reason=reason
            )
        )
    ]
    return AppliedEdits(written, rejected)


async def revert(
    session: AsyncSession, agency_id: UUID, path: str, version: int, *, author: Author
) -> Document | None:
    """Brings an old version back as a new one: history is never rewritten."""
    old = await session.scalar(
        select(Document).where(
            Document.agency_id == agency_id,
            Document.path == path,
            Document.version == version,
        )
    )
    if old is None:
        raise LookupError("no such version")
    return await write_version(
        session,
        agency_id,
        path,
        old.body,
        author=author,
        reason=f"Reverted to version {version}",
    )


async def list_heads(
    session: AsyncSession, agency_id: UUID, prefix: str = ""
) -> Sequence[Document]:
    rows = await session.scalars(
        select(Document)
        .join(heads, heads.c.id == Document.id)
        .where(
            Document.agency_id == agency_id,
            Document.path.startswith(prefix, autoescape=True),
        )
        .order_by(Document.path)
    )
    return rows.all()


async def versions(
    session: AsyncSession, agency_id: UUID, path: str
) -> Sequence[Document]:
    rows = await session.scalars(
        select(Document)
        .where(Document.agency_id == agency_id, Document.path == path)
        .order_by(Document.version.desc())
    )
    return rows.all()
