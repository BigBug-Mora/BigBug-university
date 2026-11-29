from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch
from uuid import uuid4
from sqlalchemy.exc import DBAPIError
from fastapi import HTTPException
from project.services.agent.dispatcher import dispatch_once
from project.services.agent.rabbitmq import BrokerUnavailable
from project.services.agent.config import Settings
from project.services.agent.rabbitmq import publish
from project.services.agent.tests.support import AgentCase


class AcceptanceTests(AgentCase):
    def test_showcase_pointer_is_server_resolved_and_immutable_on_retry(self):
        pointer = uuid4()
        self.expected_showcase_id = str(pointer)
        command = self.command(job_kind="generate_showcase", input_snapshot={"expected_showcase_id": str(uuid4())})
        job = self.submit(command)
        self.expected_showcase_id = None
        self.assertEqual(self.submit(command), job)
        query = "SELECT expected_showcase_id FROM agent.jobs WHERE id=%s"
        self.assertEqual(self.row(query, (job["id"],))["expected_showcase_id"], pointer)
        other = self.submit(self.command(job_kind="generate_showcase"))
        self.assertIsNone(self.row(query, (other["id"],))["expected_showcase_id"])

    def test_transaction_rolls_back_both_job_and_dispatch_on_failure(self):
        command = self.command()
        with patch("project.services.agent.jobs.status", side_effect=HTTPException(503, "unavailable")):
            self.assertEqual(self.client.post("/jobs", headers=self.headers, json=command).status_code, 503)
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.jobs WHERE request_action_id=%s", (command["request_action_id"],))["n"], 0)

    def test_atomic_acceptance_replay_and_parameter_mismatch(self):
        command = self.command(input_snapshot={"second": 2, "first": 1})
        original = self.submit(command)
        self.assertEqual(original["status"], "queued")
        self.assertEqual(original["attempt_count"], 0)
        self.assertEqual(self.submit(command | {"input_snapshot": {"first": 1, "second": 2}}), original)
        for changed in ({"input_snapshot": {"first": 2}}, {"job_kind": "generate_showcase"}):
            self.assertEqual(self.client.post("/jobs", headers=self.headers, json=command | changed).status_code, 409)
        row = self.row("SELECT count(*) AS n,min(dispatch_no) AS first FROM agent.dispatches WHERE job_id=%s", (original["id"],))
        self.assertEqual((row["n"], row["first"]), (1, 1))
        self.assertEqual(self.row("SELECT input_snapshot FROM agent.jobs WHERE id=%s", (original["id"],))["input_snapshot"], {"first": 1, "second": 2})

    def test_concurrent_action_creates_one_outbox_row(self):
        command = self.command()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.submit(command), range(2)))
        self.assertEqual(responses[0], responses[1])
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.dispatches WHERE job_id=%s", (responses[0]["id"],))["n"], 1)

    def test_actor_ownership_auth_validation_and_redaction(self):
        command = self.command()
        job = self.submit(command)
        for headers, status in [({}, 401), (self.other_headers, 404)]:
            self.assertEqual(self.client.post("/jobs", headers=headers, json=command).status_code, status)
            self.assertEqual(self.client.get("/jobs/" + job["id"], headers=headers).status_code, status)
        for change in ({"listing_id": str(uuid4())}, {"listing_revision_id": str(uuid4())}):
            self.assertEqual(self.client.post("/jobs", headers=self.headers, json=self.command(**change)).status_code, 404)
        for change in ({"job_kind": "test_job"}, {"input_snapshot": {"text": "x" * 17000}}, {"unknown": "private"}):
            response = self.client.post("/jobs", headers=self.headers, json=self.command(**change))
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private", response.text)
        response = self.client.get("/jobs/" + job["id"], headers=self.headers)
        self.assertEqual(response.headers["cache-control"], "no-store")
        for field in ("request_fingerprint", "input_snapshot", "claim_token", "fixture-frontend-agent"):
            self.assertNotIn(field, response.text)
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_confirm_failure_backoff_scope_and_reconciliation(self):
        job = self.submit()
        failing = Mock(side_effect=BrokerUnavailable("secret broker URL"))
        self.assertEqual(dispatch_once(self.settings, failing), 0)
        row = self.row("SELECT * FROM agent.dispatches WHERE job_id=%s", (job["id"],))
        self.assertIsNone(row["sent_at"])
        self.assertEqual(row["last_error_code"], "broker_unavailable")
        self.assertEqual(row["publish_attempts"], 1)
        self.assertGreater(row["available_at"], row["last_attempt_at"])
        self.assertEqual(self.row("SELECT status FROM agent.jobs WHERE id=%s", (job["id"],))["status"], "queued")
        other = self.settings.model_copy(update={"execution_scope": "foreign-" + uuid4().hex[:8]})
        healthy = Mock()
        self.assertEqual(dispatch_once(other, healthy), 0)
        healthy.assert_not_called()
        self.execute("UPDATE agent.dispatches SET available_at=now()-interval '1 second' WHERE job_id=%s", (job["id"],))
        self.assertEqual(dispatch_once(self.settings, healthy), 1)
        row = self.row("SELECT * FROM agent.dispatches WHERE job_id=%s", (job["id"],))
        self.assertEqual(row["publish_attempts"], 2)
        self.assertIsNotNone(row["sent_at"])
        self.assertIsNone(row["last_error_code"])
        self.assertEqual(set(healthy.call_args.args[1]), {"job_id", "dispatch_id", "dispatch_no", "execution_scope", "job_kind"})
        self.execute("UPDATE agent.dispatches SET sent_at=now()-interval '2 minutes' WHERE job_id=%s", (job["id"],))
        self.assertEqual(dispatch_once(self.settings, healthy), 1)
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.dispatches WHERE job_id=%s", (job["id"],))["n"], 2)

    def test_runtime_role_has_only_scoped_agent_privileges(self):
        self.assertEqual(self.row("SELECT current_user AS role,current_setting('server_version_num')::int AS version")["role"], "estateflow_agent")
        for query in ["SELECT * FROM property.listings", "SELECT * FROM engagement.conversations", "SELECT * FROM account.accounts",
                      "CREATE TABLE agent.forbidden (id int)", "CREATE TEMP TABLE forbidden (id int)",
                      "UPDATE agent.jobs SET execution_scope='hijack'", "UPDATE agent.jobs SET input_snapshot='{}'"]:
            with self.assertRaises(DBAPIError):
                self.execute(query)
        for table in ("jobs", "runs", "dispatches", "job_attempts", "job_results"):
            with self.assertRaises(DBAPIError):
                self.execute(f"DELETE FROM agent.{table} WHERE false")

    def test_invalid_configuration_fails_closed(self):
        for fields in ({"execution_scope": ""}, {"execution_scope": "other.*"},
                       {"heartbeat_interval_seconds": 60}, {"soft_timeout_seconds": 151}):
            with self.assertRaises(ValueError):
                Settings(**(self.settings.model_dump() | fields))

    def test_publisher_declares_durable_confirmed_json_route(self):
        message = {"job_id": str(uuid4()), "dispatch_id": str(uuid4()), "dispatch_no": 1,
                   "execution_scope": self.settings.execution_scope, "job_kind": "inspect_listing"}
        with patch("project.services.agent.rabbitmq.Connection") as connection, patch("project.services.agent.rabbitmq.Producer") as producer:
            publish(self.settings, message)
            self.assertTrue(connection.call_args.kwargs["transport_options"]["confirm_publish"])
            options = producer.return_value.publish.call_args.kwargs
            self.assertEqual(options["delivery_mode"], 2)
            self.assertTrue(options["mandatory"])
            self.assertEqual(options["routing_key"], self.settings.queue)
            self.assertEqual(options["serializer"], "json")
            self.assertTrue(options["declare"][0].durable)
