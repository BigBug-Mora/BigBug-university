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
from .http_body import InvalidBody, read_body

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


class InspectionReader:
    evidence_kind = "inspection"

    def __init__(self, property_url: str, storage_url: str, token: str, *, transport=None):
        self.property_url = service_origin(property_url)
        self.storage_origin = origin(service_origin(storage_url))
        if not token or not token.isascii():
            raise ValueError(f"Configure the {self.evidence_kind} worker credential")
        self._token = token
        self._transport = transport

    @classmethod
    def from_env(cls):
        return cls(os.environ["ESTATEFLOW_PROPERTY_BASE_URL"],
                   os.environ["ESTATEFLOW_INSPECTION_STORAGE_ORIGIN"],
                   os.environ["ESTATEFLOW_WORKER_TO_PROPERTY_TOKEN"])

    def load(self, claim: Claim, checkpoint: Callable[[], None]) -> InspectionEvidence:
        return asyncio.run(self.load_async(claim, checkpoint))

    async def load_async(self, claim: Claim, checkpoint: Callable[[], None]) -> InspectionEvidence:
        if claim.job["job_kind"] != "inspect_listing":
            raise PermanentFailure("invalid_inspection_job")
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
        return await self._read_context(client, claim, checkpoint, INSPECTION_CONTEXT_PATH,
                                        INSPECTION_ACCOUNT_HEADER, InspectionContext)

    async def _read_context(self, client, claim, checkpoint, template, account_header, schema, *, params=None):
        listing_id = claim.job["listing_id"]
        revision_id = claim.job["input_revision_id"]
        path = template.format(listing_id=listing_id, revision_id=revision_id)
        headers = {SERVICE_TOKEN_HEADER: self._token,
                   account_header: str(claim.job["requested_by_account_id"]),
                   "Accept-Encoding": "identity"}
        checkpoint()
        try:
            async with (asyncio.timeout(TRANSFER_SECONDS),
                        client.stream("GET", self.property_url.copy_with(path=path), headers=headers,
                                      params=params) as response):
                if response.status_code in (408, 429) or response.status_code >= 500:
                    raise TransientFailure(f"{self.evidence_kind}_context_unavailable")
                if response.status_code != 200:
                    raise PermanentFailure(f"{self.evidence_kind}_context_denied")
                context = schema.model_validate_json(await read_body(response, MAX_CONTEXT_BYTES, checkpoint))
        except (httpx.HTTPError, TimeoutError):
            raise TransientFailure(f"{self.evidence_kind}_context_unavailable") from None
        except (InvalidBody, ValidationError):
            raise PermanentFailure(f"invalid_{self.evidence_kind}_context") from None
        if (context.listing_id != listing_id or context.input_revision_id != revision_id
                or len({photo.photo_id for photo in context.photos}) != len(context.photos)):
            raise PermanentFailure(f"invalid_{self.evidence_kind}_context")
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
            raise PermanentFailure(f"invalid_{self.evidence_kind}_photo_origin") from None

        try:
            async with (asyncio.timeout(TRANSFER_SECONDS),
                        client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response):
                if response.status_code in (401, 403, 408, 429) or response.status_code >= 500:
                    raise TransientFailure(f"{self.evidence_kind}_photo_unavailable")
                if response.status_code != 200 or response.headers.get("Content-Type") != photo.content_type:
                    return None
                content = await read_body(response, photo.size_bytes, checkpoint)
                return content if len(content) == photo.size_bytes else None
        except (httpx.HTTPError, TimeoutError):
            raise TransientFailure(f"{self.evidence_kind}_photo_unavailable") from None
        except InvalidBody:
            return None
