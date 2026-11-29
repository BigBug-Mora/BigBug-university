"""Opt-in Claude verification using two fictional requests and safe telemetry."""

import asyncio
import json
from dataclasses import asdict
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from project.services.agent.anthropic_messages import AnthropicMessages
from project.services.agent.executors import ExecutionFailure
from project.services.agent.inspection_evidence import InspectionEvidence, PhotoEvidence
from project.services.agent.inspection_findings import PhotoReview, assemble_result
from project.services.agent.inspection_images import prepare_image
from project.services.agent.inspection_workflow import review_images
from project.tests.fixtures.inspection_scene import dark_entrance_png


class ReadyReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    ready: bool


def checkpoint():
    """The standalone smoke has no worker claim. The adapter bounds each request."""


def report(check, passed, *, metrics=None, code=None):
    record = {"check": check, "outcome": "passed" if passed else "failed"}
    if metrics is not None:
        record.update(asdict(metrics))
    if code is not None:
        record["code"] = code
    print(json.dumps(record), flush=True)
    return passed


async def verify(check, request, validate):
    try:
        reply = await request()
    except ExecutionFailure as error:
        return report(check, False, metrics=error.metrics, code=str(error))
    try:
        passed = validate(reply.text)
    except (ExecutionFailure, ValueError):
        passed = False
    return report(check, passed, metrics=reply.metrics, code=None if passed else "unexpected_output")


async def main():
    try:
        provider = AnthropicMessages.from_env()
    except ExecutionFailure as error:
        return report("configuration", False, code=str(error))

    photo = PhotoEvidence(uuid4(), "image/png", dark_entrance_png())
    image = prepare_image(photo)
    if image is None:
        return report("image", False, code="invalid_fictional_fixture")
    evidence = InspectionEvidence(uuid4(), uuid4(), "house", {}, (photo,))

    def validate_photo(text):
        review = PhotoReview.model_validate_json(text)
        result = assemble_result(evidence, [image], [], review)
        return "entrance" in review.photos[0].views and any(
            finding.category == "photo_quality" and finding.photo_ids == [photo.photo_id]
            and "dark" in finding.observation for finding in result.findings
        )

    text_ok = await verify("text", lambda: provider.structured(
        "Return the requested structured response.", [{"type": "text", "text": "Set ready to true."}],
        ReadyReply.model_json_schema(), checkpoint), lambda text: ReadyReply.model_validate_json(text).ready)
    image_ok = await verify("image", lambda: review_images(provider, [image], checkpoint), validate_photo)
    return text_ok and image_ok


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
