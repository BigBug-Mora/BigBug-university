"""Load inspection evidence using only the identity on a durable worker claim."""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable
from uuid import UUID

import httpx2 as httpx
from pydantic import ValidationError

from project.shared.inspection_context import (
    INSPECTION_ACCOUNT_HEADER, INSPECTION_CONTEXT_PATH, InspectionContext, InspectionFact,
    PhotoContentType,
)
from project.shared.service_auth import SERVICE_TOKEN_HEADER

from .executors import PermanentFailure, TransientFailure

if TYPE_CHECKING:
    from .claims import Claim


MAX_CONTEXT_BYTES = 192 * 1024
TRANSFER_SECONDS = 10


@dataclass(frozen=True)
class PhotoEvidence:
    photo_id: UUID
    content_type: PhotoContentType
    content: bytes | None = field(repr=False)


@dataclass(frozen=True)
class InspectionEvidence:
    listing_id: UUID
    input_revision_id: UUID
    property_type: str
    facts: dict[str, InspectionFact]
    photos: tuple[PhotoEvidence, ...]


class InvalidBody(Exception):
    pass


def origin(url: httpx.URL):
    if url.scheme not in ("http", "https") or not url.host or url.userinfo or url.fragment:
        raise ValueError("Expected an HTTP(S) URL without credentials or fragment")
    return url.scheme, url.raw_host, url.port


def service_origin(value: str) -> httpx.URL:
    url = httpx.URL(value)
    origin(url)
    if url.path != "/" or url.query:
        raise ValueError("Expected an origin without a path or query")
    return url


async def read_body(response: httpx.Response, limit: int, checkpoint: Callable[[], None]) -> bytes:
    content = bytearray()
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise InvalidBody
    async for chunk in response.aiter_bytes():
        checkpoint()
        if len(content) + len(chunk) > limit:
            raise InvalidBody
        content.extend(chunk)
    checkpoint()
    return bytes(content)


class InspectionReader:
    def __init__(self, property_url: str, storage_url: str, token: str, *, transport=None):
        self.property_url = service_origin(property_url)
        self.storage_origin = origin(service_origin(storage_url))
        if not token or not token.isascii():
            raise ValueError("Configure the inspection worker credential")
        self._token = token
        self._transport = transport

    @classmethod
    def from_env(cls):
        return cls(os.environ["ESTATEFLOW_PROPERTY_BASE_URL"],
                   os.environ["ESTATEFLOW_INSPECTION_STORAGE_ORIGIN"],
                   os.environ["ESTATEFLOW_WORKER_TO_PROPERTY_TOKEN"])

    def load(self, claim: Claim, checkpoint: Callable[[], None]) -> InspectionEvidence:
        if claim.job["job_kind"] != "inspect_listing":
            raise PermanentFailure("invalid_inspection_job")
        return asyncio.run(self._load(claim, checkpoint))

    async def _load(self, claim, checkpoint):
        photos = []
        async with httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False,
                                     transport=self._transport) as client:
            context = await self._context(client, claim, checkpoint)
            for photo in context.photos:
                content = await self._photo(client, photo, checkpoint)
                photos.append(PhotoEvidence(photo.photo_id, photo.content_type, content))
        return InspectionEvidence(context.listing_id, context.input_revision_id,
                                  context.property_type, context.facts, tuple(photos))

    async def _context(self, client, claim, checkpoint):
        listing_id = claim.job["listing_id"]
        revision_id = claim.job["input_revision_id"]
        path = INSPECTION_CONTEXT_PATH.format(listing_id=listing_id, revision_id=revision_id)
        headers = {SERVICE_TOKEN_HEADER: self._token,
                   INSPECTION_ACCOUNT_HEADER: str(claim.job["requested_by_account_id"]),
                   "Accept-Encoding": "identity"}
        checkpoint()
        try:
            async with (asyncio.timeout(TRANSFER_SECONDS),
                        client.stream("GET", self.property_url.copy_with(path=path), headers=headers) as response):
                if response.status_code in (408, 429) or response.status_code >= 500:
                    raise TransientFailure("inspection_context_unavailable")
                if response.status_code != 200:
                    raise PermanentFailure("inspection_context_denied")
                context = InspectionContext.model_validate_json(await read_body(response, MAX_CONTEXT_BYTES, checkpoint))
        except (httpx.HTTPError, TimeoutError):
            raise TransientFailure("inspection_context_unavailable") from None
        except (InvalidBody, ValidationError):
            raise PermanentFailure("invalid_inspection_context") from None
        if (context.listing_id != listing_id or context.input_revision_id != revision_id
                or len({photo.photo_id for photo in context.photos}) != len(context.photos)):
            raise PermanentFailure("invalid_inspection_context")
        return context

    async def _photo(self, client, photo, checkpoint):
        checkpoint()
        if photo.url is None:
            return None
        try:
            url = httpx.URL(photo.url)
            if origin(url) != self.storage_origin:
                raise ValueError
        except (httpx.InvalidURL, ValueError):
            raise PermanentFailure("invalid_inspection_photo_origin") from None

        try:
            async with (asyncio.timeout(TRANSFER_SECONDS),
                        client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response):
                if response.status_code in (401, 403, 408, 429) or response.status_code >= 500:
                    raise TransientFailure("inspection_photo_unavailable")
                if response.status_code != 200 or response.headers.get("Content-Type") != photo.content_type:
                    return None
                content = await read_body(response, photo.size_bytes, checkpoint)
                return content if len(content) == photo.size_bytes else None
        except (httpx.HTTPError, TimeoutError):
            raise TransientFailure("inspection_photo_unavailable") from None
        except InvalidBody:
            return None
