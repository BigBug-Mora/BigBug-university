import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx2 as httpx

from project.services.agent.executors import PermanentFailure, TransientFailure
from project.services.agent.inspection_evidence import InspectionReader
from project.services.agent.showcase_evidence import ShowcaseReader
from project.shared.inspection_context import INSPECTION_ACCOUNT_HEADER
from project.shared.showcase_context import SHOWCASE_ACCOUNT_HEADER
from project.shared.service_auth import SERVICE_TOKEN_HEADER


class InspectionEvidenceTests(unittest.TestCase):
    def test_showcase_uses_claim_pointer_and_bounded_photo_reads(self):
        pointer = uuid4()
        self.claim.job.update(job_kind="generate_showcase", expected_showcase_id=pointer)

        def handle(request):
            if request.url.host == "property-service":
                self.assertTrue(request.url.path.endswith("/showcase-context"))
                self.assertEqual(request.url.params["expected_showcase_id"], str(pointer))
                self.assertEqual(request.headers[SHOWCASE_ACCOUNT_HEADER], str(self.account))
                return httpx.Response(200, json=self.context | {"prior_gallery_order": [str(self.photo)]})
            self.assertNotIn(SERVICE_TOKEN_HEADER, request.headers)
            return httpx.Response(200, content=b"too large", headers={"Content-Type": "image/png"})

        reader = ShowcaseReader("http://property-service:8000", "http://s3-fixture:47122", "showcase-token",
                                transport=httpx.MockTransport(handle))
        evidence = reader.load(self.claim, lambda: None)
        self.assertEqual(evidence.prior_gallery_order, (self.photo,))
        self.assertIsNone(evidence.photos[0].content)

    def setUp(self):
        self.listing, self.revision, self.account, self.photo = [uuid4() for _ in range(4)]
        self.url = "http://s3-fixture:47122/example?versionId=fixture-v1&X-Amz-Signature=test"
        self.claim = SimpleNamespace(job={"job_kind": "inspect_listing", "listing_id": self.listing,
                                         "input_revision_id": self.revision, "requested_by_account_id": self.account,
                                         "input_snapshot": {"listing_id": str(uuid4()), "url": "https://other.invalid/"}})
        self.context = {"listing_id": str(self.listing), "input_revision_id": str(self.revision),
                        "property_type": "house", "facts": {}, "photos": [
                            {"photo_id": str(self.photo), "content_type": "image/png", "size_bytes": 3, "url": self.url},
                        ]}
        self.requests = []

    def read(self, storage_reply, context_status=200):
        def handle(request):
            self.requests.append(request)
            if request.url.host == "property-service":
                return httpx.Response(context_status, json=self.context)
            return storage_reply

        reader = InspectionReader("http://property-service:8000", "http://s3-fixture:47122", "worker-token",
                                  transport=httpx.MockTransport(handle))
        return reader.load(self.claim, lambda: None)

    def test_load_uses_claim_and_keeps_signed_url_out_of_evidence(self):
        evidence = self.read(httpx.Response(200, content=b"png", headers={"Content-Type": "image/png"}))
        self.assertEqual(evidence.photos[0].content, b"png")
        self.assertEqual(evidence.photos[0].photo_id, self.photo)
        self.assertNotIn("X-Amz", repr(evidence))
        request, photo_request = self.requests
        self.assertEqual(request.url.path, f"/internal/listings/{self.listing}/revisions/{self.revision}/inspection-context")
        self.assertEqual(request.headers[INSPECTION_ACCOUNT_HEADER], str(self.account))
        self.assertEqual(request.headers[SERVICE_TOKEN_HEADER], "worker-token")
        self.assertNotIn("Authorization", request.headers)
        self.assertNotIn(SERVICE_TOKEN_HEADER, photo_request.headers)
        self.assertEqual(str(photo_request.url), self.url)

    def test_missing_redirected_or_oversized_photo_keeps_its_id(self):
        for response in (httpx.Response(404), httpx.Response(302, headers={"Location": "http://other.invalid/"}),
                         httpx.Response(200, content=b"long", headers={"Content-Type": "image/png"})):
            with self.subTest(status=response.status_code):
                self.requests.clear()
                photo = self.read(response).photos[0]
                self.assertEqual(photo.photo_id, self.photo)
                self.assertIsNone(photo.content)
                self.assertEqual(len(self.requests), 2)

    def test_mismatched_context_or_storage_origin_stops_before_photo_request(self):
        self.context["input_revision_id"] = str(uuid4())
        with self.assertRaises(PermanentFailure):
            self.read(httpx.Response(200))
        self.context["input_revision_id"] = str(self.revision)
        self.context["photos"][0]["url"] = "http://s3-fixture:47123/example"
        with self.assertRaises(PermanentFailure):
            self.read(httpx.Response(200))
        self.assertEqual([request.url.host for request in self.requests], ["property-service", "property-service"])

    def test_temporary_failure_is_retryable_and_context_denial_is_permanent(self):
        with self.assertRaises(TransientFailure):
            self.read(httpx.Response(503))
        with self.assertRaises(TransientFailure):
            self.read(httpx.Response(200), context_status=503)
        with self.assertRaises(PermanentFailure):
            self.read(httpx.Response(200), context_status=404)

    def test_photo_deadline_also_covers_waiting_for_headers(self):
        async def handle(request):
            if request.url.host == "property-service":
                return httpx.Response(200, json=self.context)
            await asyncio.sleep(60)

        reader = InspectionReader("http://property-service:8000", "http://s3-fixture:47122", "worker-token",
                                  transport=httpx.MockTransport(handle))
        with patch("project.services.agent.inspection_evidence.TRANSFER_SECONDS", 0.05):
            with self.assertRaisesRegex(TransientFailure, "inspection_photo_unavailable"):
                reader.load(self.claim, lambda: None)
