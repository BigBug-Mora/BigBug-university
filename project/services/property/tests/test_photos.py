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
