"""Prepare a Phase 16 case in the disposable EstateFlow stack."""

import argparse
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx2 as httpx
from PIL import Image, ImageDraw

from project.tests.fixtures.inspection_scene import dark_entrance_png
from .fixture_identity import access_token
from .identity_acceptance import TEST_SETTINGS
from .workflow_evaluation import load_fixture


PROPERTY = "http://127.0.0.1:8000"
PHOTO_HOST = "127.0.0.1:47122"


def apartment_photo(distractor=False):
    with Image.new("RGB", (768, 512), "#dfd5c4" if distractor else "#dce3df") as image, BytesIO() as output:
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 344, 768, 512), fill="#65676a" if distractor else "#987e66")
        draw.rectangle((116, 48, 368, 276), fill="#f1f2e5", outline="#667c84", width=8)
        draw.line((242, 50, 242, 274), fill="#667c84", width=5)
        draw.rectangle((423, 266, 659, 385), fill="#934e50" if distractor else "#4b7169")
        image.save(output, format="PNG")
        return output.getvalue()


def case_photo(property_type, *, distractor=False):
    if property_type == "house":
        return dark_entrance_png()
    if property_type == "apartment":
        return apartment_photo(distractor)
    return None


def checked(response):
    if response.status_code != 200:
        raise RuntimeError(f"Fixture operation returned HTTP {response.status_code}.")
    return response.json()


def property_headers(client, actor):
    return {
        "Authorization": "Bearer " + access_token(client, actor),
        "X-EstateFlow-Service-Token": TEST_SETTINGS["ESTATEFLOW_FRONTEND_TO_PROPERTY_TOKEN"],
    }


def attach_photo(client, path, headers, content):
    transfer = checked(client.post(path + "/photos/uploads", headers=headers, json={
        "upload_action_id": str(uuid4()), "filename": "evaluation-scene.png",
        "content_type": "image/png", "size_bytes": len(content),
    }))
    url = transfer["upload_url"]
    if urlsplit(url).scheme != "http" or urlsplit(url).netloc != PHOTO_HOST:
        raise RuntimeError("Photo destination is outside the local object-store fixture.")
    response = client.put(url, content=content, headers=transfer["required_headers"])
    if response.status_code != 200:
        raise RuntimeError(f"Fixture photo upload returned HTTP {response.status_code}.")
    photo_id = transfer["photo"]["id"]
    checked(client.post(f"{path}/photos/{photo_id}/verify", headers=headers))
    return photo_id


def seed_published(client, draft, headers, *, distractor=False):
    listing = checked(client.post(PROPERTY + "/listings", headers=headers, json={
        "create_action_id": str(uuid4()), "draft": draft,
    }))
    listing_id = listing["listing_id"]
    path = f"{PROPERTY}/listings/{listing_id}"
    checked(client.put(path + "/private-details/phone/1",
                       headers=headers, json={"value": "+12025550101"}))
    if draft["property_type"] == "apartment" and not distractor:
        checked(client.put(path + "/private-details/phone/2",
                           headers=headers, json={"value": "+12025550102"}))
    photo = case_photo(draft["property_type"], distractor=distractor)
    gallery = []
    if photo is not None:
        photo_id = attach_photo(client, path, headers, photo)
        gallery = [{"photo_id": photo_id}]
        listing = checked(client.post(path + "/revisions", headers=headers, json={
            "edit_action_id": str(uuid4()), "parent_revision_id": listing["revision"]["id"],
            "draft": draft | {"photo_ids": [photo_id]},
        }))
    revision_id = listing["revision"]["id"]
    showcase = checked(client.post(path + "/showcases", headers=headers, json={
        "action_id": str(uuid4()), "source_revision_id": revision_id,
        "headline": f"{draft['property_type'].capitalize()} in {draft['town']}",
        "description": "Fictional listing prepared for the workflow evaluation.",
        "highlights": [f"Located in {draft['town']}"],
        "gallery_photos": gallery,
    }))
    checked(client.post(path + "/publish", headers=headers, json={
        "action_id": str(uuid4()), "listing_revision_id": revision_id, "showcase_id": showcase["id"],
    }))
    return listing_id


def seed_case(client, fixture, case_id):
    property_type = case_id.split("-")[0]
    town = f"Evaluation {property_type.capitalize()} {uuid4().hex[:8]}"
    draft = fixture["drafts"][property_type] | {
        "property_type": property_type, "district": "Evaluation District", "town": town, "currency": "LKR",
    }
    seller = property_headers(client, "seller")
    setup = {"case": case_id, "draft": draft, "target_listing": None, "distractor_listing": None}
    if property_type == "apartment":
        setup["distractor_listing"] = seed_published(
            client, draft | {"town": f"{town} West", "floor_area": "980"}, seller, distractor=True,
        )
    if fixture["cases"][case_id]["workflow"] == "missing_information_resolution":
        target = seed_published(client, draft, seller)
        setup["target_listing"] = target
        buyer = property_headers(client, "buyer")
        checked(client.get(f"{PROPERTY}/published-listings/{target}", headers=buyer))
    return setup


def main():
    fixture = load_fixture()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=fixture["cases"])
    parser.add_argument("--photo-out", type=Path, help="Save the generated input PNG for a preparation case.")
    args = parser.parse_args()
    photo = None
    if args.photo_out:
        if fixture["cases"][args.case]["workflow"] == "listing_preparation":
            photo = case_photo(args.case.split("-")[0])
        if photo is None:
            parser.error("Only the house and apartment preparation cases have input photos.")
    try:
        with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
            setup = seed_case(client, fixture, args.case)
        if photo is not None:
            args.photo_out.write_bytes(photo)
    except httpx.HTTPError:
        parser.error("The local fixture stack could not be reached.")
    except OSError as error:
        parser.error(str(error))
    except RuntimeError as error:
        parser.error(str(error))
    print(json.dumps(setup, indent=2))


if __name__ == "__main__":
    main()
