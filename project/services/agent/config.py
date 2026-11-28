"""Validated scheduling settings shared by all three Agent processes."""
import os
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)
    execution_scope: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    database_url: str = Field(min_length=1, repr=False)
    broker_url: str = Field(default="amqp://", repr=False)
    lease_ttl_seconds: float = Field(default=60, gt=0, le=3600)
    heartbeat_interval_seconds: float = Field(default=15, gt=0)
    soft_timeout_seconds: int = Field(default=120, ge=1)
    hard_timeout_seconds: int = Field(default=150, ge=2)
    dispatcher_poll_seconds: float = Field(default=1, gt=0, le=60)
    publish_timeout_seconds: float = Field(default=2, gt=0, le=10)
    retry_base_seconds: float = Field(default=1, gt=0)
    retry_max_seconds: float = Field(default=30, gt=0, le=300)
    redispatch_seconds: float = Field(default=60, gt=0)
    executor: str = "disabled"

    @model_validator(mode="after")
    def bounds(self):
        if self.heartbeat_interval_seconds * 2 >= self.lease_ttl_seconds:
            raise ValueError("Heartbeat interval must be less than half the lease TTL")
        if self.soft_timeout_seconds >= self.hard_timeout_seconds:
            raise ValueError("Soft timeout must precede hard timeout")
        if self.retry_base_seconds > self.retry_max_seconds:
            raise ValueError("Retry base must not exceed its bound")
        if not self.broker_url.startswith(("amqp://", "amqps://")):
            raise ValueError("Configure an AMQP broker")
        return self

    @classmethod
    def from_env(cls):
        values = {key: os.environ["ESTATEFLOW_AGENT_" + key.upper()] for key in cls.model_fields
                  if "ESTATEFLOW_AGENT_" + key.upper() in os.environ}
        values["execution_scope"] = os.environ.get("ESTATEFLOW_EXECUTION_SCOPE", "")
        return cls(**values)

    @property
    def queue(self):
        return "estateflow.jobs." + self.execution_scope

    def backoff(self, failures):
        return min(self.retry_max_seconds, self.retry_base_seconds * 2 ** min(max(failures - 1, 0), 16))
