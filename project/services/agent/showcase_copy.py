"""Validate the model's evidence selections and render seller-editable copy."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .executors import PermanentFailure


PROPERTY_LABELS = {"house": "House", "apartment": "Apartment", "land": "Land"}
MEASUREMENTS = {"floor_area", "land_area", "access_road_width"}
UNITS = {"sq_m": "m²", "sq_ft": "ft²", "perch": "perch", "acre": "acres", "hectare": "hectares"}
METADATA = {"district", "town", "currency", "price_basis", "price_area_unit"}


class Feature(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    photo_id: UUID
    supporting_fact: str | None


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    headline: Literal["property_type", "property_type_and_town"]
    description_facts: list[str] = Field(max_length=8)
    highlights: list[str] = Field(max_length=8)
    gallery: list[UUID] = Field(max_length=20)
    featured: list[Feature] = Field(max_length=3)


def fact_copy(facts):
    lines = {}
    for key, fact in facts.items():
        if fact.state != "known" or fact.value is None or key in METADATA:
            continue
        label = key.replace("_", " ").capitalize()
        value = fact.value
        if key in MEASUREMENTS | {"entered_price"} and isinstance(value, str) and "." in value:
            value = value.rstrip("0").rstrip(".")
        if key == "entered_price":
            currency = facts.get("currency")
            basis = facts.get("price_basis")
            if not currency or not currency.value or not basis or not basis.value:
                continue
            value = f"{currency.value} {value}"
            if basis.value == "per_unit":
                unit = facts.get("price_area_unit")
                if not unit or not unit.value:
                    continue
                value += f" per {UNITS.get(unit.value, unit.value)}"
            label = "Asking price"
        elif isinstance(value, bool):
            value = "Yes" if value else "No"
        elif fact.unit:
            value = f"{value} {UNITS.get(fact.unit, fact.unit)}"
        elif isinstance(value, str) and key not in MEASUREMENTS:
            value = value.replace("_", " ")
        qualifier = "approximately " if fact.approximate else ""
        source = " (seller-provided)" if fact.source_kind == "seller" else ""
        lines[key] = f"{label}: {qualifier}{value}{source}"
    return lines


def compose(evidence, usable, selection, lines):
    all_ids = {photo.photo_id for photo in evidence.photos}
    featured_ids = [feature.photo_id for feature in selection.featured]
    town = evidence.facts.get("town")
    if (set(selection.gallery) != all_ids or len(selection.gallery) != len(all_ids)
            or set(featured_ids) - usable or len(set(featured_ids)) != len(featured_ids)
            or (usable and selection.gallery[0] not in usable)
            or (selection.headline == "property_type_and_town"
                and (town is None or town.state != "known" or not town.value))):
        raise PermanentFailure("invalid_showcase_output")
    for keys in (selection.description_facts, selection.highlights):
        if len(set(keys)) != len(keys) or set(keys) - lines.keys():
            raise PermanentFailure("invalid_showcase_output")
    label = PROPERTY_LABELS[evidence.property_type]
    headline = f"{label} in {town.value}" if selection.headline == "property_type_and_town" else label
    position = {photo: i for i, photo in enumerate(selection.gallery, start=1)}
    featured = []
    for feature in selection.featured:
        key = feature.supporting_fact
        if key is not None and key not in lines:
            raise PermanentFailure("invalid_showcase_output")
        body = "The seller included this photo with the listing."
        if key is not None:
            body += f" {lines[key]}."
        featured.append({"photo_id": str(feature.photo_id), "title": f"Property photo {position[feature.photo_id]}",
                         "body": body})
    return {
        "headline": headline,
        "description": ". ".join([headline, *(lines[key] for key in selection.description_facts)]) + ".",
        "highlights": [lines[key] for key in selection.highlights] or [f"Property type: {label.lower()}"],
        "gallery_photos": [{"photo_id": str(photo)} for photo in selection.gallery],
        "featured_photos": featured,
    }
