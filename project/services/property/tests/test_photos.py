import io
import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import psycopg
from botocore.response import StreamingBody
from botocore.stub import Stubber
from fastapi import HTTPException

from project.services.property.storage import MissingObject, Storage, get_storage
from test_drafts import StoreCase
from test_showcase import ShowcaseCase


class PhotoTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.storage = Mock()
        self.storage.upload.return_value = {
            "upload_url": "https://fixture.invalid/scoped-put", "expires_in": 300,
            "required_headers": {"Content-Type": "image/png", "If-None-Match": "*"},
        }
        self.enterContext(patch("project.services.property.photos.get_storage", return_value=self.storage))
        _, self.draft = self.create()
        self.path = "/listings/" + self.draft["listing_id"] + "/photos"

    def upload(self, **fields):
        command = {"upload_action_id": str(uuid4()), "filename": "garden.png",
                   "content_type": "image/png", "size_bytes": 32, **fields}
        result = self.client.post(self.path + "/uploads", json=command, headers=self.owner)
        self.assertEqual(result.status_code, 200, result.text)
        return command, result.json()

    def verify(self, photo, headers=None):
        return self.client.post(self.path + "/" + photo["id"] + "/verify",
                                headers=self.owner if headers is None else headers)

    def test_upload_accepts_commas_in_image_filename(self):
        _, result = self.upload(filename="Property photo Nov 29, 2026, 10_27 PM.png")
        self.assertEqual(result["photo"]["upload_status"], "pending")

    def test_valid_types_and_idempotent_verification(self):
        for mime, ext, header in [("image/jpeg", "jpg", b"\xff\xd8\xff"),
                                  ("image/png", "png", b"\x89PNG\r\n\x1a\n"),
                                  ("image/webp", "webp", b"RIFF1234WEBP")]:
            _, result = self.upload(filename="view." + ext, content_type=mime)
            photo = result["photo"]
            self.assertEqual(photo["upload_status"], "pending")
            self.storage.inspect.return_value = ({"ContentType": mime, "ContentLength": 32,
                                                  "VersionId": "version-1"}, header)
            verified = self.verify(photo)
            self.assertEqual(verified.status_code, 200, verified.text)
            self.assertEqual(verified.json()["upload_status"], "verified")
            self.assertIsNotNone(verified.json()["verified_at"])
            self.storage.inspect.reset_mock()
            self.assertEqual(self.verify(photo).json(), verified.json())
            self.storage.inspect.assert_not_called()
            row = self.db.execute("SELECT object_version FROM property.photos WHERE id=%s",
                                  (photo["id"],)).fetchone()
            self.assertEqual(row[0], "version-1")

    def test_upload_replay_and_conflicting_declaration(self):
        command, first = self.upload()
        replay = self.client.post(self.path + "/uploads", json=command, headers=self.owner)
        self.assertEqual(replay.json(), first)
        changed = self.client.post(self.path + "/uploads", headers=self.owner,
                                   json={**command, "size_bytes": 30})
        self.assertEqual(changed.status_code, 409)
        self.assertEqual(len(self.client.get(self.path, headers=self.owner).json()), 1)
        key = self.storage.upload.call_args.args[0]["object_key"]
        self.assertEqual(key, f"listings/{self.draft['listing_id']}/photos/{first['photo']['id']}.png")

    def test_declared_limits_and_filename(self):
        for fields in [{"size_bytes": 0}, {"size_bytes": 10_485_761}, {"size_bytes": True},
                       {"size_bytes": "32"}, {"content_type": "image/svg+xml"},
                       {"filename": "../image.png"}, {"filename": "image.jpg"},
                       {"filename": "a\n.png"}]:
            response = self.client.post(self.path + "/uploads", headers=self.owner, json={
                "upload_action_id": str(uuid4()), "filename": "a.png", "content_type": "image/png",
                "size_bytes": 32, **fields})
            self.assertEqual(response.status_code, 422, fields)
        self.assertEqual(self.client.get(self.path, headers=self.owner).json(), [])
        self.upload(size_bytes=1)
        self.upload(size_bytes=10_485_760)

    def test_missing_upload_can_be_retried(self):
        _, result = self.upload()
        self.storage.inspect.side_effect = MissingObject
        self.assertEqual(self.verify(result["photo"]).status_code, 422)
        self.assertEqual(self.client.get(self.path, headers=self.owner).json()[0]["upload_status"], "pending")
        self.storage.inspect.side_effect = None
        self.storage.inspect.return_value = ({"ContentType": "image/png", "ContentLength": 32},
                                             b"\x89PNG\r\n\x1a\n")
        self.assertEqual(self.verify(result["photo"]).status_code, 200)

    def test_spoofed_type_size_and_magic_are_persistently_rejected(self):
        for mime, size, header in [("image/png", 32, b"not an image"),
                                   ("text/html", 32, b"\x89PNG\r\n\x1a\n"),
                                   ("image/png", 0, b"\x89PNG\r\n\x1a\n"),
                                   ("image/png", 33, b"\x89PNG\r\n\x1a\n"),
                                   ("image/png", 10_485_761, b"\x89PNG\r\n\x1a\n")]:
            _, result = self.upload()
            self.storage.inspect.return_value = ({"ContentType": mime, "ContentLength": size}, header)
            self.assertEqual(self.verify(result["photo"]).status_code, 422)
            self.assertEqual(self.verify(result["photo"]).status_code, 422)
        rows = self.client.get(self.path, headers=self.owner).json()
        self.assertTrue(all(row["upload_status"] == "rejected" and row["verified_at"] is None for row in rows))
        self.assertNotIn("object_key", str(rows))

    def test_authorization_and_listing_scope(self):
        command, result = self.upload()
        for headers, status in [({}, 401), (self.other, 404)]:
            self.assertEqual(self.client.get(self.path, headers=headers).status_code, status)
            self.assertEqual(self.client.post(self.path + "/uploads", headers=headers, json=command).status_code, status)
            self.assertEqual(self.verify(result["photo"], headers).status_code, status)
        self.assertEqual(self.verify({"id": str(uuid4())}).status_code, 404)
        self.assertEqual(self.client.get(self.path, headers=self.owner).headers["cache-control"], "no-store")

    def test_minimal_runtime_privileges(self):
        for table in ("photos", "revision_photos", "showcase_photos", "showcase_featured_photos"):
            self.assertEqual(self.db.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT'),has_table_privilege(current_user,%s,'INSERT')",
                ("property." + table, "property." + table)).fetchone(), (True, True))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.db.execute(f"DELETE FROM property.{table} WHERE false")
        for column in ("object_key", "listing_id", "upload_action_id"):
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.db.execute(f"UPDATE property.photos SET {column}={column} WHERE false")


class StorageTests(unittest.TestCase):
    def test_unconfigured_fails_closed(self):
        with patch.dict(os.environ, {"ESTATEFLOW_S3_BUCKET": "", "ESTATEFLOW_S3_REGION": ""}):
            with self.assertRaises(HTTPException) as error:
                get_storage()
            self.assertEqual(error.exception.status_code, 503)

    def test_sdk_signing_and_versioned_range_closes_body(self):
        with patch.dict(os.environ, {"AWS_ACCESS_KEY_ID": "fixture", "AWS_SECRET_ACCESS_KEY": "fixture"}):
            storage = Storage("photos", "ap-south-1", "http://internal.invalid", "http://public.invalid", 60, 120)
        self.addCleanup(storage.client.close)
        self.addCleanup(storage.signer.close)
        photo = {"object_key": "listings/id/photos/id.png", "content_type": "image/png", "object_version": "v1"}
        put = storage.upload(photo)
        self.assertTrue(put["upload_url"].startswith("http://public.invalid/photos/"))
        self.assertIn("if-none-match", put["upload_url"])
        self.assertEqual(put["required_headers"]["If-None-Match"], "*")
        self.assertIn("versionId=v1", storage.read(photo))
        raw = io.BytesIO(b"\x89PNG\r\n\x1a\n")
        body = StreamingBody(raw, 8)
        with Stubber(storage.client) as stub:
            stub.add_response("head_object", {"ContentType": "image/png", "ContentLength": 8,
                                             "VersionId": "v1", "ETag": '"etag"'},
                              {"Bucket": "photos", "Key": photo["object_key"]})
            stub.add_response("get_object", {"Body": body},
                              {"Bucket": "photos", "Key": photo["object_key"], "Range": "bytes=0-31",
                               "IfMatch": '"etag"', "VersionId": "v1"})
            _, header = storage.inspect(photo["object_key"])
            self.assertEqual(header, b"\x89PNG\r\n\x1a\n")
            self.assertTrue(raw.closed)
            stub.assert_no_pending_responses()

    def test_storage_errors_are_redacted(self):
        from botocore.exceptions import ClientError
        for code, expected in [("404", MissingObject), ("AccessDenied", HTTPException)]:
            def failed():
                raise ClientError({"Error": {"Code": code, "Message": "secret signed URL"}}, "HeadObject")
            with self.assertRaises(expected) as error:
                Storage._call(failed)
            self.assertNotIn("secret", str(error.exception))


class MediaTests(ShowcaseCase):
    def setUp(self):
        super().setUp()
        self.storage = Mock()
        self.storage.upload.return_value = {"upload_url": "https://fixture.invalid/put",
                                            "required_headers": {}, "expires_in": 300}
        self.storage.read.side_effect = lambda row: "https://fixture.invalid/" + str(row.get("photo_id", row.get("id")))
        for module in ("photos", "media"):
            self.enterContext(patch(f"project.services.property.{module}.get_storage", return_value=self.storage))
        self.command, self.first, self.path = self.ready()
        # Later zero-photo search tests share this disposable store; retire this
        # test's media status so their unrelated reads need no signing fixture.
        self.addCleanup(self.db.execute, "UPDATE property.photos SET upload_status='rejected' WHERE listing_id=%s",
                        (self.first["listing_id"],))

    def photo(self, status="verified", path=None):
        path = path or self.path
        result = self.client.post(path + "/photos/uploads", headers=self.owner, json={
            "upload_action_id": str(uuid4()), "filename": "garden.png", "content_type": "image/png", "size_bytes": 32})
        self.assertEqual(result.status_code, 200, result.text)
        photo = result.json()["photo"]["id"]
        if status != "pending":
            self.storage.inspect.return_value = ({"ContentType": "image/png", "ContentLength": 32},
                                                 b"\x89PNG\r\n\x1a\n" if status == "verified" else b"fake")
            self.assertEqual(self.client.post(path + f"/photos/{photo}/verify", headers=self.owner).status_code,
                             200 if status == "verified" else 422)
        return photo

    def save(self, draft, ids=None, **fields):
        values = self.command["draft"] | fields
        if ids is not None:
            values["photo_ids"] = ids
        return self.client.post(self.path + "/revisions", headers=self.owner, json={
            "edit_action_id": str(uuid4()), "parent_revision_id": draft["revision"]["id"], "draft": values})

    def authored(self, draft, gallery, featured=(), parent=None):
        return self.client.post(self.path + "/showcases", headers=self.owner, json={
            "action_id": str(uuid4()), "source_revision_id": draft["revision"]["id"], "parent_showcase_id": parent,
            "headline": "Garden home", "description": "A seller authored home.", "highlights": ["Garden"],
            "gallery_photos": [{"photo_id": photo, "caption": f"View {index}"} for index, photo in enumerate(gallery)],
            "featured_photos": [{"photo_id": photo, "title": "Garden", "body": "A view of the garden."} for photo in featured]})

    def test_revision_order_preservation_replacement_and_original_snapshot(self):
        a, b = self.photo(), self.photo()
        second = self.save(self.first, [b, a]).json()
        self.assertEqual([photo["id"] for photo in second["photos"]], [b, a])
        third = self.save(second, town="New town").json()
        self.assertEqual(third["photos"], second["photos"])
        fourth = self.save(third, []).json()
        self.assertEqual(fourth["photos"], [])
        replay = self.client.post("/listings", headers=self.owner, json=self.command).json()
        self.assertEqual(replay["photos"], [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM property.revision_photos WHERE revision_id=%s",
                                         (second["revision"]["id"],)).fetchone()[0], 2)

    def test_unverified_foreign_missing_and_duplicate_attachments_leave_draft_intact(self):
        pending, rejected, valid = self.photo("pending"), self.photo("rejected"), self.photo()
        _, other = self.create()
        foreign = self.photo(path="/listings/" + other["listing_id"])
        for ids in ([pending], [rejected], [foreign], [str(uuid4())], [valid, valid], [str(uuid4()) for _ in range(21)]):
            result = self.save(self.first, ids)
            self.assertEqual(result.status_code, 422, result.text)
            self.assertEqual(self.client.get(self.path, headers=self.owner).json(), self.first)
        self.assertEqual(self.save(self.first, photo_ids=None).status_code, 422)
        listing_photos = self.client.get(self.path + "/photos", headers=self.owner).json()
        for photo in listing_photos:
            self.assertEqual("url" in photo, photo["upload_status"] == "verified")

    def test_gallery_and_feature_validation_rolls_back_showcase(self):
        a, b = self.photo(), self.photo()
        draft = self.save(self.first, [a, b]).json()
        authored = self.authored(draft, [a], [a]).json()
        unattached = self.photo()
        for gallery, featured in [([a, a], []), ([a], [b]), ([unattached], []),
                                   ([a, b], [a, a]), ([a, b], [a, b, a, b])]:
            result = self.authored(draft, gallery, featured, authored["id"])
            self.assertEqual(result.status_code, 422, result.text)
            preview = self.client.get(self.path + "/showcase", headers=self.owner).json()
            self.assertEqual(preview["showcase"]["id"], authored["id"])
            self.assertEqual([photo["photo_id"] for photo in preview["gallery_photos"]], [a])
        self.db.execute("UPDATE property.photos SET upload_status='rejected' WHERE id=%s", (a,))
        self.assertEqual(self.authored(draft, [a], parent=authored["id"]).status_code, 422)
        self.assertEqual(self.publish(draft, authored).status_code, 422)
        self.assertEqual(self.client.get("/published-listings/" + self.first["listing_id"], headers=self.other).status_code, 404)
        preview = self.client.get(self.path + "/showcase", headers=self.owner).json()
        self.assertEqual(preview["photos"], [photo for photo in draft["photos"] if photo["id"] == b])
        self.assertEqual(preview["gallery_photos"], [])
        self.assertEqual(preview["featured_photos"], [])

    def test_published_gallery_story_and_search_remain_isolated_until_publish(self):
        a, b, c = self.photo(), self.photo(), self.photo()
        second = self.save(self.first, [a, b]).json()
        result = self.authored(second, [b, a], [a, b])
        self.assertEqual(result.status_code, 200, result.text)
        authored = result.json()
        self.assertEqual(self.publish(second, authored).status_code, 200)

        def buyer():
            return self.client.get("/published-listings/" + self.first["listing_id"], headers=self.other).json()

        def cover():
            response = self.client.get("/published-listings?limit=50", headers=self.other)
            self.assertEqual(response.headers["cache-control"], "no-store")
            return next(row["cover_photo"] for row in response.json()["items"] if row["listing_id"] == self.first["listing_id"])

        original = buyer()
        self.assertEqual([photo["photo_id"] for photo in original["gallery_photos"]], [b, a])
        self.assertEqual([photo["photo_id"] for photo in original["featured_photos"]], [a, b])
        self.assertTrue(all(photo["url"].startswith("https://fixture.invalid/") for photo in original["gallery_photos"]))
        self.assertNotIn("object_key", str(original))
        self.assertEqual(cover()["photo_id"], b)
        third = self.save(second, [c, a]).json()
        newer = self.authored(third, [c, a], [c], authored["id"]).json()
        preview = self.client.get(self.path + "/showcase", headers=self.owner).json()
        self.assertEqual(preview["gallery_photos"][0]["photo_id"], c)
        self.assertEqual(buyer(), original)
        self.assertEqual(cover()["photo_id"], b)
        self.assertEqual(self.publish(third, newer).status_code, 200)
        self.assertEqual(buyer()["gallery_photos"][0]["photo_id"], c)
        self.assertEqual(cover()["photo_id"], c)
