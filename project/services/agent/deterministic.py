"""Fictional, explicitly configured execution without AWS or model calls."""
from time import monotonic, sleep
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from .executors import TransientFailure, PermanentFailure


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["succeed", "transient_then_succeed", "transient_always", "permanent_fail", "stall_ms"] = "succeed"
    fail_first_n: int = Field(default=1, ge=0, le=3)
    stall_ms: int = Field(default=0, ge=0, le=300000)


def run(claim, checkpoint):
    try:
        scenario = Scenario.model_validate(claim.job["input_snapshot"])
    except ValidationError:
        raise PermanentFailure("invalid_input") from None
    deadline = monotonic() + scenario.stall_ms / 1000
    while monotonic() < deadline:
        checkpoint()
        sleep(min(.05, max(0, deadline - monotonic())))
    checkpoint()
    if scenario.mode == "permanent_fail":
        raise PermanentFailure("deterministic_permanent")
    if scenario.mode == "transient_always" or (scenario.mode == "transient_then_succeed" and claim.attempt["attempt_no"] <= scenario.fail_first_n):
        raise TransientFailure("deterministic_transient")
    return {"job_id": str(claim.job["id"]), "attempt_no": claim.attempt["attempt_no"],
            "execution_scope": claim.job["execution_scope"], "steps": [{"name": "deterministic", "status": "completed"}]}
