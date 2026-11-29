import asyncio
import json
import os
import unittest
from base64 import b64decode
from contextlib import contextmanager
from io import BytesIO
from uuid import uuid4
from unittest.mock import AsyncMock, Mock, patch

import httpx2 as httpx
from langsmith import get_tracing_context
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from project.services.agent.anthropic_messages import AnthropicMessages
from project.services.agent.claims import Claim
from project.services.agent.config import Settings
from project.services.agent.executors import PermanentFailure, TransientFailure, execute
from project.services.agent.inspection_evidence import InspectionEvidence, PhotoEvidence
from project.services.agent.worker import run_job
from project.services.agent.tests.support import AgentCase
from project.shared.inspection_context import InspectionFact


WORKFLOW = "project.services.agent.inspection_workflow"
MODEL = "claude-haiku-5-5-resolved"


def png():
    metadata = PngInfo()
    metadata.add_text("Location", "fictional private marker")
    with Image.new("RGB", (1600, 800), (10, 10, 10)) as image, BytesIO() as output:
        image.save(output, format="PNG", pnginfo=metadata)
        return output.getvalue()


def assessment(photo_id, *, views=(), quality=(), uncertain=False):
    return {"photo_id": str(photo_id), "views": list(views), "quality": list(quality),
            "coverage_uncertain": uncertain}


def reply(*photos):
    return httpx.Response(200, json={"model": MODEL, "usage": {"input_tokens": 52, "output_tokens": 18},
        "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps({"photos": photos})}]})


@contextmanager
def fixture(evidence, respond):
    reader = Mock(load_async=AsyncMock(return_value=evidence))
    api = AnthropicMessages("fictional-api-key", transport=httpx.MockTransport(respond))
    with (patch(f"{WORKFLOW}.InspectionReader.from_env", return_value=reader),
          patch(f"{WORKFLOW}.AnthropicMessages.from_env", return_value=api) as provider,
          patch.dict(os.environ, ESTATEFLOW_INSPECTION_LIVE_ENABLED="1")):
        yield provider


class InspectorWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(execution_scope="inspect-test", database_url="fixture", executor="inspection")
        self.listing_id, self.revision_id = uuid4(), uuid4()
        self.claim = Claim({"job_kind": "inspect_listing", "input_snapshot": {}, "input_revision_id": self.revision_id}, {})

    def evidence(self, property_type, facts, *contents):
        return InspectionEvidence(self.listing_id, self.revision_id, property_type, facts,
                                  tuple(PhotoEvidence(uuid4(), "image/png", data) for data in contents))

    def test_dark_duplicate_and_unavailable_photos_have_grounded_findings(self):
        source = png()
        evidence = self.evidence("house", {"vehicle_access": InspectionFact(state="known", value=False),
            "bedroom_count": InspectionFact(state="known", value=0),
            "access_road_width": InspectionFact(state="unknown")}, source, b"invalid PNG", source)
        first, broken, duplicate = [photo.photo_id for photo in evidence.photos]

        def respond(request):
            body = json.loads(request.content)
            self.assertFalse(get_tracing_context()["enabled"])
            self.assertEqual(request.url.host, "api.anthropic.com")
            self.assertEqual(request.headers["anthropic-version"], "2026-10-21")
            self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
            blocks = body["messages"][0]["content"]
            self.assertEqual([item["text"] for item in blocks[::2]], [str(first), str(duplicate)])
            for item in blocks[1::2]:
                data = b64decode(item["source"]["data"])
                self.assertNotIn(b"fictional private marker", data)
                with Image.open(BytesIO(data)) as normalized:
                    self.assertEqual(normalized.format, "JPEG")
                    self.assertLessEqual(max(normalized.size), 1280)
                    self.assertFalse(normalized.getexif())
            return reply(assessment(duplicate, views=("entrance",)),
                         assessment(first, views=("entrance", "access_road"), quality=("dark",)))

        with fixture(evidence, respond) as provider:
            result = execute(self.settings, self.claim, lambda: None)
        provider.assert_called_once()
        self.assertEqual(result.metrics.model_id, MODEL)
        self.assertEqual(result.output["schema_version"], 1)
        self.assertEqual(result.output["input_revision_id"], str(self.revision_id))
        self.assertEqual(result.output["reviewed_photo_ids"], [str(first), str(duplicate)])
        self.assertEqual(result.output["unavailable_photo_ids"], [str(broken)])
        findings = {item["category"]: item for item in result.output["findings"]}
        self.assertEqual(findings["missing_fact"]["field_key"], "access_road_width")
        self.assertEqual(findings["photo_quality"]["photo_ids"], [str(first)])
        self.assertEqual(findings["duplicate_photo"]["photo_ids"], [str(first), str(duplicate)])
        self.assertEqual(findings["unavailable_photo"]["photo_ids"], [str(broken)])
        self.assertIn("separate evidence", findings["access_observation"]["uncertainty"])
        self.assertIn("uncertain_view_coverage", findings)
        self.assertNotIn("missing_view", findings)

    def test_recommends_views_and_facts_for_each_property_type(self):
        for property_type, field, view in (("house", "bedroom_count", "exterior"),
                                           ("apartment", "apartment_floor_no", "living area"),
                                           ("land", "land_area", "plot")):
            with self.subTest(property_type=property_type):
                evidence = self.evidence(property_type, {field: InspectionFact(state="unknown")}, png())
                with fixture(evidence, lambda _: reply(assessment(evidence.photos[0].photo_id))):
                    output = execute(self.settings, self.claim, lambda: None).output
                self.assertIn(field, [f["field_key"] for f in output["findings"]])
                self.assertIn(f"No {view} view was identified.", [f["observation"] for f in output["findings"]])

    def test_zero_photos_and_all_unavailable_skip_provider(self):
        for contents, expected in (((), "missing_photo"), ((None,), "unavailable_photo")):
            with self.subTest(expected=expected):
                evidence = self.evidence("land", {"land_area": InspectionFact(state="unknown")}, *contents)
                with fixture(evidence, Mock(side_effect=AssertionError)) as provider:
                    outcome = execute(self.settings, self.claim, lambda: None)
                provider.assert_not_called()
                self.assertIsNone(outcome.metrics)
                self.assertEqual(outcome.output["reviewed_photo_ids"], [])
                categories = [item["category"] for item in outcome.output["findings"]]
                self.assertIn(expected, categories)
                self.assertIn("missing_fact", categories)
                self.assertNotIn("missing_view", categories)

    def test_photo_over_decoding_limit_is_reported_without_sending_it(self):
        evidence = self.evidence("land", {}, png())
        with (fixture(evidence, Mock(side_effect=AssertionError)) as provider,
              patch("project.services.agent.inspection_images.MAX_PIXELS", 1_000_000)):
            outcome = execute(self.settings, self.claim, lambda: None)
        provider.assert_not_called()
        self.assertEqual(outcome.output["unavailable_photo_ids"], [str(evidence.photos[0].photo_id)])

    def test_rejects_unknown_omitted_duplicate_and_unsupported_references(self):
        evidence = self.evidence("house", {}, png())
        valid = assessment(evidence.photos[0].photo_id)
        for responses in ((assessment(uuid4()),), (), (valid, valid), (valid | {"field_key": "invented"},)):
            with self.subTest(responses=responses), fixture(evidence, lambda _: reply(*responses)):
                with self.assertRaises(PermanentFailure) as failed:
                    execute(self.settings, self.claim, lambda: None)
                self.assertEqual(failed.exception.metrics.output_tokens, 18)

    def test_attempt_deadline_cancels_evidence_loading(self):
        async def wait_for_evidence(*_args):
            await asyncio.sleep(60)

        reader = Mock(load_async=AsyncMock(side_effect=wait_for_evidence))
        settings = self.settings.model_copy(update={"soft_timeout_seconds": 0.2})
        with patch(f"{WORKFLOW}.InspectionReader.from_env", return_value=reader):
            with self.assertRaisesRegex(TransientFailure, "inspection_deadline_exceeded"):
                execute(settings, self.claim, lambda: None)
        reader.load_async.assert_awaited_once()

    def test_full_attachment_set_uses_one_bounded_provider_call(self):
        evidence = self.evidence("land", {}, *[png()] * 20)
        photo_ids = [photo.photo_id for photo in evidence.photos]

        def respond(request):
            self.assertLess(len(request.content), 8 * 1024 * 1024)
            return reply(*(assessment(photo_id) for photo_id in photo_ids))

        transport = Mock(side_effect=respond)
        with fixture(evidence, transport):
            outcome = execute(self.settings, self.claim, lambda: None)
        transport.assert_called_once()
        self.assertEqual(outcome.output["reviewed_photo_ids"], [str(photo_id) for photo_id in photo_ids])

    def test_live_gate_and_invalid_snapshot_prevent_provider_calls(self):
        evidence = self.evidence("house", {}, png())
        with fixture(evidence, Mock(side_effect=AssertionError)) as provider:
            with patch.dict(os.environ, ESTATEFLOW_INSPECTION_LIVE_ENABLED="0"):
                with self.assertRaisesRegex(PermanentFailure, "anthropic_inspection_disabled"):
                    execute(self.settings, self.claim, lambda: None)
            claim = Claim(self.claim.job | {"input_snapshot": {"photo_ids": [str(uuid4())]}}, {})
            with self.assertRaisesRegex(PermanentFailure, "invalid_inspection_input"):
                execute(self.settings, claim, lambda: None)
        provider.assert_not_called()


class InspectorWorkerTests(AgentCase):
    def run_attempt(self, job, evidence, transport):
        settings = self.settings.model_copy(update={"executor": "inspection"})
        with fixture(evidence, transport):
            return run_job(settings, {"job_id": job["id"], "execution_scope": settings.execution_scope})

    def test_worker_retries_rate_limit_and_persists_one_validated_result_and_metrics(self):
        job = self.submit()
        photo = PhotoEvidence(uuid4(), "image/png", png())
        evidence = InspectionEvidence(self.listing, self.revision, "house", {}, (photo,))
        transport = Mock(side_effect=[httpx.Response(429), reply(assessment(photo.photo_id))])
        self.assertEqual(self.run_attempt(job, evidence, transport), "transient_failure")
        self.execute("UPDATE agent.jobs SET available_at=clock_timestamp()-interval '1 second' WHERE id=%s", (job["id"],))
        self.assertEqual(self.run_attempt(job, evidence, transport), "succeeded")
        self.assertEqual(self.run_attempt(job, evidence, transport), "ignored")
        self.assertEqual(transport.call_count, 2)
        result = self.client.get("/jobs/" + job["id"], headers=self.headers).json()
        self.assertEqual(result["attempt_count"], 2)
        self.assertEqual(result["validated_output"]["input_revision_id"], str(self.revision))
        self.assertEqual(result["validated_output"]["reviewed_photo_ids"], [str(photo.photo_id)])
        metrics = self.row("SELECT model_id,input_tokens,output_tokens,provider_ms FROM agent.runs "
                           "WHERE job_id=%s AND status='succeeded'", (job["id"],))
        self.assertEqual((metrics["model_id"], metrics["input_tokens"], metrics["output_tokens"]), (MODEL, 52, 18))
        self.assertGreaterEqual(metrics["provider_ms"], 0)

    def test_worker_fails_malformed_output_and_records_response_usage(self):
        job = self.submit()
        evidence = InspectionEvidence(self.listing, self.revision, "house", {}, (PhotoEvidence(uuid4(), "image/png", png()),))
        transport = Mock(return_value=httpx.Response(200, json={"model": MODEL, "usage": {"input_tokens": 6,
            "output_tokens": 1}, "stop_reason": "end_turn", "content": [{"type": "text", "text": "{"}]}))
        self.assertEqual(self.run_attempt(job, evidence, transport), "permanent_failure")
        self.assertEqual(self.run_attempt(job, evidence, transport), "ignored")
        transport.assert_called_once()
        result = self.client.get("/jobs/" + job["id"], headers=self.headers).json()
        self.assertIsNone(result["validated_output"])
        self.assertEqual(self.row("SELECT output_tokens FROM agent.runs WHERE job_id=%s", (job["id"],))["output_tokens"], 1)
