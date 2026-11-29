"""Seller-owned upload registration, verification, and recoverable upload states."""

import re
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import Field, StrictInt, model_validator
from project.shared.inspection_context import MAX_PHOTO_BYTES, PhotoContentType

from .database import owned_listing, transaction
from .models import Input
from .storage import MissingObject, get_storage

MAX_BYTES = MAX_PHOTO_BYTES
EXTENSIONS = {"image/jpeg": {"jpg", "jpeg"}, "image/png": {"png"}, "image/webp": {"webp"}}


class Upload(Input):
    upload_action_id: UUID
    filename: Annotated[str, Field(min_length=1, max_length=200)]
    content_type: PhotoContentType
    size_bytes: Annotated[StrictInt, Field(ge=1, le=MAX_BYTES)]

    @model_validator(mode="after")
    def safe_filename(self):
        if (not re.fullmatch(r"[\w .,()-]+\.[A-Za-z]+", self.filename)
                or self.filename.rsplit(".", 1)[-1].lower() not in EXTENSIONS[self.content_type]):
            raise ValueError("Use an image filename matching its type")
        return self


def valid_header(content_type, header):
    return {"image/jpeg": header.startswith(b"\xff\xd8\xff"),
            "image/png": header.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/webp": header.startswith(b"RIFF") and header[8:12] == b"WEBP"}.get(content_type, False)


def metadata(photo):
    return {key: photo[key] for key in ("id", "listing_id", "upload_action_id", "content_type",
                                        "size_bytes", "upload_status", "created_at", "verified_at")}


def initiate(db, listing, command):
    storage = get_storage()
    row = db.execute("SELECT * FROM property.photos WHERE listing_id=%s AND upload_action_id=%s",
                     (listing, command.upload_action_id)).fetchone()
    if row and (row["content_type"] != command.content_type or row["size_bytes"] != command.size_bytes):
        raise HTTPException(409, "Upload action already used for another file")
    if not row:
        photo_id = uuid4()
        extension = "jpg" if command.content_type == "image/jpeg" else command.content_type.split("/")[1]
        row = db.execute(
            """INSERT INTO property.photos
               (id,listing_id,upload_action_id,object_key,content_type,size_bytes)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
            (photo_id, listing, command.upload_action_id,
             f"listings/{listing}/photos/{photo_id}.{extension}", command.content_type, command.size_bytes),
        ).fetchone()
    return {"photo": metadata(row), **storage.upload(row)}


def verify(db, listing, photo_id):
    row = db.execute("SELECT * FROM property.photos WHERE listing_id=%s AND id=%s",
                     (listing, photo_id)).fetchone()
    if not row:
        raise HTTPException(404, "Photo unavailable")
    storage = get_storage()
    if row["upload_status"] == "verified":
        return metadata(row), None
    if row["upload_status"] == "rejected":
        return None, "Photo rejected. Start a new upload with a valid image."
    try:
        head, header = storage.inspect(row["object_key"])
    except MissingObject:
        return None, "Upload not found. Finish or retry the transfer."
    valid = (head.get("ContentType") == row["content_type"]
             and head.get("ContentLength") == row["size_bytes"]
             and 1 <= head["ContentLength"] <= MAX_BYTES
             and valid_header(head["ContentType"], header))
    updated = db.execute(
        """UPDATE property.photos SET upload_status=%s,object_version=%s,
           verified_at=CASE WHEN %s THEN now() ELSE NULL END
           WHERE id=%s RETURNING *""",
        ("verified" if valid else "rejected", head.get("VersionId"), valid, photo_id),
    ).fetchone()
    return (metadata(updated), None) if valid else (None, "Photo bytes, size or type do not match the upload.")


def photo_routes(require_frontend_actor):
    router = APIRouter()
    actor = Depends(require_frontend_actor)

    @router.post("/{listing_id}/photos/uploads")
    def upload(listing_id: UUID, command: Upload, seller=actor):
        with transaction() as db:
            owned_listing(db, listing_id, seller.account_id, lock=True)
            return jsonable_encoder(initiate(db, listing_id, command))

    @router.post("/{listing_id}/photos/{photo_id}/verify")
    def verify_upload(listing_id: UUID, photo_id: UUID, seller=actor):
        with transaction() as db:
            owned_listing(db, listing_id, seller.account_id, lock=True)
            photo, error = verify(db, listing_id, photo_id)
        # Commit rejected state before reporting the validation failure.
        if error:
            raise HTTPException(422, error)
        return jsonable_encoder(photo)

    @router.get("/{listing_id}/photos")
    def list_photos(listing_id: UUID, seller=actor):
        with transaction() as db:
            owned_listing(db, listing_id, seller.account_id)
            get_storage()
            rows = db.execute("SELECT * FROM property.photos WHERE listing_id=%s ORDER BY created_at,id",
                              (listing_id,)).fetchall()
            storage = get_storage()
            return jsonable_encoder([metadata(row) | ({"url": storage.read(row)}
                                     if row["upload_status"] == "verified" else {}) for row in rows])

    return router
