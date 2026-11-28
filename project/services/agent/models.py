import hashlib
import json
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class SubmitJob(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    request_action_id: UUID
    listing_id: UUID
    listing_revision_id: UUID
    job_kind: Literal["inspect_listing", "generate_showcase"]
    input_snapshot: dict[str, JsonValue] = Field(default_factory=dict)

    def canonical(self):
        return json.dumps(self.model_dump(mode="json", exclude={"request_action_id"}),
                          sort_keys=True, separators=(",", ":"), allow_nan=False)

    @model_validator(mode="after")
    def bounded_input(self):
        try:
            if len(self.canonical().encode()) > 16384:
                raise ValueError("Job input is too large")
        except (RecursionError, OverflowError):
            raise ValueError("Job input is too complex") from None
        return self

    @property
    def fingerprint(self):
        return hashlib.sha256(self.canonical().encode()).hexdigest()
