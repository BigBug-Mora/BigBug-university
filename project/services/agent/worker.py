"""Celery transport entrypoint; PostgreSQL owns execution attempts and results."""
import logging
import os
import socket
from uuid import UUID
from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded, Reject
from sqlalchemy.exc import SQLAlchemyError
from .config import Settings
from .claims import claim_job_attempt, complete_attempt_success, complete_attempt_failure, FencedAttempt
from .claims import checkpoint_showcase, complete_showcase
from .executors import execute, PermanentFailure, TransientFailure
from .heartbeat import Heartbeat
from .rabbitmq import TASK, topology
from . import showcase_delivery


def run_job(settings, message):
    if not isinstance(message, dict) or message.get("execution_scope") != settings.execution_scope:
        return "ignored"
    try:
        job_id = UUID(message["job_id"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return "ignored"
    claim = claim_job_attempt(settings, job_id, f"{socket.gethostname()}:{os.getpid()}")
    if not claim:
        return "ignored"
    try:
        with Heartbeat(settings, claim) as heartbeat:
            output = claim.checkpointed_output
            if output is None:
                outcome = execute(settings, claim, heartbeat.checkpoint)
                if outcome.deliver_showcase:
                    checkpoint_showcase(settings, claim, outcome.output, outcome.metrics)
                    output = outcome.output
            if output is not None:
                showcase_id = showcase_delivery.deliver(claim, output, heartbeat.checkpoint)
                heartbeat.checkpoint()
                return complete_showcase(settings, claim, showcase_id)
            heartbeat.checkpoint()
        complete_attempt_success(settings, claim, outcome.output, metrics=outcome.metrics)
        return "succeeded"
    except FencedAttempt:
        return "fenced"
    except (PermanentFailure, TransientFailure, SoftTimeLimitExceeded) as error:
        code = ("soft_timeout" if isinstance(error, SoftTimeLimitExceeded) else
                "permanent_failure" if isinstance(error, PermanentFailure) else "transient_failure")
        if str(error) in {"invalid_showcase_output", "showcase_delivery_unavailable"}:
            code = str(error)
        try:
            complete_attempt_failure(settings, claim, code, permanent=isinstance(error, PermanentFailure),
                                     metrics=getattr(error, "metrics", None))
        except FencedAttempt:
            return "fenced"
        return code
    except SQLAlchemyError:
        raise
    except Exception:
        # Unexpected executor errors are bounded transient failures; never log input/exception text.
        try:
            complete_attempt_failure(settings, claim, "execution_error")
        except FencedAttempt:
            return "fenced"
        return "execution_error"


def create_celery(settings):
    # HTTP request logging can include signed media URLs and service credentials.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    logging.getLogger("httpcore2").setLevel(logging.WARNING)
    app = Celery("estateflow", broker=settings.broker_url, set_as_current=False)
    app.conf.update(task_queues=(topology(settings),), task_default_queue=settings.queue,
        task_default_exchange="estateflow.jobs", task_default_exchange_type="direct", task_default_routing_key=settings.queue,
        task_create_missing_queues=False, accept_content=["json"], task_serializer="json", result_serializer="json",
        task_ignore_result=True, worker_concurrency=2, worker_prefetch_multiplier=1,
        task_acks_late=True, task_reject_on_worker_lost=True, task_acks_on_failure_or_timeout=False,
        task_soft_time_limit=settings.soft_timeout_seconds, task_time_limit=settings.hard_timeout_seconds,
        broker_connection_timeout=settings.publish_timeout_seconds, broker_connection_retry_on_startup=True,
        broker_transport_options={"confirm_publish": True}, worker_enable_remote_control=False,
        worker_send_task_events=False, task_send_sent_event=False)

    @app.task(name=TASK, shared=False)
    def execute_task(message):
        try:
            return run_job(settings, message)
        except SQLAlchemyError:
            raise Reject("job_store_unavailable", requeue=True) from None

    return app


# CLI imports this once per worker process; tests build isolated apps explicitly.
app = create_celery(Settings.from_env()) if os.getenv("ESTATEFLOW_AGENT_DATABASE_URL") and os.getenv("ESTATEFLOW_EXECUTION_SCOPE") else None
