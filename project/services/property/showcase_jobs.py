"""Project publishable evidence and apply generated showcases under the listing lock."""

from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request

from project.shared.inspection_context import InspectionPhoto
from project.shared.showcase_context import (
    SHOWCASE_ACCOUNT_HEADER, SHOWCASE_CONTEXT_PATH, SHOWCASE_RESULT_PATH, ShowcaseContext,
)

from .actor import NO_STORE
from .database import owned_listing, transaction
from .inspection import road_width, standard_facts
from .models import SaveShowcase, ShowcaseContent
from .publication import insert_showcase
from .storage import get_storage


PUBLIC_FIELDS = ("district", "town", "entered_price", "price_basis", "price_area_unit",
                 "currency", "price_negotiable")


def read_context(db, listing_id, revision_id, account_id, expected_showcase_id):
    owned_listing(db, listing_id, account_id)
    revision = db.execute(
        "SELECT * FROM property.listing_revisions WHERE listing_id=%s AND id=%s",
        (listing_id, revision_id),
    ).fetchone()
    if revision is None:
        raise HTTPException(404, "Revision unavailable", headers=NO_STORE)
    facts = standard_facts(revision, additional_fields=PUBLIC_FIELDS)
    approved = db.execute(
        """SELECT 1 FROM property.revision_facts WHERE listing_id=%s AND revision_id=%s
           AND fact_key='access_road_width' AND approved_for_public""", (listing_id, revision_id),
    ).fetchone()
    if approved:
        facts["access_road_width"] = road_width(db, listing_id, revision_id)
    rows = db.execute(
        """SELECT p.id,p.content_type,p.size_bytes,p.object_key,p.object_version
           FROM property.revision_photos r JOIN property.photos p ON p.id=r.photo_id
           WHERE r.listing_id=%s AND r.revision_id=%s AND p.upload_status='verified'
           ORDER BY r.display_order""", (listing_id, revision_id),
    ).fetchall()
    photos = [InspectionPhoto(photo_id=row["id"], content_type=row["content_type"],
                              size_bytes=row["size_bytes"], url=get_storage().read(row, internal=True))
              for row in rows]
    attached = {photo.photo_id for photo in photos}
    prior = db.execute(
        """SELECT g.photo_id FROM property.showcase_photos g
           JOIN property.showcase_revisions s ON s.id=g.showcase_id
           WHERE s.listing_id=%s AND s.id=%s ORDER BY g.display_order""",
        (listing_id, expected_showcase_id),
    ).fetchall()
    return ShowcaseContext(listing_id=listing_id, input_revision_id=revision_id,
                           property_type=revision["property_type"], facts=facts, photos=photos,
                           prior_gallery_order=[row["photo_id"] for row in prior if row["photo_id"] in attached])


def apply_result(db, listing_id, revision_id, account_id, job_id, command):
    listing = owned_listing(db, listing_id, account_id, lock=True)
    replay = db.execute(
        """SELECT id,source_revision_id FROM property.showcase_revisions
           WHERE listing_id=%s AND source_job_id=%s""", (listing_id, job_id),
    ).fetchone()
    if replay:
        if replay["source_revision_id"] != revision_id:
            raise HTTPException(409, "Job belongs to another revision", headers=NO_STORE)
        return {"status": "saved", "showcase_id": replay["id"]}
    if revision_id != listing["current_draft_revision_id"]:
        exists = db.execute(
            "SELECT 1 FROM property.listing_revisions WHERE listing_id=%s AND id=%s",
            (listing_id, revision_id),
        ).fetchone()
        if exists is None:
            raise HTTPException(404, "Revision unavailable", headers=NO_STORE)
        return {"status": "superseded", "showcase_id": None}
    if command.parent_showcase_id != listing["current_showcase_id"]:
        return {"status": "superseded", "showcase_id": None}
    saved = insert_showcase(db, listing_id, command, source_job_id=job_id)
    return {"status": "saved", "showcase_id": saved["id"]}


def showcase_job_routes(authentication):
    router = APIRouter()

    def worker_account(request):
        if authentication is None:
            raise HTTPException(503, "Service unavailable", headers=NO_STORE)
        authentication.require_caller(request, {"showcase-worker"})
        accounts = request.headers.getlist(SHOWCASE_ACCOUNT_HEADER)
        try:
            if len(accounts) == 1:
                return UUID(accounts[0])
        except ValueError:
            pass
        raise HTTPException(422, "Check the showcase account.", headers=NO_STORE)

    @router.get(SHOWCASE_CONTEXT_PATH)
    def context(listing_id: UUID, revision_id: UUID, request: Request,
                expected_showcase_id: UUID | None = None) -> ShowcaseContext:
        account = worker_account(request)
        with transaction() as db:
            return read_context(db, listing_id, revision_id, account, expected_showcase_id)

    @router.post(SHOWCASE_RESULT_PATH)
    def deliver(listing_id: UUID, revision_id: UUID, job_id: UUID, request: Request,
                content: ShowcaseContent, expected_showcase_id: UUID | None = None):
        account = worker_account(request)
        command = SaveShowcase(**content.model_dump(), action_id=uuid4(),
                               source_revision_id=revision_id, parent_showcase_id=expected_showcase_id)
        with transaction() as db:
            return apply_result(db, listing_id, revision_id, account, job_id, command)

    return router
