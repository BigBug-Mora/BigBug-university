"""Multi-container HTTP job acceptance and broker restart smoke; no auth bypass."""
import os
import subprocess
import unittest
from base64 import b64decode
from hashlib import sha256
from time import monotonic, sleep
from uuid import UUID, uuid4
import httpx2 as httpx
from project.services.agent.config import Settings
from project.services.agent.db import transaction, one
from project.tests.fixtures.inspection_scene import dark_entrance_png
from .fixture_identity import access_token
from .identity_acceptance import COMPOSE, ROOT, TEST_SETTINGS, psql, run

API = "http://127.0.0.1:8002"
PROPERTY = "http://127.0.0.1:8000"
INSPECTION_API = "http://127.0.0.1:8004"
INSPECTION_SCOPE = "ci-inspection"
PHOTO = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPg4OAAAAA0ABl8aCr0AAAAAElFTkSuQmCC")


class JobsStackTest(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(httpx.Client(timeout=5, follow_redirects=False))
        self.token = access_token(self.client, "seller")
        self.headers = {"Authorization": "Bearer " + self.token,
                        "X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_AGENT_TOKEN"]}
        self.property_headers = self.headers | {"X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN"]}
        self.settings = Settings.from_env()

    def checked(self, response, code=200):
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def row(self, query, params=()):
        with transaction(self.settings) as db:
            return one(db, query, params)

    def wait(self, predicate, timeout=40):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            result = predicate()
            if result:
                return result
            sleep(.15)
        self.fail("Container job acceptance deadline exceeded")

    def status(self, job, origin=API):
        return self.checked(self.client.get(origin + "/jobs/" + job["id"], headers=self.headers))

    def completed(self, job, origin=API):
        def terminal():
            result = self.status(job, origin)
            return result if result["status"] in ("succeeded", "failed", "superseded") else None

        result = self.wait(terminal)
        self.assertEqual(result["status"], "succeeded", result)
        return result

    def oneoff(self, name, service, *arguments, command=()):
        process = subprocess.Popen([*COMPOSE, "run", "--rm", "--no-deps", "--name", name, *arguments, service, *command],
            cwd=ROOT, env=os.environ | TEST_SETTINGS, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

        def cleanup():
            run("docker", "rm", "-f", name, check=False, timeout=30)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        self.addCleanup(cleanup)
        return process

    def inject(self, job, scope="ci"):
        # Validate UUID before embedding a literal in a Python argv (never a shell).
        job_id = str(UUID(job["id"]))
        script = ("from uuid import uuid4; from project.services.agent.config import Settings; "
                  "from project.services.agent.rabbitmq import publish; s=Settings.from_env(); "
                  f"publish(s,dict(job_id={job_id!r},dispatch_id=str(uuid4()),dispatch_no=100,"
                  "execution_scope=s.execution_scope,job_kind='inspect_listing'))")
        run(*COMPOSE, "exec", "-T", "-e", "ESTATEFLOW_EXECUTION_SCOPE=" + scope,
            "agent-dispatcher", "python", "-c", script)

    def upload(self, path, content):
        transfer = self.checked(self.client.post(path + "/photos/uploads", headers=self.property_headers, json={
            "upload_action_id": str(uuid4()), "filename": "inspection-fixture.png", "content_type": "image/png",
            "size_bytes": len(content),
        }))
        photo = transfer["photo"]["id"]
        self.assertEqual(self.client.put(transfer["upload_url"], content=content,
                                         headers=transfer["required_headers"]).status_code, 200)
        self.checked(self.client.post(f"{path}/photos/{photo}/verify", headers=self.property_headers))
        return photo

    def save(self, path, parent, photos, **facts):
        return self.checked(self.client.post(path + "/revisions", headers=self.property_headers, json={
            "edit_action_id": str(uuid4()), "parent_revision_id": parent["revision"]["id"],
            "draft": {"property_type": "house", "photo_ids": photos, **facts},
        }))

    def remove_fixture_version(self, photo_id):
        # Leave the object at its current key and simulate loss of the attached version.
        psql("estateflow_migrator", "-c", f"UPDATE property.photos SET object_version='missing-version' WHERE id='{UUID(photo_id)}'")

    def test_seller_chat_uses_live_service_boundaries(self):
        draft = self.checked(self.client.post(PROPERTY + "/listings", headers=self.property_headers,
            json={"create_action_id": str(uuid4()), "draft": {"property_type": "land"}}))
        base = f"{API}/listings/{draft['listing_id']}/seller-chat"
        chat = self.checked(self.client.post(base, headers=self.headers))["conversation_id"]
        path = f"{base}/{chat}"
        command = {"client_action_id": str(uuid4()), "text": "The plot is about ten perches."}
        result = self.checked(self.client.post(path + "/turns", headers=self.headers, json=command))
        self.assertEqual(result["status"], "completed")
        proposal = result["proposal"]
        self.assertEqual(proposal["status"], "pending")
        self.assertEqual(proposal["changes"][0]["field"], "land_area")
        self.assertTrue(proposal["changes"][0]["approximate"])
        self.assertEqual(self.checked(self.client.post(path + "/turns", headers=self.headers, json=command)), result)
        decision = f"{path}/proposals/{proposal['id']}/decision"
        confirmed = self.checked(self.client.post(decision, headers=self.headers, json={"decision": "confirm"}))
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(self.checked(self.client.post(decision, headers=self.headers,
                                                       json={"decision": "confirm"})), confirmed)
        messages = self.checked(self.client.get(path, headers=self.headers))["messages"]
        self.assertEqual([message["body"] for message in messages], [command["text"], result["reply"]])
        self.assertEqual(messages[1]["proposal"], confirmed)
        buyer = access_token(self.client, "buyer")
        self.assertEqual(self.client.get(path, headers=self.headers | {
            "Authorization": "Bearer " + buyer,
        }).status_code, 404)

    def test_inspection_reads_the_claimed_revision_inside_the_worker_container(self):
        property_headers = self.headers | {"X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN"]}
        base = self.checked(self.client.post(PROPERTY + "/listings", headers=property_headers,
            json={"create_action_id": str(uuid4()), "draft": {"property_type": "house"}}))
        path = PROPERTY + "/listings/" + base["listing_id"]

        present, missing, newer_photo = [self.upload(path, PHOTO) for _ in range(3)]
        older = self.save(path, base, [missing, present], vehicle_access=False, parking_spaces=0)
        revision_id = older["revision"]["id"]

        run(*COMPOSE, "stop", "--timeout", "5", "agent-worker", timeout=30)
        self.addCleanup(run, *COMPOSE, "up", "-d", "--wait", "agent-worker", timeout=120)
        job = self.checked(self.client.post(API + "/jobs", headers=self.headers, json={
            "request_action_id": str(uuid4()), "listing_id": base["listing_id"], "listing_revision_id": revision_id,
            "job_kind": "inspect_listing", "input_snapshot": {"photo_ids": [newer_photo]},
        }), 202)
        self.assertEqual(job["status"], "queued")
        newer = self.save(path, older, [newer_photo], vehicle_access=True, parking_spaces=2,
                          access_road_width={"number_value": "4", "unit": "m"})
        self.remove_fixture_version(missing)

        with (ROOT / "project/tests/fixtures/inspection_job.py").open("rb") as fixture:
            run(*COMPOSE, "run", "--rm", "--no-deps", "-T", "agent-worker", "python", "-", job["id"],
                stdin=fixture, timeout=120)

        evidence = self.completed(job)["validated_output"]
        self.assertEqual(evidence["revision_id"], revision_id)
        self.assertEqual(evidence["photos"], [{"id": missing, "sha256": None},
                                             {"id": present, "sha256": sha256(PHOTO).hexdigest()}])
        self.assertIs(evidence["facts"]["vehicle_access"]["value"], False)
        self.assertIs(type(evidence["facts"]["parking_spaces"]["value"]), int)
        self.assertEqual(evidence["facts"]["parking_spaces"]["value"], 0)
        self.assertEqual(evidence["facts"]["access_road_width"]["state"], "unknown")
        current = self.checked(self.client.get(path, headers=property_headers))
        self.assertEqual(current["revision"]["id"], newer["revision"]["id"])

    def test_inspector_workflow_through_broker_and_seller_status(self):
        scope_env = "ESTATEFLOW_EXECUTION_SCOPE=" + INSPECTION_SCOPE
        self.oneoff("estateflow-identity-test-inspection-api", "agent-api", "-p", "127.0.0.1:8004:8000", "-e", scope_env)

        def ready():
            try:
                return self.client.get(INSPECTION_API + "/health").status_code == 200
            except httpx.HTTPError:
                return False

        self.wait(ready)

        def submit(draft):
            command = {"request_action_id": str(uuid4()), "listing_id": draft["listing_id"],
                       "listing_revision_id": draft["revision"]["id"], "job_kind": "inspect_listing"}
            job = self.checked(self.client.post(INSPECTION_API + "/jobs", headers=self.headers, json=command), 202)
            return command, job

        def dispatch():
            run(*COMPOSE, "exec", "-T", "-e", scope_env, "agent-dispatcher",
                "python", "-m", "project.services.agent.dispatcher", "--once", timeout=30)

        def create(fields):
            return self.checked(self.client.post(PROPERTY + "/listings", headers=self.property_headers,
                json={"create_action_id": str(uuid4()), "draft": fields}))

        fields = {"property_type": "house", "town": "Fictional town", "district": "Fictional district",
                  "price_basis": "total", "entered_price": "100000", "currency": "LKR",
                  "land_area": "12", "land_area_unit": "perch", "bedroom_count": 2, "bathroom_count": 1}
        base = create(fields)
        path = PROPERTY + "/listings/" + base["listing_id"]
        image = dark_entrance_png()
        original_photo, missing, new_photo = [self.upload(path, image) for _ in range(3)]
        older = self.save(path, base, [original_photo], **fields)
        revision_id = older["revision"]["id"]
        self.checked(self.client.put(path + "/private-details/phone/1", headers=self.property_headers,
                                     json={"value": "+15550101111"}))
        showcase = self.checked(self.client.post(path + "/showcases", headers=self.property_headers, json={
            "action_id": str(uuid4()), "source_revision_id": revision_id, "headline": "A fictional house",
            "description": "A seller-authored listing.", "highlights": ["Covered entrance"],
            "gallery_photos": [{"photo_id": original_photo}],
        }))
        published = self.checked(self.client.post(path + "/publish", headers=self.property_headers, json={
            "action_id": str(uuid4()), "listing_revision_id": revision_id, "showcase_id": showcase["id"],
        }))

        command, original_job = submit(older)
        self.assertEqual(original_job["status"], "queued")
        newer = self.save(path, older, [missing, new_photo], **(fields | {"entered_price": "200000",
                          "access_road_width": {"number_value": "4", "unit": "m"}}))
        self.remove_fixture_version(missing)
        self.oneoff("estateflow-identity-test-inspection-worker", "agent-worker", "-e", scope_env,
                    "-e", "ESTATEFLOW_AGENT_EXECUTOR=inspection", command=("python", "/app/inspection_worker_fixture.py"))
        dispatch()

        result = self.completed(original_job, INSPECTION_API)["validated_output"]
        self.assertEqual(result["schema_version"], 1)
        self.assertEqual(result["input_revision_id"], revision_id)
        self.assertEqual(result["reviewed_photo_ids"], [original_photo])
        self.assertEqual(result["unavailable_photo_ids"], [])
        self.assertTrue(any(f["category"] == "photo_quality" and f["photo_ids"] == [original_photo]
                            and "dark" in f["observation"] for f in result["findings"]))
        self.assertTrue(any(f["category"] == "missing_fact" and f["field_key"] == "access_road_width"
                            for f in result["findings"]))
        latest_path = f"/listings/{older['listing_id']}/inspection-job"
        latest = self.checked(self.client.get(INSPECTION_API + latest_path, headers=self.headers))
        self.assertEqual(latest["id"], original_job["id"])
        self.assertEqual(latest["report"], result)
        self.assertIsNone(self.checked(self.client.get(API + latest_path, headers=self.headers)))

        replay = self.checked(self.client.post(INSPECTION_API + "/jobs", headers=self.headers, json=command), 202)
        self.assertEqual(replay["id"], original_job["id"])
        self.inject(original_job, INSPECTION_SCOPE)
        _, missing_job = submit(newer)
        _, empty_job = submit(create({"property_type": "land"}))
        dispatch()
        incomplete = self.completed(missing_job, INSPECTION_API)["validated_output"]
        self.assertEqual(incomplete["reviewed_photo_ids"], [new_photo])
        self.assertEqual(incomplete["unavailable_photo_ids"], [missing])
        categories = {f["category"]: f for f in incomplete["findings"]}
        self.assertEqual(categories["unavailable_photo"]["photo_ids"], [missing])
        self.assertEqual(categories["uncertain_view_coverage"]["photo_ids"], [missing])
        self.assertNotIn("missing_view", categories)
        self.assertFalse(any(f["field_key"] == "access_road_width" for f in incomplete["findings"]))
        empty = self.completed(empty_job, INSPECTION_API)["validated_output"]
        self.assertEqual((empty["reviewed_photo_ids"], empty["unavailable_photo_ids"]), ([], []))
        self.assertIn("missing_photo", {f["category"] for f in empty["findings"]})
        self.assertIsNone(self.row("SELECT model_id FROM agent.runs WHERE job_id=%s", (empty_job["id"],))["model_id"])

        # The single-slot worker consumed later messages after the replay on the same queue.
        self.assertEqual(self.status(original_job, INSPECTION_API)["attempt_count"], 1)
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.job_results WHERE job_id=%s", (original_job["id"],))["n"], 1)
        other = "Bearer " + access_token(self.client, "second-seller")
        self.checked(self.client.post(PROPERTY + "/listings", headers=self.property_headers | {"Authorization": other},
            json={"create_action_id": str(uuid4()), "draft": {"property_type": "house"}}))
        self.assertEqual(self.client.get(INSPECTION_API + "/jobs/" + original_job["id"],
                         headers=self.headers | {"Authorization": other}).status_code, 404)
        self.assertIsNone(self.checked(self.client.get(INSPECTION_API + latest_path,
                                                       headers=self.headers | {"Authorization": other})))
        current = self.checked(self.client.get(path + "/showcase", headers=self.property_headers))
        self.assertEqual(current["revision"]["id"], newer["revision"]["id"])
        self.assertEqual([photo["photo_id"] for photo in current["photos"]], [missing, new_photo])
        self.assertEqual(current["publication"], published)
        buyer = self.property_headers | {"Authorization": "Bearer " + access_token(self.client, "buyer")}
        public = self.checked(self.client.get(PROPERTY + "/published-listings/" + base["listing_id"], headers=buyer))
        self.assertEqual(public["listing_revision_id"], revision_id)
        self.assertEqual(public["showcase_id"], showcase["id"])
        self.assertEqual([photo["photo_id"] for photo in public["gallery_photos"]], [original_photo])

    def test_durable_http_outage_duplicate_and_second_scope(self):
        property_headers = self.headers | {"X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN"]}
        draft = self.checked(self.client.post("http://127.0.0.1:8000/listings", headers=property_headers,
            json={"create_action_id": str(uuid4()), "draft": {"property_type": "house"}}))
        command = {"request_action_id": str(uuid4()), "listing_id": draft["listing_id"],
                   "listing_revision_id": draft["revision"]["id"], "job_kind": "inspect_listing", "input_snapshot": {"mode": "succeed"}}

        run(*COMPOSE, "stop", "--timeout", "5", "rabbitmq", timeout=30)
        self.checked(self.client.get(API + "/health"))
        job = self.checked(self.client.post(API + "/jobs", headers=self.headers, json=command), 202)
        self.assertEqual(job["status"], "queued")
        failed_publish = self.wait(lambda: (row if (row := self.row("SELECT * FROM agent.dispatches WHERE job_id=%s", (job["id"],)))["publish_attempts"] > 0 else None))
        self.assertIsNone(failed_publish["sent_at"])
        self.assertEqual(failed_publish["last_error_code"], "broker_unavailable")
        run(*COMPOSE, "up", "-d", "--wait", "rabbitmq", timeout=120)
        result = self.completed(job)
        self.assertEqual((result["attempt_count"], result["validated_output"]["execution_scope"]), (1, "ci"))

        replay = self.checked(self.client.post(API + "/jobs", headers=self.headers, json=command), 202)
        self.assertEqual(replay["id"], job["id"])
        self.assertEqual(self.client.post(API + "/jobs", headers=self.headers,
            json=command | {"input_snapshot": {"mode": "permanent_fail"}}).status_code, 409)
        self.inject(job)
        sleep(.4)
        self.assertEqual(self.status(job)["attempt_count"], 1)
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.job_results WHERE job_id=%s", (job["id"],))["n"], 1)
        buyer = self.headers | {"Authorization": "Bearer " + access_token(self.client, "buyer")}
        self.assertEqual(self.client.get(API + "/jobs/" + job["id"], headers=buyer).status_code, 404)
        self.assertEqual(self.client.post(API + "/jobs", headers=buyer, json=command).status_code, 404)
        self.assertEqual(self.client.get(API + "/jobs/" + job["id"]).status_code, 401)

        scope = "ci-second"
        self.oneoff("estateflow-identity-test-scope-api", "agent-api", "-p", "127.0.0.1:8003:8000", "-e", "ESTATEFLOW_EXECUTION_SCOPE=" + scope)

        def ready():
            try:
                return self.client.get("http://127.0.0.1:8003/health").status_code == 200
            except httpx.HTTPError:
                return False
        self.wait(ready)
        foreign = self.checked(self.client.post("http://127.0.0.1:8003/jobs", headers=self.headers,
            json=command | {"request_action_id": str(uuid4())}), 202)
        self.inject(foreign)  # Wrong route and forged scope still fail the DB claim guard.
        sleep(1.2)
        self.assertEqual((self.status(foreign)["status"], self.status(foreign)["attempt_count"]), ("queued", 0))
        dispatch = self.row("SELECT * FROM agent.dispatches WHERE job_id=%s", (foreign["id"],))
        self.assertEqual(dispatch["publish_attempts"], 0)
        self.assertIsNone(dispatch["sent_at"])
        self.oneoff("estateflow-identity-test-scope-worker", "agent-worker", "-e", "ESTATEFLOW_EXECUTION_SCOPE=" + scope)
        run(*COMPOSE, "run", "--rm", "--no-deps", "-T", "-e", "ESTATEFLOW_EXECUTION_SCOPE=" + scope,
            "agent-dispatcher", "python", "-m", "project.services.agent.dispatcher", "--once", timeout=30)
        result = self.completed(foreign, "http://127.0.0.1:8003")
        self.assertEqual((result["attempt_count"], result["validated_output"]["execution_scope"]), (1, scope))
        self.assertEqual(self.status(job)["validated_output"]["execution_scope"], "ci")

    def test_showcase_generation_and_delivery_recovery(self):
        scope = "ESTATEFLOW_EXECUTION_SCOPE=ci-showcase"
        origin = "http://127.0.0.1:8005"
        self.oneoff("estateflow-test-showcase-api", "agent-api", "-p", "127.0.0.1:8005:8000", "-e", scope)
        self.oneoff("estateflow-test-showcase-dispatcher", "agent-dispatcher", "-e", scope)
        self.oneoff("estateflow-test-showcase-worker", "agent-worker", "-e", scope,
                    "-e", "ESTATEFLOW_AGENT_EXECUTOR=showcase", "-e", "ESTATEFLOW_AGENT_LEASE_TTL_SECONDS=4",
                    "-e", "ESTATEFLOW_AGENT_HEARTBEAT_INTERVAL_SECONDS=1",
                    command=("python", "/app/showcase_worker_fixture.py"))

        def ready():
            try:
                return self.client.get(origin + "/health").status_code == 200
            except httpx.HTTPError:
                return False
        self.wait(ready)

        def create(town, with_photo=False):
            fields = {"property_type": "house", "town": town, "land_area": "12.5", "land_area_unit": "perch",
                      "land_area_approximate": True}
            draft = self.checked(self.client.post(PROPERTY + "/listings", headers=self.property_headers,
                json={"create_action_id": str(uuid4()), "draft": fields}))
            path = PROPERTY + "/listings/" + draft["listing_id"]
            if with_photo:
                photo = self.upload(path, dark_entrance_png())
                draft = self.save(path, draft, [photo], **{k: v for k, v in fields.items() if k != "property_type"})
            return draft, path

        def submit(draft, kind="generate_showcase"):
            return self.checked(self.client.post(origin + "/jobs", headers=self.headers, json={
                "request_action_id": str(uuid4()), "listing_id": draft["listing_id"],
                "listing_revision_id": draft["revision"]["id"], "job_kind": kind,
            }), 202)

        earlier, path = create("Recovery town")
        unrelated = submit(earlier, "inspect_listing")
        self.completed(unrelated, origin)
        draft = self.save(path, earlier, [], town="Recovery town", land_area="12.5",
                          land_area_unit="perch", land_area_approximate=True)
        job = submit(draft)
        self.assertIsNone(self.row("SELECT source_inspection_job_id FROM agent.jobs WHERE id=%s",
                                   (job["id"],))["source_inspection_job_id"])

        def committed_showcase():
            saved = self.checked(self.client.get(path + "/showcase", headers=self.property_headers))["showcase"]
            return saved if saved and saved["source_job_id"] == job["id"] else None
        original = self.wait(committed_showcase)
        result = self.completed(job, origin)
        self.assertEqual(result["saved_property_showcase_id"], original["id"])
        status_path = f"/listings/{draft['listing_id']}/showcase-job"
        latest = self.checked(self.client.get(origin + status_path, headers=self.headers))
        self.assertEqual(latest["id"], job["id"])
        self.assertEqual(latest["saved_property_showcase_id"], original["id"])
        other = self.headers | {"Authorization": "Bearer " + access_token(self.client, "second-seller")}
        self.assertIsNone(self.checked(self.client.get(origin + status_path, headers=other)))
        self.assertIsNone(self.checked(self.client.get(API + status_path, headers=self.headers)))
        self.assertEqual(result["attempt_count"], 4)
        self.assertEqual(result["attempts"][0]["status"], "expired")
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.runs WHERE job_id=%s AND model_id IS NOT NULL",
                                  (job["id"],))["n"], 1)
        output = result["validated_output"]
        self.assertIn("access_road_width", output["missing_fields"])
        self.assertIn("approximately 12.5 perch", output["draft"]["description"])
        self.assertEqual(output["draft"]["gallery_photos"], [])

        valid, matching_path = create("Matching inspection", with_photo=True)
        inspector = submit(valid, "inspect_listing")
        self.completed(inspector, origin)
        linked = submit(valid)
        linked_result = self.completed(linked, origin)["validated_output"]
        self.assertEqual(str(self.row("SELECT source_inspection_job_id FROM agent.jobs WHERE id=%s",
                                     (linked["id"],))["source_inspection_job_id"]), inspector["id"])
        photo = valid["photos"][0]["photo_id"]
        self.assertIn({"category": "photo_quality", "photo_ids": [photo]}, linked_result["photo_issues"])
        self.assertEqual(linked_result["draft"]["gallery_photos"], [{"photo_id": photo}])
        self.assertEqual(linked_result["draft"]["featured_photos"][0]["photo_id"], photo)
        self.save(matching_path, valid, [photo], town="Newer draft")
        obsolete = submit(valid)

        def stale():
            result = self.status(obsolete, origin)
            return result if result["status"] in ("superseded", "failed", "succeeded") else None

        self.assertEqual(self.wait(stale)["status"], "superseded")

        for town in ("Invented claim", "Foreign media", "Duplicate features"):
            with self.subTest(town=town):
                draft, path = create(town, with_photo=town == "Duplicate features")
                invalid = submit(draft)

                def failed():
                    result = self.status(invalid, origin)
                    return result if result["status"] in ("superseded", "failed", "succeeded") else None

                failure = self.wait(failed)
                self.assertEqual(failure["status"], "failed", failure)
                self.assertEqual(failure["error_code"], "invalid_showcase_output")
                self.assertIsNone(failure["saved_property_showcase_id"])
                self.assertIsNone(self.checked(self.client.get(path + "/showcase", headers=self.property_headers))["showcase"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
