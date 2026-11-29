"""Bounded Anthropic tool-output transport for interactive workflows."""

from dataclasses import dataclass
from json import loads
from time import monotonic
from typing import Any

import httpx2 as httpx


class ModelUnavailable(Exception):
    pass


@dataclass(frozen=True)
class ToolOutput:
    data: dict[str, Any]
    model_id: str
    provider_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class AnthropicModel:
    def __init__(self, api_key: str, model_id: str, *, transport=None):
        self._api_key = api_key
        self.model_id = model_id
        self._transport = transport

    def tool_output(self, *, system, text, name, schema) -> ToolOutput:
        started = monotonic()
        try:
            with httpx.Client(timeout=httpx.Timeout(8, connect=3), transport=self._transport) as client:
                with client.stream("POST", "https://api.anthropic.com/v1/messages", headers={
                    "x-api-key": self._api_key, "anthropic-version": "2023-06-01",
                }, json={
                    "model": self.model_id, "max_tokens": 1200, "system": system,
                    "thinking": {"type": "disabled"},
                    "messages": [{"role": "user", "content": text}],
                    "tools": [{"name": name, "input_schema": schema}],
                    "tool_choice": {"type": "tool", "name": name, "disable_parallel_tool_use": True},
                }) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 65536 or monotonic() - started > 8:
                            raise ModelUnavailable
            payload = loads(body)
            blocks = [item for item in payload["content"] if item["type"] == "tool_use"]
            if payload["stop_reason"] != "tool_use" or len(blocks) != 1 or blocks[0]["name"] != name:
                raise ModelUnavailable
            data = blocks[0]["input"]
            if not isinstance(data, dict):
                raise ModelUnavailable
            usage = payload.get("usage", {})
            counts = [usage.get(key) for key in ("input_tokens", "output_tokens")]
            if not all(type(count) is int and 0 <= count <= 2147483647 for count in counts):
                counts = [None, None]
            return ToolOutput(data, self.model_id, round((monotonic() - started) * 1000), *counts)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            raise ModelUnavailable from None
