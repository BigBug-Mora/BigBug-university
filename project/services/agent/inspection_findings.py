"""Validate visual classifications and turn revision evidence into advisory findings."""

from collections import defaultdict
from hashlib import sha256
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .executors import PermanentFailure


View = Literal["entrance", "access_road", "plot", "kitchen", "bathroom", "exterior", "parking", "living_area"]
Quality = Literal["dark", "blurred"]
Category = Literal["missing_fact", "uncertain_fact", "missing_photo", "unavailable_photo", "photo_quality",
                   "duplicate_photo", "missing_view", "uncertain_view_coverage", "access_observation"]

RECOMMENDED_FACTS = {
    "house": ("bedroom_count", "bathroom_count", "floor_area"),
    "apartment": ("bedroom_count", "bathroom_count", "floor_area", "apartment_floor_no"),
    "land": ("land_area",),
}
SUGGESTED_VIEWS: dict[str, tuple[View, ...]] = {
    "house": ("entrance", "exterior", "kitchen", "bathroom"),
    "apartment": ("entrance", "living_area", "kitchen", "bathroom"),
    "land": ("entrance", "access_road", "plot"),
}


class PhotoAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    photo_id: UUID
    views: list[View]
    quality: list[Quality]
    coverage_uncertain: bool


class PhotoReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    photos: list[PhotoAssessment]


class Finding(BaseModel):
    category: Category
    photo_ids: list[UUID] = Field(default_factory=list)
    field_key: str | None = None
    observation: str
    uncertainty: str
    suggested_action: str


class InspectionResult(BaseModel):
    schema_version: Literal[1] = 1
    input_revision_id: UUID
    reviewed_photo_ids: list[UUID]
    unavailable_photo_ids: list[UUID]
    findings: list[Finding]


def fact_findings(property_type, facts):
    findings = []
    for field in ("vehicle_access", "access_road_width", *RECOMMENDED_FACTS[property_type]):
        fact = facts.get(field)
        if fact is None or fact.state == "known":
            continue
        title = field.replace("_", " ").capitalize()
        disputed = fact.state == "disputed"
        findings.append(Finding(
            category="uncertain_fact" if disputed else "missing_fact", field_key=field,
            observation=f"{title} is {'disputed' if disputed else 'unknown'} in this revision.",
            uncertainty="The correct value needs seller confirmation.",
            suggested_action=f"Confirm and add {title.lower()} if you can verify it.",
        ))
    return findings


def image_findings(property_type, facts, images, unavailable, review):
    reviewed_ids = [image.photo_id for image in images]
    by_id = {assessment.photo_id: assessment for assessment in review.photos}
    if len(by_id) != len(review.photos) or set(by_id) != set(reviewed_ids):
        raise PermanentFailure("invalid_inspection_photo_references")

    findings = []
    duplicates = defaultdict(list)
    views = set()
    uncertain = []
    for image in images:
        photo_id = image.photo_id
        assessment = by_id[photo_id]
        duplicates[sha256(image.jpeg).digest()].append(photo_id)
        if len(set(assessment.views)) != len(assessment.views) or len(set(assessment.quality)) != len(assessment.quality):
            raise PermanentFailure("invalid_inspection_photo_assessment")
        views.update(assessment.views)
        if assessment.coverage_uncertain:
            uncertain.append(photo_id)
        for issue in assessment.quality:
            findings.append(Finding(category="photo_quality", photo_ids=[photo_id],
                observation=f"The photo appears {issue}.", uncertainty="This is a visual assessment.",
                suggested_action="Consider replacing it with a clear, well-lit photo from the same angle."))
        if "access_road" in assessment.views:
            findings.append(Finding(category="access_observation", photo_ids=[photo_id],
                observation="An access road appears in the photo.",
                uncertainty="Its width and access rights need separate evidence.",
                suggested_action="Confirm the road width and verify any access rights separately."))

    for photo_ids in duplicates.values():
        if len(photo_ids) > 1:
            findings.append(Finding(category="duplicate_photo", photo_ids=photo_ids,
                observation="These photos match after image normalization.",
                uncertainty="The match concerns the submitted images.",
                suggested_action="Keep one copy and consider adding a different view."))

    suggested = SUGGESTED_VIEWS[property_type]
    vehicle_access = facts.get("vehicle_access")
    parking = facts.get("parking_spaces")
    if property_type == "house" and (
        (vehicle_access and vehicle_access.state == "known" and vehicle_access.value is True)
        or (parking and parking.state == "known" and type(parking.value) is int and parking.value > 0)
    ):
        suggested += ("parking",)
    missing = [view.replace("_", " ") for view in suggested if view not in views]
    if missing and (unavailable or uncertain):
        findings.append(Finding(category="uncertain_view_coverage", photo_ids=[*unavailable, *uncertain],
            observation=f"View coverage could not be confirmed for {', '.join(missing)}.",
            uncertainty="An unavailable or unclear photo may show these views.",
            suggested_action="Replace or clarify the affected photos, then rerun the inspection."))
    elif missing:
        for view in missing:
            findings.append(Finding(category="missing_view", photo_ids=reviewed_ids,
                observation=f"No {view} view was identified.",
                uncertainty="Based on the photos reviewed in this revision.",
                suggested_action=f"Consider adding a clear photo that shows the {view}."))
    return findings


def assemble_result(evidence, images, unavailable, review):
    findings = fact_findings(evidence.property_type, evidence.facts)
    if not evidence.photos:
        findings.append(Finding(category="missing_photo", observation="This revision has no attached photos.",
            uncertainty="Photo review needs at least one attached image.",
            suggested_action="Start by adding clear photos of "
                             + ", ".join(view.replace("_", " ") for view in SUGGESTED_VIEWS[evidence.property_type]) + "."))
    for photo_id in unavailable:
        findings.append(Finding(category="unavailable_photo", photo_ids=[photo_id],
            observation="The attached photo could not be reviewed.",
            uncertainty="The photo contents could not be assessed.",
            suggested_action="Try uploading another copy of this photo."))
    if evidence.photos:
        findings.extend(image_findings(evidence.property_type, evidence.facts, images, unavailable, review))
    return InspectionResult(input_revision_id=evidence.input_revision_id,
                            reviewed_photo_ids=[image.photo_id for image in images],
                            unavailable_photo_ids=unavailable, findings=findings)
