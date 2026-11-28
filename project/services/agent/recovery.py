"""Recover expired workers independently of broker redelivery."""
from .db import rows, one
from .claims import expire, retry_or_fail


def recover_stale_jobs_and_attempts(db, settings):
    jobs = rows(db, """SELECT j.* FROM agent.jobs j WHERE execution_scope=%s AND status='running'
        AND EXISTS (SELECT 1 FROM agent.job_attempts a WHERE a.job_id=j.id AND a.status='running'
                    AND a.lease_expires_at<=clock_timestamp())
        ORDER BY available_at LIMIT 50 FOR UPDATE OF j SKIP LOCKED""", (settings.execution_scope,))
    for job in jobs:
        attempt = one(db, """SELECT * FROM agent.job_attempts WHERE job_id=%s AND status='running'
                             AND lease_expires_at<=clock_timestamp() FOR UPDATE""", (job["id"],))
        if attempt:
            expire(db, attempt)
            retry_or_fail(db, settings, job, attempt, "lease_expired")
    return len(jobs)
