"""Where photo files live: local disk in development, any S3-compatible store (R2) elsewhere.

Keys start with the agency and property ids, so one agency's files never share a prefix with
another's.
"""

import asyncio
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from dar_api.core.config import get_settings


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    async def delete(self, keys: list[str]) -> None: ...

    def public_url(self, key: str) -> str: ...


class LocalStorage:
    def __init__(self, root: str, public_url: str) -> None:
        self.root = Path(root)
        self.base = public_url.rstrip("/")

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        # Keys are built by us, but a stray ".." must never write outside the media folder.
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"key escapes the media folder: {key}")
        return path

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        await asyncio.to_thread(write)

    async def delete(self, keys: list[str]) -> None:
        def remove() -> None:
            for key in keys:
                self._path(key).unlink(missing_ok=True)

        await asyncio.to_thread(remove)

    def public_url(self, key: str) -> str:
        return f"{self.base}/{key}"


class S3Storage:
    def __init__(self, client: Any, bucket: str, public_url: str) -> None:
        self.client = client
        self.bucket = bucket
        self.base = public_url.rstrip("/")

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        # boto3 blocks; a thread keeps uploads off the event loop.
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            CacheControl="public, max-age=31536000, immutable",
        )

    async def delete(self, keys: list[str]) -> None:
        if keys:
            await asyncio.to_thread(
                self.client.delete_objects,
                Bucket=self.bucket,
                Delete={"Objects": [{"Key": k} for k in keys], "Quiet": True},
            )

    def public_url(self, key: str) -> str:
        return f"{self.base}/{key}"


@lru_cache
def current_storage() -> Storage:
    settings = get_settings()
    if settings.media_storage == "local":
        return LocalStorage(settings.media_dir, settings.media_public_url)
    if settings.media_storage != "s3" or not settings.s3_bucket:
        raise RuntimeError("MEDIA_STORAGE must be local, or s3 with S3_BUCKET set.")
    import boto3  # type: ignore[import-untyped]  # loaded only where S3 is used

    client = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key,
    )
    return S3Storage(client, settings.s3_bucket, settings.media_public_url)
