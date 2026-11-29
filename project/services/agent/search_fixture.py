"""Predictable interpretation for the disposable stack's fictional search fixture."""

import re

from .anthropic_messages import ToolReply
from .executors import RunMetrics


def interpret_fixture(query: str) -> ToolReply:
    match = re.fullmatch(
        r"Find properties in (Search [a-f0-9]{8} 100%_!) under LKR 5,100,000 with vehicle access required; preferably land\.",
        query,
    )
    if match:
        data = {
            "requirements": {"town": match[1], "max_price": "5100000", "currency": "LKR",
                             "vehicle_access": "required"},
            "preferences": [{"property_type": "land"}],
        }
    else:
        data = {"clarification": "unsupported_criteria"}
    return ToolReply(data, RunMetrics("fixture", 1, 1, 0))
