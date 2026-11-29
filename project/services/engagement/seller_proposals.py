"""Keep review and confirmation state beside the originating seller turn."""

from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from project.shared.seller_proposals import Proposal


def from_row(row, listing):
    if row is None:
        return None
    return Proposal(listing_id=listing, **row)


def create(db, listing, conversation, turn, command):
    row = db.execute("""
        INSERT INTO engagement.seller_proposals (id, conversation_id, turn_id, base_revision_id, changes)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, turn_id, base_revision_id, changes, status, applied_revision_id
    """, (uuid4(), conversation, turn, command.base_revision_id,
          Jsonb([change.model_dump(mode="json") for change in command.changes]))).fetchone()
    return from_row(row, listing)


def get(db, listing, conversation, proposal, *, lock=False):
    row = db.execute("""
        SELECT id, turn_id, base_revision_id, changes, status, applied_revision_id
        FROM engagement.seller_proposals WHERE id=%s AND conversation_id=%s
    """ + (" FOR UPDATE" if lock else ""), (proposal, conversation)).fetchone()
    if row is None:
        raise HTTPException(404, "Proposal unavailable")
    return from_row(row, listing)


def save_status(db, conversation, proposal, status, revision=None):
    db.execute("""
        UPDATE engagement.seller_proposals SET status=%s, applied_revision_id=%s
        WHERE id=%s AND conversation_id=%s
    """, (status, revision, proposal.id, conversation))
    return proposal.model_copy(update={"status": status, "applied_revision_id": revision})


def decide(db, listing, conversation, proposal_id, decision):
    proposal = get(db, listing, conversation, proposal_id, lock=True)
    if decision == "confirm":
        if proposal.status == "rejected":
            raise HTTPException(409, "Proposal was rejected")
        if proposal.status != "pending":
            return proposal
        return save_status(db, conversation, proposal, "applying")
    if proposal.status == "rejected":
        return proposal
    if proposal.status != "pending":
        raise HTTPException(409, "Proposal decision is already in progress or final")
    return save_status(db, conversation, proposal, "rejected")


def finalize(db, listing, conversation, proposal_id, command):
    proposal = get(db, listing, conversation, proposal_id, lock=True)
    if proposal.status == command.status and proposal.applied_revision_id == command.applied_revision_id:
        return proposal
    if proposal.status != "applying":
        raise HTTPException(409, "Proposal decision is not current")
    return save_status(db, conversation, proposal, command.status, command.applied_revision_id)
