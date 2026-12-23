"""Text to vectors. Search and indexing take an Embedder, so tests use the fake and never Gemini."""

import enum
import hashlib
import math
import re
from typing import Protocol

import httpx

from dar_api.modules.memory.models import EMBEDDING_DIMS


class Purpose(enum.StrEnum):
    """Retrieval is asymmetric: a query and a stored passage are embedded differently."""

    QUERY = "query"
    DOCUMENT = "document"


class Embedder(Protocol):
    # Stored on every chunk; changing the model or the size means a new name and a re-embed.
    name: str

    async def embed(self, texts: list[str], purpose: Purpose) -> list[list[float]]: ...


GEMINI_MODEL = "gemini-embedding-2"
GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:batchEmbedContents"
)
GEMINI_TIMEOUT_S = 30.0
GEMINI_BATCH = 100  # the API's limit on requests in one batch call


def gemini_text(text: str, purpose: Purpose) -> str:
    # gemini-embedding-2 takes no task_type; the task is written into the text instead.
    if purpose is Purpose.QUERY:
        return f"task: search result | query: {text}"
    return f"title: none | text: {text}"


class GeminiEmbedder:
    name = f"{GEMINI_MODEL}:{EMBEDDING_DIMS}"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def embed(self, texts: list[str], purpose: Purpose) -> list[list[float]]:
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=GEMINI_TIMEOUT_S) as client:
            for start in range(0, len(texts), GEMINI_BATCH):
                vectors += await self._batch(
                    client, texts[start : start + GEMINI_BATCH], purpose
                )
        return vectors

    async def _batch(
        self, client: httpx.AsyncClient, texts: list[str], purpose: Purpose
    ) -> list[list[float]]:
        response = await client.post(
            GEMINI_URL,
            headers={"x-goog-api-key": self._api_key},
            json={
                "requests": [
                    {
                        "model": f"models/{GEMINI_MODEL}",
                        "content": {"parts": [{"text": gemini_text(t, purpose)}]},
                        "output_dimensionality": EMBEDDING_DIMS,
                    }
                    for t in texts
                ]
            },
        )
        response.raise_for_status()
        return [e["values"] for e in response.json()["embeddings"]]


class FakeEmbedder:
    """Deterministic bag of hashed words: texts sharing words land close, as real ones roughly do."""

    name = f"fake:{EMBEDDING_DIMS}"

    async def embed(self, texts: list[str], purpose: Purpose) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    @staticmethod
    def _vector(text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIMS
        # Raw words, not normalised ones, so tests show what the normalised column adds.
        for word in re.findall(r"\w+", text.lower()):
            digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
            vector[int.from_bytes(digest) % EMBEDDING_DIMS] += 1.0
        if not any(vector):
            vector[0] = 1.0  # cosine distance to a zero vector is undefined
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]
