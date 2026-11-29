"""PostgreSQL is the authority for claims, fencing and all execution outcomes."""
from dataclasses import dataclass, field
from uuid import uuid4
from psycopg.types.json import Jsonb
from .db import one, transaction
from .outbox import add_dispatch


class FencedAttempt(Exception):
    pass


@dataclass(frozen=True)
class Claim:
    job: dict = field(repr=False)
    attempt: dict = field(repr=False)
    checkpointed_output: dict | None = field(default=None, repr=False)


def record_metrics(db, attempt, metrics):
    if metrics is not None:
        db.exec_driver_sql("""UPDATE agent.runs SET model_id=%s,input_tokens=%s,output_tokens=%s,provider_ms=%s
                              WHERE id=%s""", (metrics.model_id, metrics.input_tokens, metrics.output_tokens,
                                                metrics.provider_ms, attempt["run_id"]))


def close_run(db, attempt, status, code=None, *, metrics=None):
    record_metrics(db, attempt, metrics)
    db.exec_driver_sql("UPDATE agent.runs SET status=%s,failure_code=%s,finished_at=clock_timestamp() WHERE id=%s",
                       (status, code, attempt["run_id"]))


def expire(db, attempt):
    db.exec_driver_sql("""UPDATE agent.job_attempts SET status='expired',failure_code='lease_expired',
                          finished_at=clock_timestamp() WHERE id=%s AND status='running'""", (attempt["id"],))
    close_run(db, attempt, "failed", "lease_expired")


def retry_or_fail(db, settings, job, attempt, code, *, permanent=False):
    checkpoint = showcase_checkpoint(db, job)
    if permanent or (attempt["attempt_no"] >= 3 and checkpoint is None):
        db.exec_driver_sql("UPDATE agent.jobs SET status='failed',failure_code=%s,finished_at=clock_timestamp() WHERE id=%s",
                           (code, job["id"]))
    else:
        row = one(db, """UPDATE agent.jobs SET status='retry_wait',failure_code=%s,
                         available_at=clock_timestamp()+%s*interval '1 second' WHERE id=%s RETURNING available_at""",
                  (code, settings.backoff(attempt["attempt_no"]), job["id"]))
        add_dispatch(db, job["id"], row["available_at"])


def claim_job_attempt(settings, job_id, worker_id):
    with transaction(settings) as db:
        job = one(db, "SELECT * FROM agent.jobs WHERE id=%s FOR UPDATE", (job_id,))
        if not job or job["execution_scope"] != settings.execution_scope:
            return None
        if job["status"] in ("succeeded", "failed", "superseded"):
            return None
        checkpoint = showcase_checkpoint(db, job)
        active = one(db, """SELECT *,lease_expires_at>clock_timestamp() AS live FROM agent.job_attempts
                            WHERE job_id=%s AND status='running'""", (job_id,))
        if active:
            if active["live"]:
                return None
            expire(db, active)
        if one(db, "SELECT available_at>clock_timestamp() AS waiting FROM agent.jobs WHERE id=%s", (job_id,))["waiting"]:
            return None
        number = one(db, "SELECT count(*) AS n FROM agent.job_attempts WHERE job_id=%s", (job_id,))["n"] + 1
        if number > 3 and checkpoint is None:
            db.exec_driver_sql("""UPDATE agent.jobs SET status='failed',failure_code='attempts_exhausted',
                                  finished_at=clock_timestamp() WHERE id=%s""", (job_id,))
            return None
        run_id = uuid4()
        workflow = {"inspect_listing": "property_inspector", "generate_showcase": "showcase_creator"}[job["job_kind"]]
        db.exec_driver_sql("""INSERT INTO agent.runs (id,workflow,correlation_id,job_id,actor_account_id,status)
                              VALUES (%s,%s,%s,%s,%s,'running')""",
                           (run_id, workflow, job_id, job_id, job["requested_by_account_id"]))
        attempt = one(db, """INSERT INTO agent.job_attempts
            (id,job_id,attempt_no,claim_token,worker_id,run_id,status,claimed_at,heartbeat_at,lease_expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,'running',statement_timestamp(),statement_timestamp(),
                    statement_timestamp()+%s*interval '1 second') RETURNING *""",
            (uuid4(), job_id, number, uuid4(), worker_id, run_id, settings.lease_ttl_seconds))
        db.exec_driver_sql("UPDATE agent.jobs SET status='running',failure_code=NULL WHERE id=%s", (job_id,))
        return Claim(dict(job), dict(attempt), checkpoint)


def showcase_checkpoint(db, job):
    if job["job_kind"] != "generate_showcase":
        return None
    row = one(db, "SELECT validated_output FROM agent.job_results WHERE job_id=%s", (job["id"],))
    return row["validated_output"] if row else None


def renew_attempt_lease(settings, claim):
    with transaction(settings) as db:
        updated = db.exec_driver_sql("""UPDATE agent.job_attempts SET heartbeat_at=clock_timestamp(),
            lease_expires_at=clock_timestamp()+%s*interval '1 second'
            WHERE id=%s AND claim_token=%s AND status='running' AND lease_expires_at>clock_timestamp()""",
            (settings.lease_ttl_seconds, claim.attempt["id"], claim.attempt["claim_token"]))
        if updated.rowcount != 1:
            raise FencedAttempt


def fenced(db, settings, claim, outcome, code):
    job = one(db, "SELECT * FROM agent.jobs WHERE id=%s FOR UPDATE", (claim.job["id"],))
    if not job or job["execution_scope"] != settings.execution_scope or job["status"] != "running":
        raise FencedAttempt
    attempt = one(db, """UPDATE agent.job_attempts SET status=%s,failure_code=%s,finished_at=clock_timestamp()
        WHERE id=%s AND job_id=%s AND claim_token=%s AND status='running'
        AND lease_expires_at>clock_timestamp() RETURNING *""",
        (outcome, code, claim.attempt["id"], job["id"], claim.attempt["claim_token"]))
    if not attempt:
        raise FencedAttempt
    return job, attempt


def complete_attempt_success(settings, claim, output, *, metrics=None):
    with transaction(settings) as db:
        job, attempt = fenced(db, settings, claim, "succeeded", None)
        db.exec_driver_sql("""INSERT INTO agent.job_results (job_id,produced_by_attempt_id,validated_output)
            VALUES (%s,%s,%s) ON CONFLICT (job_id) DO NOTHING""", (job["id"], attempt["id"], Jsonb(output)))
        close_run(db, attempt, "succeeded", metrics=metrics)
        db.exec_driver_sql("UPDATE agent.jobs SET status='succeeded',failure_code=NULL,finished_at=clock_timestamp() WHERE id=%s", (job["id"],))


def checkpoint_showcase(settings, claim, output, metrics):
    with transaction(settings) as db:
        # Lock in the same order as completion and recovery without closing this attempt.
        job = one(db, "SELECT * FROM agent.jobs WHERE id=%s FOR UPDATE", (claim.job["id"],))
        attempt = one(db, """SELECT * FROM agent.job_attempts WHERE id=%s AND job_id=%s
            AND claim_token=%s AND status='running' AND lease_expires_at>clock_timestamp()""",
            (claim.attempt["id"], claim.job["id"], claim.attempt["claim_token"]))
        if (not job or job["execution_scope"] != settings.execution_scope or job["status"] != "running"
                or job["job_kind"] != "generate_showcase" or not attempt):
            raise FencedAttempt
        db.exec_driver_sql("""INSERT INTO agent.job_results (job_id,produced_by_attempt_id,validated_output)
            VALUES (%s,%s,%s)""", (job["id"], attempt["id"], Jsonb(output)))
        record_metrics(db, attempt, metrics)


def complete_showcase(settings, claim, showcase_id):
    outcome = "succeeded" if showcase_id is not None else "superseded"
    with transaction(settings) as db:
        job, attempt = fenced(db, settings, claim, outcome, None)
        db.exec_driver_sql("UPDATE agent.job_results SET saved_property_showcase_id=%s WHERE job_id=%s",
                           (showcase_id, job["id"]))
        close_run(db, attempt, outcome)
        db.exec_driver_sql("""UPDATE agent.jobs SET status=%s,failure_code=NULL,finished_at=clock_timestamp()
                              WHERE id=%s""", (outcome, job["id"]))
    return outcome


def complete_attempt_failure(settings, claim, code, *, permanent=False, metrics=None):
    with transaction(settings) as db:
        job, attempt = fenced(db, settings, claim, "permanent_failure" if permanent else "transient_failure", code)
        close_run(db, attempt, "failed", code, metrics=metrics)
        retry_or_fail(db, settings, job, attempt, code, permanent=permanent)
