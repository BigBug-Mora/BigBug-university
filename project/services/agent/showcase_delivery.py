"""Deliver the immutable checkpoint to Property using the persisted job identity."""

import asyncio
import os
from typing import Literal
from uuid import UUID

import httpx2 as httpx
from pydantic import BaseModel, ValidationError, model_validator

from project.shared.service_auth import SERVICE_TOKEN_HEADER
from project.shared.showcase_context import SHOWCASE_ACCOUNT_HEADER, SHOWCASE_RESULT_PATH

from .executors import PermanentFailure, TransientFailure
from .http_body import InvalidBody, read_body
from .inspection_evidence import service_origin


class Receipt(BaseModel):
    status: Literal["saved", "superseded"]
    showcase_id: UUID | None

    @model_validator(mode="after")
    def consistent(self):
        if (self.status == "saved") != (self.showcase_id is not None):
            raise ValueError("Invalid showcase receipt")
        return self


def deliver(claim, output, checkpoint):
    return asyncio.run(deliver_async(claim, output, checkpoint))


async def deliver_async(claim, output, checkpoint):
    job = claim.job
    try:
        origin = service_origin(os.environ["ESTATEFLOW_PROPERTY_BASE_URL"])
        token = os.environ["ESTATEFLOW_SHOWCASE_WORKER_TO_PROPERTY_TOKEN"]
    except (KeyError, ValueError):
        raise TransientFailure("showcase_delivery_unavailable") from None
    path = SHOWCASE_RESULT_PATH.format(listing_id=job["listing_id"], revision_id=job["input_revision_id"],
                                       job_id=job["id"])
    pointer = job["expected_showcase_id"]
    params = {"expected_showcase_id": str(pointer)} if pointer is not None else None
    headers = {SERVICE_TOKEN_HEADER: token, SHOWCASE_ACCOUNT_HEADER: str(job["requested_by_account_id"]),
               "Accept-Encoding": "identity"}
    checkpoint()
    try:
        async with (asyncio.timeout(10),
                    httpx.AsyncClient(timeout=7, follow_redirects=False, trust_env=False) as client,
                    client.stream("POST", origin.copy_with(path=path), params=params, headers=headers,
                                  json=output["draft"]) as response):
            if response.status_code == 422:
                raise PermanentFailure("invalid_showcase_output")
            if response.status_code != 200:
                raise TransientFailure("showcase_delivery_unavailable")
            return Receipt.model_validate_json(await read_body(response, 1024, checkpoint)).showcase_id
    except (httpx.HTTPError, ValidationError, InvalidBody, TimeoutError):
        raise TransientFailure("showcase_delivery_unavailable") from None
