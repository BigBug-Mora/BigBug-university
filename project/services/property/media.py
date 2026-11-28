"""Immutable revision attachments and showcase gallery/story snapshots."""

from fastapi import HTTPException

from .storage import get_storage


def with_url(row):
    if not row:
        return None
    # Strip storage locators from service responses after signing the authorized row.
    url = get_storage().read(row)
    return {key: value for key, value in row.items() if key not in ("object_key", "object_version")} | {"url": url}


def attach(db, listing, revision, parent, photo_ids):
    if photo_ids is None:
        photo_ids = [row["photo_id"] for row in db.execute(
            "SELECT photo_id FROM property.revision_photos WHERE revision_id=%s ORDER BY display_order",
            (parent,)).fetchall()] if parent else []
    verified = db.execute(
        "SELECT id FROM property.photos WHERE listing_id=%s AND id=ANY(%s) AND upload_status='verified'",
        (listing, photo_ids)).fetchall()
    if {row["id"] for row in verified} != set(photo_ids):
        raise HTTPException(422, "Attach only verified photos belonging to this listing.")
    for order, photo in enumerate(photo_ids):
        db.execute("""INSERT INTO property.revision_photos (listing_id,revision_id,photo_id,display_order)
                      VALUES (%s,%s,%s,%s)""", (listing, revision, photo, order))


def revision_photos(db, revision):
    return [with_url(row) for row in db.execute(
        """SELECT p.id,p.id AS photo_id,p.content_type,p.object_key,p.object_version,r.display_order
           FROM property.revision_photos r JOIN property.photos p ON p.id=r.photo_id
           WHERE r.revision_id=%s AND p.upload_status='verified' ORDER BY r.display_order""",
        (revision,)).fetchall()]


def save_gallery(db, showcase, listing, command):
    ids = [photo.photo_id for photo in command.gallery_photos]
    verified = db.execute(
        """SELECT p.id FROM property.revision_photos r JOIN property.photos p ON p.id=r.photo_id
           WHERE r.revision_id=%s AND p.listing_id=%s AND p.id=ANY(%s) AND p.upload_status='verified'""",
        (command.source_revision_id, listing, ids)).fetchall()
    if {row["id"] for row in verified} != set(ids):
        raise HTTPException(422, "Gallery photos must be verified attachments of the source revision.")
    for order, photo in enumerate(command.gallery_photos):
        db.execute("""INSERT INTO property.showcase_photos
                      (showcase_id,source_revision_id,photo_id,display_order,caption) VALUES (%s,%s,%s,%s,%s)""",
                   (showcase, command.source_revision_id, photo.photo_id, order, photo.caption))
    for order, photo in enumerate(command.featured_photos, start=1):
        db.execute("""INSERT INTO property.showcase_featured_photos
                      (showcase_id,photo_id,feature_order,title,body) VALUES (%s,%s,%s,%s,%s)""",
                   (showcase, photo.photo_id, order, photo.title, photo.body))


def gallery(db, showcase):
    photos = [with_url(row) for row in db.execute(
        """SELECT g.photo_id,g.display_order,g.caption,p.content_type,p.object_key,p.object_version
           FROM property.showcase_photos g JOIN property.photos p ON p.id=g.photo_id
           WHERE g.showcase_id=%s AND p.upload_status='verified' ORDER BY g.display_order""",
        (showcase,)).fetchall()]
    by_id = {row["photo_id"]: row for row in photos}
    featured = [by_id[row["photo_id"]] | row for row in db.execute(
        """SELECT photo_id,feature_order,title,body FROM property.showcase_featured_photos
           WHERE showcase_id=%s ORDER BY feature_order""", (showcase,)).fetchall()
        if row["photo_id"] in by_id]
    return {"gallery_photos": photos, "featured_photos": featured}


def require_verified(db, revision):
    invalid = db.execute(
        """SELECT 1 FROM property.revision_photos r JOIN property.photos p ON p.id=r.photo_id
           WHERE r.revision_id=%s AND p.upload_status<>'verified' LIMIT 1""", (revision,)).fetchone()
    if invalid:
        raise HTTPException(422, "Publication requires verified photos.")
