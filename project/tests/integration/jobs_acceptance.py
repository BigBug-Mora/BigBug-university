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
from .fixture_identity import access_token
from .identity_acceptance import COMPOSE, ROOT, TEST_SETTINGS, psql, run

API = "http://127.0.0.1:8002"
PROPERTY = "http://127.0.0.1:8000"
PHOTO = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGPg4OAAAAA0ABl8aCr0AAAAAElFTkSuQmCC")


class JobsStackTest(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(httpx.Client(timeout=5, follow_redirects=False))
        self.token = access_token(self.client, "seller")
        self.headers = {"Authorization": "Bearer " + self.token,
                        "X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_AGENT_TOKEN"]}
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
        return self.wait(lambda: (value if (value := self.status(job, origin))["status"] == "succeeded" else None))

    def oneoff(self, name, service, *arguments):
        process = subprocess.Popen([*COMPOSE, "run", "--rm", "--no-deps", "--name", name, *arguments, service],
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

    def inject(self, job):
        # Validate UUID before embedding a literal in a Python argv (never a shell).
        job_id = str(UUID(job["id"]))
        script = ("from uuid import uuid4; from project.services.agent.config import Settings; "
                  "from project.services.agent.rabbitmq import publish; s=Settings.from_env(); "
                  f"publish(s,dict(job_id={job_id!r},dispatch_id=str(uuid4()),dispatch_no=100,"
                  "execution_scope=s.execution_scope,job_kind='inspect_listing'))")
        run(*COMPOSE, "exec", "-T", "agent-dispatcher", "python", "-c", script)

    def test_inspection_reads_the_claimed_revision_inside_the_worker_container(self):
        property_headers = self.headers | {"X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN"]}
        base = self.checked(self.client.post(PROPERTY + "/listings", headers=property_headers,
            json={"create_action_id": str(uuid4()), "draft": {"property_type": "house"}}))
        path = PROPERTY + "/listings/" + base["listing_id"]

        def upload():
            transfer = self.checked(self.client.post(path + "/photos/uploads", headers=property_headers, json={
                "upload_action_id": str(uuid4()), "filename": "inspection-fixture.png", "content_type": "image/png",
                "size_bytes": len(PHOTO),
            }))
            photo = transfer["photo"]["id"]
            self.assertEqual(self.client.put(transfer["upload_url"], content=PHOTO,
                                             headers=transfer["required_headers"]).status_code, 200)
            self.checked(self.client.post(f"{path}/photos/{photo}/verify", headers=property_headers))
            return photo

        def save(parent, photos, **facts):
            return self.checked(self.client.post(path + "/revisions", headers=property_headers, json={
                "edit_action_id": str(uuid4()), "parent_revision_id": parent["revision"]["id"],
                "draft": {"property_type": "house", "photo_ids": photos, **facts},
            }))

        present, missing, newer_photo = upload(), upload(), upload()
        older = save(base, [missing, present], vehicle_access=False, parking_spaces=0)
        revision_id = older["revision"]["id"]

        run(*COMPOSE, "stop", "--timeout", "5", "agent-worker", timeout=30)
        self.addCleanup(run, *COMPOSE, "up", "-d", "--wait", "agent-worker", timeout=120)
        job = self.checked(self.client.post(API + "/jobs", headers=self.headers, json={
            "request_action_id": str(uuid4()), "listing_id": base["listing_id"], "listing_revision_id": revision_id,
            "job_kind": "inspect_listing", "input_snapshot": {"photo_ids": [newer_photo]},
        }), 202)
        self.assertEqual(job["status"], "queued")
        newer = save(older, [newer_photo], vehicle_access=True, parking_spaces=2,
                     access_road_width={"number_value": "4", "unit": "m"})
        # An attached version that is gone from S3 must not resolve to the still-readable current object.
        psql("estateflow_migrator", "-c", f"UPDATE property.photos SET object_version='missing-version' WHERE id='{UUID(missing)}'")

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
