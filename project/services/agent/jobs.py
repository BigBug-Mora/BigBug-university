"""Atomic job/outbox acceptance and allowlisted recoverable progress."""
from uuid import uuid4
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from .db import one, rows
from .showcase_inspection import compatible, select_inspection


def latest_showcase(db, listing, actor, scope):
    row = one(db, """SELECT j.id,j.input_revision_id,j.status,j.failure_code,r.saved_property_showcase_id
        FROM agent.jobs j LEFT JOIN agent.job_results r ON j.id=r.job_id AND j.status='succeeded'
        WHERE j.listing_id=%s AND j.requested_by_account_id=%s AND j.execution_scope=%s
          AND j.job_kind='generate_showcase'
        ORDER BY j.created_at DESC,j.id DESC LIMIT 1""", (listing, actor, scope))
    return dict(row) | {"error_message": failure_message(row["failure_code"])} if row else None


def latest_inspection(db, listing, actor, scope):
    row = one(db, """SELECT j.id,j.input_revision_id,j.status,j.failure_code,r.validated_output
        FROM agent.jobs j LEFT JOIN agent.job_results r ON j.id=r.job_id AND j.status='succeeded'
        WHERE j.listing_id=%s AND j.requested_by_account_id=%s AND j.execution_scope=%s
          AND j.job_kind='inspect_listing'
        ORDER BY j.created_at DESC,j.id DESC LIMIT 1""", (listing, actor, scope))
    if row is None:
        return None
    return {"id": row["id"], "input_revision_id": row["input_revision_id"], "status": row["status"],
            "error_message": failure_message(row["failure_code"]),
            "report": compatible(row, row["input_revision_id"])}


def failure_message(error):
    return {
        "invalid_showcase_output": "The proposed showcase could not be verified against this listing. Try again.",
        "showcase_delivery_unavailable": "The showcase is prepared. Delivery will retry automatically.",
    }.get(error, "The job could not complete. Retry or review its inputs." if error else None)


def status(db, job, actor):
    result = one(db, """SELECT id,job_kind,listing_id,input_revision_id,execution_scope,status,
                        available_at,failure_code,created_at,finished_at FROM agent.jobs
                        WHERE id=%s AND requested_by_account_id=%s""", (job, actor))
    if result is None:
        raise HTTPException(404, "Job unavailable")
    attempts = rows(db, """SELECT id,attempt_no,status,claimed_at,heartbeat_at,lease_expires_at,
                           finished_at,failure_code FROM agent.job_attempts WHERE job_id=%s ORDER BY attempt_no""", (job,))
    output = None
    if result["status"] == "succeeded":
        output = one(db, "SELECT validated_output,saved_property_showcase_id FROM agent.job_results WHERE job_id=%s", (job,))
    error = result["failure_code"]
    return dict(result) | {"attempt_count": len(attempts), "attempts": [dict(row) for row in attempts],
                           "validated_output": output["validated_output"] if output else None,
                           "saved_property_showcase_id": output["saved_property_showcase_id"] if output else None,
                           "error_code": error, "error_message": failure_message(error)}


def accept(db, settings, actor, command, *, expected_showcase_id=None):
    inspection_id = select_inspection(db, settings, actor, command) if command.job_kind == "generate_showcase" else None
    inserted = one(db, """INSERT INTO agent.jobs
        (id,job_kind,listing_id,input_revision_id,requested_by_account_id,request_action_id,
         request_fingerprint,execution_scope,input_snapshot,expected_showcase_id,source_inspection_job_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (requested_by_account_id,request_action_id) DO NOTHING RETURNING id""",
        (uuid4(), command.job_kind, command.listing_id, command.listing_revision_id, actor,
         command.request_action_id, command.fingerprint, settings.execution_scope, Jsonb(command.input_snapshot),
         expected_showcase_id, inspection_id))
    if inserted:
        job = inserted["id"]
        db.exec_driver_sql("INSERT INTO agent.dispatches (id,job_id,dispatch_no) VALUES (%s,%s,1)", (uuid4(), job))
    else:
        original = one(db, "SELECT id,request_fingerprint FROM agent.jobs WHERE requested_by_account_id=%s AND request_action_id=%s",
                       (actor, command.request_action_id))
        if original["request_fingerprint"] != command.fingerprint:
            raise HTTPException(409, "Action already used with different job parameters")
        job = original["id"]
    return status(db, job, actor)
