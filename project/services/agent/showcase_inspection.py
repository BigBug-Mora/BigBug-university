"""Select and read only compatible Inspector findings."""

from pydantic import ValidationError

from .db import one, rows, transaction
from .inspection_findings import InspectionResult


INSPECTIONS = """SELECT j.id,r.validated_output FROM agent.jobs j
    JOIN agent.job_results r ON r.job_id=j.id
    WHERE j.job_kind='inspect_listing' AND j.status='succeeded' AND j.requested_by_account_id=%s
      AND j.execution_scope=%s AND j.listing_id=%s AND j.input_revision_id=%s
      AND r.validated_output->'schema_version'='1'::jsonb"""


def compatible(row, revision):
    if row is None:
        return None
    try:
        result = InspectionResult.model_validate(row["validated_output"])
    except ValidationError:
        return None
    return result if result.input_revision_id == revision else None


def select_inspection(db, settings, actor, command):
    candidates = rows(db, INSPECTIONS + " ORDER BY j.finished_at DESC,j.id DESC LIMIT 20",
                      (actor, settings.execution_scope, command.listing_id, command.listing_revision_id))
    return next((row["id"] for row in candidates if compatible(row, command.listing_revision_id)), None)


def read_inspection(settings, claim):
    job = claim.job
    if job["source_inspection_job_id"] is None:
        return None
    with transaction(settings) as db:
        result = one(db, INSPECTIONS + " AND j.id=%s",
                     (job["requested_by_account_id"], settings.execution_scope, job["listing_id"],
                      job["input_revision_id"], job["source_inspection_job_id"]))
    return compatible(result, job["input_revision_id"])
