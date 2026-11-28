"""Workflow registration boundary; delivery and state transitions stay outside handlers."""
import json
from collections.abc import Callable


class TransientFailure(Exception):
    pass


class PermanentFailure(Exception):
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
    output = handler(claim, checkpoint)
    try:
        if not isinstance(output, dict) or len(json.dumps(output, allow_nan=False).encode()) > 65536:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise PermanentFailure("invalid_output") from None
    return output


def _deterministic(claim, checkpoint):
    from .deterministic import run
    return run(claim, checkpoint)


for _kind in ("inspect_listing", "generate_showcase"):
    register("deterministic", _kind, _deterministic)
