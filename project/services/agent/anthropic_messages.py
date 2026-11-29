"""Bounded direct Claude Messages API calls for interactive and worker workflows."""

import asyncio
import json
import os
from dataclasses import dataclass, field
from time import monotonic
from typing import Annotated

import httpx2 as httpx
from pydantic import BaseModel, Field, StrictInt, ValidationError

from .executors import PermanentFailure, RunMetrics, TransientFailure
from .http_body import InvalidBody, read_body


MESSAGES_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-haiku-5-5"
MAX_REQUEST_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 128 * 1024
TokenCount = Annotated[StrictInt, Field(ge=0, le=2_147_483_647)]


class Usage(BaseModel):
    input_tokens: TokenCount
    output_tokens: TokenCount


class Message(BaseModel):
    model: Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9._:-]+$")]
    usage: Usage
    stop_reason: str
    content: list[dict]


@dataclass(frozen=True)
class StructuredReply:
    text: str = field(repr=False)
    metrics: RunMetrics


@dataclass(frozen=True)
class ToolReply:
    data: dict = field(repr=False)
    metrics: RunMetrics


def _structured_schema(node):
    """Strip JSON Schema bounds Anthropic structured outputs reject; callers validate locally."""
    if isinstance(node, list):
        return [_structured_schema(item) for item in node]
    if isinstance(node, dict):
        kind = node.get("type")
        drop = ({"maxItems"} if kind == "array" else
                {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"} if kind in ("integer", "number") else set())
        return {key: _structured_schema(value) for key, value in node.items() if key not in drop}
    return node


class AnthropicMessages:
    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, *, transport=None):
        if not api_key or not model:
            raise PermanentFailure("anthropic_configuration_missing")
        self._api_key = api_key
        self.model = model
        self._transport = transport

    @classmethod
    def from_env(cls, model_variable="ESTATEFLOW_INSPECTION_MODEL_ID"):
        return cls(os.getenv("ANTHROPIC_API_KEY", ""), os.getenv(model_variable, DEFAULT_MODEL))

    async def structured(self, system: str, content: list[dict], schema: dict, checkpoint) -> StructuredReply:
        message, metrics = await self._message({
            "model": self.model,
            "max_tokens": 4096,
            "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"format": {"type": "json_schema", "schema": _structured_schema(schema)}},
        }, checkpoint, deadline=45)
        text = [block.get("text") for block in message.content if block.get("type") == "text"]
        if message.stop_reason != "end_turn" or len(text) != 1 or not isinstance(text[0], str):
            raise PermanentFailure("invalid_anthropic_output", metrics=metrics)
        return StructuredReply(text[0], metrics)

    async def tool(self, *, system: str, text: str, name: str, schema: dict) -> ToolReply:
        message, metrics = await self._message({
            "model": self.model,
            "max_tokens": 1200,
            "system": system,
            "thinking": {"type": "disabled"},
            "messages": [{"role": "user", "content": text}],
            "tools": [{"name": name, "input_schema": schema}],
            "tool_choice": {"type": "tool", "name": name, "disable_parallel_tool_use": True},
        }, lambda: None, deadline=8)
        blocks = [block for block in message.content if block.get("type") == "tool_use"]
        if (message.stop_reason != "tool_use" or len(blocks) != 1 or blocks[0].get("name") != name
                or not isinstance(blocks[0].get("input"), dict)):
            raise PermanentFailure("invalid_anthropic_output", metrics=metrics)
        return ToolReply(blocks[0]["input"], metrics)

    async def _message(self, request: dict, checkpoint, *, deadline: int) -> tuple[Message, RunMetrics]:
        payload = json.dumps(request, separators=(",", ":")).encode()
        if len(payload) > MAX_REQUEST_BYTES:
            raise PermanentFailure("anthropic_request_too_large")
        headers = {"x-api-key": self._api_key, "anthropic-version": "2026-10-21",
                   "Content-Type": "application/json", "Accept-Encoding": "identity"}
        checkpoint()
        started = monotonic()
        try:
            async with (asyncio.timeout(deadline),
                        httpx.AsyncClient(timeout=min(40, deadline), follow_redirects=False, trust_env=False,
                                          transport=self._transport) as client,
                        client.stream("POST", MESSAGES_URL, content=payload, headers=headers) as response):
                if response.status_code in (408, 429) or response.status_code >= 500:
                    raise TransientFailure("anthropic_unavailable")
                if response.status_code != 200:
                    raise PermanentFailure("anthropic_request_rejected")
                body = await read_body(response, MAX_RESPONSE_BYTES, checkpoint)
        except (httpx.HTTPError, TimeoutError):
            raise TransientFailure("anthropic_unavailable") from None
        except InvalidBody:
            raise PermanentFailure("invalid_anthropic_response") from None

        try:
            message = Message.model_validate_json(body)
        except ValidationError:
            raise PermanentFailure("invalid_anthropic_response") from None
        metrics = RunMetrics(message.model, message.usage.input_tokens, message.usage.output_tokens,
                             int((monotonic() - started) * 1000))
        return message, metrics
