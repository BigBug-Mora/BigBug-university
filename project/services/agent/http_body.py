"""Read identity-encoded HTTP bodies within an explicit memory limit."""

from collections.abc import Callable

import httpx2 as httpx


class InvalidBody(Exception):
    pass


async def read_body(response: httpx.Response, limit: int, checkpoint: Callable[[], None]) -> bytes:
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise InvalidBody
    content = bytearray()
    async for chunk in response.aiter_bytes():
        checkpoint()
        if len(content) + len(chunk) > limit:
            raise InvalidBody
        content.extend(chunk)
    checkpoint()
    return bytes(content)
