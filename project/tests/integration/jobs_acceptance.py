"""Multi-container HTTP job acceptance and broker restart smoke; no auth bypass."""
import os
import subprocess
import unittest
from time import monotonic, sleep
from uuid import UUID, uuid4
import httpx2 as httpx
from project.services.agent.config import Settings
from project.services.agent.db import transaction, one
from .fixture_identity import access_token
from .identity_acceptance import COMPOSE, ROOT, TEST_SETTINGS, run

API = "http://127.0.0.1:8002"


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
