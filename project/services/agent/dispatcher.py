"""Scope-bound transactional outbox; broker failure never fails the job."""
import argparse
import signal
from threading import Event
from uuid import uuid4
from sqlalchemy.exc import SQLAlchemyError
from .config import Settings
from .db import transaction, one, rows
from .rabbitmq import publish, BrokerUnavailable


def add_dispatch(db, job, available_at):
    return one(db, """INSERT INTO agent.dispatches (id,job_id,dispatch_no,available_at)
        SELECT %s,%s,coalesce(max(dispatch_no),0)+1,%s FROM agent.dispatches WHERE job_id=%s RETURNING id""",
        (uuid4(), job, available_at, job))


def reconcile(db, settings):
    jobs = rows(db, """SELECT j.id,j.available_at FROM agent.jobs j
        WHERE j.execution_scope=%s AND j.status IN ('queued','retry_wait') AND j.available_at<=now()
        AND NOT EXISTS (SELECT 1 FROM agent.dispatches d WHERE d.job_id=j.id AND d.sent_at IS NULL)
        AND NOT EXISTS (SELECT 1 FROM agent.dispatches d WHERE d.job_id=j.id
                        AND d.sent_at>now() - %s * interval '1 second')
        ORDER BY j.available_at LIMIT 50 FOR UPDATE OF j SKIP LOCKED""",
        (settings.execution_scope, settings.redispatch_seconds))
    for job in jobs:
        add_dispatch(db, job["id"], job["available_at"])
    return len(jobs)


def dispatch_once(settings, publisher=publish):
    with transaction(settings) as db:
        reconcile(db, settings)
    count = 0
    # Bound each transaction to one network publish and its confirm deadline.
    for _ in range(50):
        with transaction(settings) as db:
            row = one(db, """SELECT d.*,j.execution_scope,j.job_kind FROM agent.dispatches d
                JOIN agent.jobs j ON j.id=d.job_id WHERE d.sent_at IS NULL AND d.available_at<=now()
                AND j.available_at<=now() AND j.execution_scope=%s AND j.status IN ('queued','retry_wait')
                ORDER BY d.available_at,d.id LIMIT 1 FOR UPDATE OF d SKIP LOCKED""", (settings.execution_scope,))
            if not row:
                break
            message = {key: str(row[key]) for key in ("job_id", "execution_scope", "job_kind")}
            message.update(dispatch_id=str(row["id"]), dispatch_no=row["dispatch_no"])
            try:
                publisher(settings, message)
            except BrokerUnavailable:
                db.exec_driver_sql("""UPDATE agent.dispatches SET publish_attempts=publish_attempts+1,
                    last_attempt_at=clock_timestamp(),last_error_code='broker_unavailable',
                    available_at=clock_timestamp()+%s*interval '1 second' WHERE id=%s""",
                    (settings.backoff(row["publish_attempts"] + 1), row["id"]))
            else:
                db.exec_driver_sql("""UPDATE agent.dispatches SET sent_at=clock_timestamp(),
                    publish_attempts=publish_attempts+1,last_attempt_at=clock_timestamp(),last_error_code=NULL WHERE id=%s""", (row["id"],))
                count += 1
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    once = parser.parse_args().once
    settings, stop = Settings.from_env(), Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            dispatch_once(settings)
        except SQLAlchemyError:
            print("Agent dispatcher: job store unavailable", flush=True)
        if once:
            return
        stop.wait(settings.dispatcher_poll_seconds)


if __name__ == "__main__":
    main()
