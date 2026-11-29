"""Use the persisted showcase claim to read bounded publishable evidence."""

import asyncio
import os
from dataclasses import dataclass
from uuid import UUID

import httpx2 as httpx

from project.shared.showcase_context import SHOWCASE_ACCOUNT_HEADER, SHOWCASE_CONTEXT_PATH, ShowcaseContext

from .executors import PermanentFailure
from .inspection_evidence import InspectionEvidence, InspectionReader, PhotoEvidence


@dataclass(frozen=True)
class ShowcaseEvidence(InspectionEvidence):
    prior_gallery_order: tuple[UUID, ...]


class ShowcaseReader(InspectionReader):
    evidence_kind = "showcase"

    @classmethod
    def from_env(cls):
        return cls(os.environ["ESTATEFLOW_PROPERTY_BASE_URL"],
                   os.environ["ESTATEFLOW_INSPECTION_STORAGE_ORIGIN"],
                   os.environ["ESTATEFLOW_SHOWCASE_WORKER_TO_PROPERTY_TOKEN"])

    def load(self, claim, checkpoint) -> ShowcaseEvidence:
        return asyncio.run(self.load_async(claim, checkpoint))

    async def load_async(self, claim, checkpoint) -> ShowcaseEvidence:
        if claim.job["job_kind"] != "generate_showcase":
            raise PermanentFailure("invalid_showcase_job")
        pointer = claim.job["expected_showcase_id"]
        params = {"expected_showcase_id": str(pointer)} if pointer is not None else None
        async with httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False,
                                     transport=self._transport) as client:
            context = await self._read_context(client, claim, checkpoint, SHOWCASE_CONTEXT_PATH,
                                               SHOWCASE_ACCOUNT_HEADER, ShowcaseContext, params=params)
            photos = []
            for photo in context.photos:
                photos.append(PhotoEvidence(photo.photo_id, photo.content_type,
                                            await self._photo(client, photo, checkpoint)))
        return ShowcaseEvidence(context.listing_id, context.input_revision_id, context.property_type,
                                context.facts, tuple(photos), tuple(context.prior_gallery_order))
