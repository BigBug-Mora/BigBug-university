"""Run the real Inspector worker with a local Claude HTTP transport fixture."""

import json
from base64 import b64decode
from io import BytesIO
from uuid import UUID

import httpx2 as httpx
from PIL import Image, ImageStat

from project.services.agent import inspection_workflow
from project.services.agent.anthropic_messages import AnthropicMessages, MESSAGES_URL
from project.services.agent.config import Settings
from project.services.agent.inspection_findings import PhotoReview
from project.services.agent.worker import create_celery


def respond(request):
    body = json.loads(request.content)
    if str(request.url) != MESSAGES_URL or request.method != "POST":
        return httpx.Response(400)
    blocks = body["messages"][0]["content"]
    if (len(blocks) != 2 or body["output_config"]["format"]["schema"] != PhotoReview.model_json_schema()
            or blocks[1]["source"]["media_type"] != "image/jpeg"):
        return httpx.Response(400)
    photo_id = str(UUID(blocks[0]["text"]))
    with Image.open(BytesIO(b64decode(blocks[1]["source"]["data"]))) as photo:
        lightness = ImageStat.Stat(photo.convert("L")).mean[0]
        if photo.size != (768, 512) or not 15 < lightness < 65:
            return httpx.Response(400)
    return httpx.Response(200, json={
        "model": "fixture-claude", "usage": {"input_tokens": 25, "output_tokens": 12},
        "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps({"photos": [
            {"photo_id": photo_id, "views": ["entrance"], "quality": ["dark"], "coverage_uncertain": False},
        ]})}],
    })


if __name__ == "__main__":
    settings = Settings.from_env()
    if settings.execution_scope != "ci-inspection" or settings.executor != "inspection":
        raise SystemExit("The inspection fixture requires the disposable inspection scope")
    fixture = AnthropicMessages("fixture-only", transport=httpx.MockTransport(respond))
    inspection_workflow.configured_provider = lambda: fixture
    create_celery(settings).worker_main(["worker", "--concurrency=1", "--loglevel=WARNING",
                                         "--without-gossip", "--without-mingle"])
