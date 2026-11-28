"""Actual AMQP/Celery processes against disposable PostgreSQL; no eager tasks."""
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError
from project.services.agent.app import build_app
from project.services.agent.dispatcher import dispatch_once
from project.services.agent.rabbitmq import publish
from project.services.agent.tests.support import AgentCase

ROOT = Path(__file__).resolve().parents[4]


class ResilienceTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.settings = self.settings.model_copy(update={
            "executor": "deterministic", "broker_url": os.environ["ESTATEFLOW_AGENT_BROKER_URL"],
            "lease_ttl_seconds": 1, "heartbeat_interval_seconds": .15,
            "soft_timeout_seconds": 3, "hard_timeout_seconds": 4, "publish_timeout_seconds": 1,
            "redispatch_seconds": 2})
        self.logdir = self.enterContext(tempfile.TemporaryDirectory(prefix="estateflow-worker-test-"))

    def worker(self, settings=None):
        settings = settings or self.settings
        env = os.environ | {"ESTATEFLOW_AGENT_" + name.upper(): str(value)
                            for name, value in settings.model_dump().items()}
        env["ESTATEFLOW_EXECUTION_SCOPE"] = settings.execution_scope
        log = self.enterContext(open(Path(self.logdir) / (settings.execution_scope + ".log"), "w+"))
        process = subprocess.Popen([sys.executable, "-m", "celery", "-A", "project.services.agent.worker:app",
            "worker", "--pool=prefork", "--concurrency=2", "--loglevel=WARNING", "--without-gossip", "--without-mingle"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)

        def stop():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
        self.addCleanup(stop)
        return process

    def current(self, job):
        response = self.client.get("/jobs/" + job["id"], headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def wait(self, predicate, settings=None, timeout=25):
        settings = settings or self.settings
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            dispatch_once(settings)
            result = predicate()
            if result:
                return result
            sleep(.07)
        logs = "\n".join(path.read_text()[-3500:] for path in Path(self.logdir).glob("*.log"))
        self.fail("Agent integration deadline exceeded. Worker diagnostics:\n" + logs)

    def terminal(self, job, settings=None):
        return self.wait(lambda: (state if (state := self.current(job))["status"] in ("succeeded", "failed") else None), settings)

    def message(self, job, scope=None):
        return {"job_id": job["id"], "dispatch_id": str(uuid4()), "dispatch_no": 100,
                "execution_scope": scope or self.settings.execution_scope, "job_kind": job["job_kind"]}

    def test_broker_outage_acceptance_then_real_confirmed_delivery(self):
        down = self.settings.model_copy(update={"broker_url": "amqp://fixture:fixture@127.0.0.1:1//"})
        job = self.submit()
        self.assertEqual(dispatch_once(down), 0)
        dispatch = self.row("SELECT * FROM agent.dispatches WHERE job_id=%s", (job["id"],))
        self.assertEqual(dispatch["publish_attempts"], 1)
        self.assertIsNone(dispatch["sent_at"])
        self.assertEqual(dispatch["last_error_code"], "broker_unavailable")
        self.assertEqual(self.current(job)["status"], "queued")
        self.worker()
        result = self.terminal(job)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["attempt_count"], 1)
        self.assertEqual(result["validated_output"]["job_id"], job["id"])

    def test_duplicate_publish_and_delivery_produce_one_result(self):
        job = self.submit(self.command(input_snapshot={"stall_ms": 350}))
        self.worker()
        message = self.message(job)
        publish(self.settings, message)
        publish(self.settings, message)
        self.assertEqual(self.terminal(job)["status"], "succeeded")
        publish(self.settings, message)
        sleep(.4)
        self.assertEqual(self.current(job)["attempt_count"], 1)
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.job_results WHERE job_id=%s", (job["id"],))["n"], 1)

    def test_actual_killed_worker_recovers_after_lease_expiry(self):
        job = self.submit(self.command(input_snapshot={"mode": "stall_ms", "stall_ms": 2000}))
        process = self.worker()
        attempt = self.wait(lambda: self.row("SELECT * FROM agent.job_attempts WHERE job_id=%s AND status='running'", (job["id"],)))
        pid = int(attempt["worker_id"].rsplit(":", 1)[1])
        self.assertEqual(os.getpgid(pid), process.pid)  # Only kill this test's child.
        os.kill(pid, signal.SIGKILL)
        result = self.terminal(job)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual([a["status"] for a in result["attempts"]], ["expired", "succeeded"])
        stored = self.row("SELECT produced_by_attempt_id FROM agent.job_results WHERE job_id=%s", (job["id"],))
        self.assertEqual(str(stored["produced_by_attempt_id"]), result["attempts"][1]["id"])

    def test_real_soft_timeout_is_transient_and_stops_at_three(self):
        settings = self.settings.model_copy(update={"soft_timeout_seconds": 1, "hard_timeout_seconds": 2})
        job = self.submit(self.command(input_snapshot={"mode": "stall_ms", "stall_ms": 5000}))
        self.worker(settings)
        result = self.terminal(job, settings)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["attempt_count"], 3)
        self.assertEqual([a["failure_code"] for a in result["attempts"]], ["soft_timeout"] * 3)

    def test_real_transient_and_permanent_failure_budgets(self):
        self.worker()
        for mode, attempts in (("transient_always", 3), ("permanent_fail", 1)):
            job = self.submit(self.command(input_snapshot={"mode": mode}))
            result = self.terminal(job)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["attempt_count"], attempts)
            self.assertEqual(self.row("SELECT count(*) AS n FROM agent.dispatches WHERE job_id=%s", (job["id"],))["n"], attempts)

    def test_two_scopes_and_injected_foreign_frame_cannot_cross_claim(self):
        other = self.settings.model_copy(update={"execution_scope": self.settings.execution_scope + "-b"})
        with TestClient(build_app(other, self.authentication, self.services)) as client:
            response = client.post("/jobs", headers=self.headers, json=self.command())
            self.assertEqual(response.status_code, 202)
            foreign = response.json()
        own = self.submit()
        self.worker()
        publish(self.settings, self.message(foreign, self.settings.execution_scope))
        self.assertEqual(self.terminal(own)["status"], "succeeded")
        sleep(.3)
        untouched = self.current(foreign)
        self.assertEqual((untouched["status"], untouched["attempt_count"]), ("queued", 0))
        dispatch = self.row("SELECT * FROM agent.dispatches WHERE job_id=%s", (foreign["id"],))
        self.assertEqual(dispatch["publish_attempts"], 0)
        self.assertIsNone(dispatch["sent_at"])
        self.worker(other)
        result = self.terminal(foreign, other)
        self.assertEqual(result["validated_output"]["execution_scope"], other.execution_scope)
        self.assertEqual(self.current(own)["validated_output"]["execution_scope"], self.settings.execution_scope)

    def test_real_store_privileges_and_http_actor_boundaries(self):
        job = self.submit()
        for headers, expected in [({}, 401), (self.other_headers, 404)]:
            self.assertEqual(self.client.get("/jobs/" + job["id"], headers=headers).status_code, expected)
            self.assertEqual(self.client.post("/jobs", headers=headers, json=self.command()).status_code, expected)
        for statement in ["SELECT * FROM property.listings", "SELECT * FROM engagement.conversations", "SELECT * FROM account.accounts",
                          "CREATE TABLE agent.forbidden_integration (id int)", "DELETE FROM agent.jobs WHERE false"]:
            with self.assertRaises(DBAPIError) as error:
                self.execute(statement)
            self.assertEqual(error.exception.orig.sqlstate, "42501")
