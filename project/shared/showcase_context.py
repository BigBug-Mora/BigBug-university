"""Internal Property contract for showcase jobs."""

from uuid import UUID

from .inspection_context import InspectionContext

SHOWCASE_ACCOUNT_HEADER = "X-EstateFlow-Showcase-Account"
SHOWCASE_CONTEXT_PATH = "/internal/listings/{listing_id}/revisions/{revision_id}/showcase-context"
SHOWCASE_RESULT_PATH = "/internal/listings/{listing_id}/revisions/{revision_id}/showcase-results/{job_id}"


class ShowcaseContext(InspectionContext):
    prior_gallery_order: list[UUID]
