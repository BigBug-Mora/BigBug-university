from concurrent.futures import ThreadPoolExecutor
from time import sleep
from unittest.mock import patch
from uuid import UUID, uuid4
from project.services.agent.claims import (claim_job_attempt, renew_attempt_lease,
    complete_attempt_success, complete_attempt_failure, FencedAttempt)
from project.services.agent.db import transaction
from project.services.agent.executors import RunMetrics
from project.services.agent.recovery import recover_stale_jobs_and_attempts
from project.services.agent.rabbitmq import TASK
from project.services.agent.worker import run_job, create_celery
from project.services.agent.tests.support import AgentCase


class ClaimTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.settings = self.settings.model_copy(update={"executor": "deterministic",
            "lease_ttl_seconds": 1, "heartbeat_interval_seconds": .15})

    def message(self, job):
        return {"job_id": job["id"], "execution_scope": self.settings.execution_scope}

    def test_worker_tasks_keep_their_app_settings(self):
        other_settings = self.settings.model_copy(update={"execution_scope": "other-worker"})
        with create_celery(self.settings) as first, create_celery(other_settings) as second:
            with patch("project.services.agent.worker.run_job") as run:
                first.tasks[TASK].run({})
                second.tasks[TASK].run({})
        self.assertEqual([call.args[0] for call in run.call_args_list], [self.settings, other_settings])

    def current(self, job):
        return self.client.get("/jobs/" + job["id"], headers=self.headers).json()

    def due(self, job):
        self.execute("UPDATE agent.jobs SET available_at=clock_timestamp()-interval '1 second' WHERE id=%s", (job["id"],))

    def test_atomic_duplicate_claim_and_single_result(self):
        job = self.submit()
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: claim_job_attempt(self.settings, UUID(job["id"]), "unit"), range(2)))
        self.assertEqual(sum(claim is not None for claim in claims), 1)
        claim = next(claim for claim in claims if claim)
        renew_attempt_lease(self.settings, claim)
        complete_attempt_success(self.settings, claim, {"result": "ok"})
        self.assertEqual(self.current(job)["status"], "succeeded")
        self.assertIsNone(claim_job_attempt(self.settings, UUID(job["id"]), "duplicate"))
        with self.assertRaises(FencedAttempt):
            complete_attempt_success(self.settings, claim, {"result": "late"})
        self.assertEqual(self.row("SELECT count(*) AS n FROM agent.job_results WHERE job_id=%s", (job["id"],))["n"], 1)
        self.assertEqual(self.current(job)["validated_output"], {"result": "ok"})

    def test_expired_lease_cannot_heartbeat_or_complete_and_takeover_succeeds(self):
        job = self.submit()
        old = claim_job_attempt(self.settings, UUID(job["id"]), "old")
        sleep(1.1)
        metrics = RunMetrics("fixture-model", 2, 3, 4)
        for operation in (lambda: renew_attempt_lease(self.settings, old),
                          lambda: complete_attempt_success(self.settings, old, {"late": True}, metrics=metrics),
                          lambda: complete_attempt_failure(self.settings, old, "late", metrics=metrics)):
            with self.assertRaises(FencedAttempt):
                operation()
        self.assertIsNone(self.row("SELECT model_id FROM agent.runs WHERE id=%s", (old.attempt["run_id"],))["model_id"])
        replacement = claim_job_attempt(self.settings, UUID(job["id"]), "new")
        self.assertEqual(replacement.attempt["attempt_no"], 2)
        with self.assertRaises(FencedAttempt):
            complete_attempt_success(self.settings, old, {"late": True})
        complete_attempt_success(self.settings, replacement, {"recovered": True})
        self.assertEqual([a["status"] for a in self.current(job)["attempts"]], ["expired", "succeeded"])

    def test_recovery_sweep_fences_stale_attempt_and_schedules_retry(self):
        job = self.submit()
        old = claim_job_attempt(self.settings, UUID(job["id"]), "stalled")
        sleep(1.1)
        with transaction(self.settings) as db:
            self.assertEqual(recover_stale_jobs_and_attempts(db, self.settings), 1)
        self.assertEqual(self.current(job)["status"], "retry_wait")
        with self.assertRaises(FencedAttempt):
            complete_attempt_success(self.settings, old, {"late": True})
        self.due(job)
        self.assertEqual(run_job(self.settings, self.message(job)), "succeeded")
        self.assertEqual(self.current(job)["attempt_count"], 2)

    def test_transient_retry_exhausts_at_three_and_permanent_stops_at_one(self):
        for mode, expected in (("transient_always", 3), ("permanent_fail", 1)):
            job = self.submit(self.command(input_snapshot={"mode": mode}))
            for _ in range(expected):
                self.due(job)
                run_job(self.settings, self.message(job))
            current = self.current(job)
            self.assertEqual(current["status"], "failed")
            self.assertEqual(current["attempt_count"], expected)
            self.assertEqual(run_job(self.settings, self.message(job)), "ignored")
            self.assertIsNone(current["validated_output"])
            self.assertEqual(self.row("SELECT count(*) AS n FROM agent.dispatches WHERE job_id=%s", (job["id"],))["n"], expected)

    def test_transient_then_success_and_heartbeat_during_stall(self):
        self.settings = self.settings.model_copy(update={"lease_ttl_seconds": 3, "heartbeat_interval_seconds": .2})
        job = self.submit(self.command(input_snapshot={"mode": "transient_then_succeed", "fail_first_n": 1, "stall_ms": 3500}))
        self.assertEqual(run_job(self.settings, self.message(job)), "transient_failure")
        self.due(job)
        self.assertEqual(run_job(self.settings, self.message(job)), "succeeded")
        current = self.current(job)
        self.assertEqual(current["validated_output"]["attempt_no"], 2)
        self.assertEqual(current["attempt_count"], 2)
        self.assertGreater(current["attempts"][-1]["heartbeat_at"], current["attempts"][-1]["claimed_at"])

    def test_foreign_scope_and_forged_token_have_zero_effect(self):
        job = self.submit()
        foreign = self.settings.model_copy(update={"execution_scope": "foreign-scope"})
        self.assertIsNone(claim_job_attempt(foreign, UUID(job["id"]), "foreign"))
        self.assertEqual(run_job(foreign, self.message(job)), "ignored")
        self.assertEqual(self.current(job), job)
        claim = claim_job_attempt(self.settings, UUID(job["id"]), "owner")
        from project.services.agent.claims import Claim
        forged = Claim(claim.job, claim.attempt | {"claim_token": uuid4()})
        with self.assertRaises(FencedAttempt):
            renew_attempt_lease(self.settings, forged)
        with self.assertRaises(FencedAttempt):
            complete_attempt_success(self.settings, forged, {"forged": True})
        complete_attempt_success(self.settings, claim, {"ok": True})

    def test_expired_third_attempt_has_no_fourth_claim(self):
        job = self.submit()
        for number in (1, 2):
            claim = claim_job_attempt(self.settings, UUID(job["id"]), "unit")
            self.assertEqual(claim.attempt["attempt_no"], number)
            complete_attempt_failure(self.settings, claim, "transient")
            self.due(job)
        claim_job_attempt(self.settings, UUID(job["id"]), "last")
        sleep(1.1)
        with transaction(self.settings) as db:
            recover_stale_jobs_and_attempts(db, self.settings)
        self.assertEqual(self.current(job)["status"], "failed")
        self.assertIsNone(claim_job_attempt(self.settings, UUID(job["id"]), "fourth"))

    def test_celery_policy_and_explicit_executor_validation(self):
        app = create_celery(self.settings)
        self.addCleanup(app.close)
        self.assertEqual(app.conf.worker_concurrency, 2)
        self.assertEqual(app.conf.worker_prefetch_multiplier, 1)
        self.assertTrue(app.conf.task_acks_late)
        self.assertTrue(app.conf.task_reject_on_worker_lost)
        self.assertEqual([q.name for q in app.conf.task_queues], [self.settings.queue])
        self.assertEqual(app.conf.task_soft_time_limit, 120)
        job = self.submit(self.command(input_snapshot={"unknown": "not logged"}))
        self.assertEqual(run_job(self.settings, self.message(job)), "permanent_failure")
        self.assertEqual(self.current(job)["attempt_count"], 1)

    def test_registered_showcase_executor_uses_same_claim_and_result_path(self):
        from project.services.agent.executors import register, REGISTRY
        name = "fixture-" + uuid4().hex
        register(name, "generate_showcase", lambda settings, claim, checkpoint: {"registered": True})
        self.addCleanup(REGISTRY.pop, (name, "generate_showcase"))
        settings = self.settings.model_copy(update={"executor": name})
        job = self.submit(self.command(job_kind="generate_showcase"))
        self.assertEqual(run_job(settings, self.message(job)), "succeeded")
        self.assertEqual(self.current(job)["validated_output"], {"registered": True})
        self.assertEqual(self.row("SELECT workflow FROM agent.runs WHERE job_id=%s", (job["id"],))["workflow"], "showcase_creator")
