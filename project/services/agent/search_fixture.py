"""Predictable interpretation for the disposable stack's fictional search fixture."""

import re

from .model_provider import ToolOutput


def interpret_fixture(query: str) -> ToolOutput:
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
    return ToolOutput(data, "fixture", 0, 1, 1)
