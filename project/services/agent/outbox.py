"""Allocate dispatch sequence numbers while holding the parent job lock."""
from uuid import uuid4
from .db import one


def add_dispatch(db, job, available_at):
    return one(db, """INSERT INTO agent.dispatches (id,job_id,dispatch_no,available_at)
        SELECT %s,%s,coalesce(max(dispatch_no),0)+1,%s FROM agent.dispatches WHERE job_id=%s RETURNING id""",
        (uuid4(), job, available_at, job))
