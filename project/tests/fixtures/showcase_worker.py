"""Run the showcase worker with a deterministic provider and a delivery interruption."""

import json
import os
from uuid import UUID

import httpx2 as httpx
from inspection_worker_fixture import respond as inspect_photo

from project.services.agent import inspection_workflow, showcase_delivery, showcase_workflow
from project.services.agent.anthropic_messages import AnthropicMessages
from project.services.agent.config import Settings
from project.services.agent.executors import TransientFailure
from project.services.agent.worker import create_celery


def respond(request):
    blocks = json.loads(request.content)["messages"][0]["content"]
    evidence = json.loads(blocks[0]["text"])
    town = evidence["town"]
    photos = [photo["id"] for photo in evidence["photos"]]
    usable = [photo["id"] for photo in evidence["photos"] if photo["usable"]]
    selected = ["land_area"] if "land_area" in evidence["facts"] else []
    features = [{"photo_id": photo, "supporting_fact": selected[0] if selected else None} for photo in usable[:1]]
    output = {"headline": "property_type_and_town", "description_facts": selected,
              "highlights": selected, "gallery": photos, "featured": features}
    if town == "Invented claim":
        output["highlights"] = ["access_road_width"]
    if town == "Foreign media":
        output["gallery"] = [str(UUID(int=1))]
    if town == "Duplicate features":
        output["featured"] = features * 2
    return httpx.Response(200, json={
        "model": "fixture-showcase", "usage": {"input_tokens": 42, "output_tokens": 12},
        "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(output)}],
    })


deliver = showcase_delivery.deliver


def interrupt_after_commit(claim, output, checkpoint):
    saved = deliver(claim, output, checkpoint)
    if output["draft"]["headline"].endswith("Recovery town") and claim.attempt["attempt_no"] <= 3:
        if claim.attempt["attempt_no"] == 1:
            os._exit(91)
        raise TransientFailure("showcase_delivery_unavailable")
    return saved


if __name__ == "__main__":
    settings = Settings.from_env()
    if settings.execution_scope != "ci-showcase" or settings.executor != "showcase":
        raise SystemExit("The showcase fixture requires the disposable showcase scope")
    fixture = AnthropicMessages("fixture-only", transport=httpx.MockTransport(respond))
    showcase_workflow.configured_provider = lambda: fixture
    inspection = AnthropicMessages("fixture-only", transport=httpx.MockTransport(inspect_photo))
    inspection_workflow.configured_provider = lambda: inspection
    showcase_delivery.deliver = interrupt_after_commit
    create_celery(settings).worker_main(["worker", "--concurrency=1", "--loglevel=WARNING",
                                         "--without-gossip", "--without-mingle"])
