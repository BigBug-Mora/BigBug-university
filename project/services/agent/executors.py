"""Workflow registration boundary; delivery and state transitions stay outside handlers."""
import json
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class RunMetrics:
    model_id: str
    input_tokens: int
    output_tokens: int
    provider_ms: int


@dataclass(frozen=True)
class ExecutionOutcome:
    output: dict
    metrics: RunMetrics | None = None
    deliver_showcase: bool = False


class ExecutionFailure(Exception):
    def __init__(self, code, *, metrics=None):
        super().__init__(code)
        self.metrics = metrics


class TransientFailure(ExecutionFailure):
    pass


class PermanentFailure(ExecutionFailure):
    pass


REGISTRY: dict[tuple[str, str], Callable] = {}


def register(name, kind, handler):
    key = (name, kind)
    if key in REGISTRY:
        raise ValueError("Executor already registered")
    REGISTRY[key] = handler


def execute(settings, claim, checkpoint):
    handler = REGISTRY.get((settings.executor, claim.job["job_kind"]))
    if handler is None:
        raise PermanentFailure("executor_unavailable")
    result = handler(settings, claim, checkpoint)
    outcome = result if isinstance(result, ExecutionOutcome) else ExecutionOutcome(result)
    try:
        if not isinstance(outcome.output, dict) or len(json.dumps(outcome.output, allow_nan=False).encode()) > 65536:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise PermanentFailure("invalid_output", metrics=outcome.metrics) from None
    return outcome


def _deterministic(_settings, claim, checkpoint):
    from .deterministic import run
    return run(claim, checkpoint)


for _kind in ("inspect_listing", "generate_showcase"):
    register("deterministic", _kind, _deterministic)


def _inspect(settings, claim, checkpoint):
    from .inspection_workflow import run
    return run(settings, claim, checkpoint)


register("inspection", "inspect_listing", _inspect)
register("showcase", "inspect_listing", _inspect)


def _showcase(settings, claim, checkpoint):
    from .showcase_workflow import run
    outcome = run(settings, claim, checkpoint)
    return ExecutionOutcome(outcome.output, outcome.metrics, deliver_showcase=True)


register("showcase", "generate_showcase", _showcase)
