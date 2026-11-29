"""Exercise the inspection reader inside the disposable worker image."""

from hashlib import sha256
from sys import argv

from project.services.agent.config import Settings
from project.services.agent.executors import register
from project.services.agent.inspection_evidence import InspectionReader
from project.services.agent.worker import run_job


def summarize_evidence(_settings, claim, checkpoint):
    evidence = InspectionReader.from_env().load(claim, checkpoint)
    return {
        "revision_id": str(evidence.input_revision_id),
        "facts": {key: fact.model_dump() for key, fact in evidence.facts.items()},
        "photos": [{"id": str(photo.photo_id),
                    "sha256": sha256(photo.content).hexdigest() if photo.content is not None else None}
                   for photo in evidence.photos],
    }


if __name__ == "__main__":
    register("inspection-fixture", "inspect_listing", summarize_evidence)
    settings = Settings.from_env().model_copy(update={"executor": "inspection-fixture"})
    if run_job(settings, {"job_id": argv[1], "execution_scope": settings.execution_scope}) != "succeeded":
        raise SystemExit("Inspection fixture did not complete")
