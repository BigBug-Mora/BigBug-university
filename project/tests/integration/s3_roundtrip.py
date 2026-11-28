"""Deliberate live S3 acceptance; never imported or invoked by the CI runner.

Run: python -m project.tests.integration.s3_roundtrip
Uses estateflow-dev, Mumbai S3, a fictional actor and disposable local PostgreSQL.
Prints only operation outcomes, never credentials, locators or signed URLs.
"""

import base64
from contextlib import closing
import hashlib
import os
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from fastapi.testclient import TestClient

from project.services.property.actor import Actor
from project.services.property.app import build_app
from project.tests.integration import identity_acceptance as harness

BUCKET = "estateflow-dev-photos-bigbug-mumbai"
REGION = "ap-south-1"
ORIGIN = "http://localhost:3000"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jZusAAAAASUVORK5CYII=")


class LocalSeller:
    def require(self, request, _callers):
        if not request.headers.get("x-roundtrip-seller"):
            raise HTTPException(401)
        return Actor(UUID(request.headers["x-roundtrip-seller"]))


def checked(response):
    if response.status_code != 200:
        raise RuntimeError(f"Property check failed with HTTP {response.status_code}")
    return response.json()


def roundtrip(s3):
    object_key = None
    try:
        with TestClient(build_app(LocalSeller())) as client:
            headers = {"x-roundtrip-seller": str(uuid4())}
            created = checked(client.post("/listings", headers=headers, json={
                "create_action_id": str(uuid4()), "draft": {"property_type": "house"}}))
            listing = created["listing_id"]
            path = "/listings/" + listing + "/photos"
            upload = checked(client.post(path + "/uploads", headers=headers, json={
                "upload_action_id": str(uuid4()), "filename": "roundtrip.png",
                "content_type": "image/png", "size_bytes": len(PNG)}))
            photo = upload["photo"]["id"]
            # Deterministic scope matches Property's generated key; keep it out of output.
            planned_key = f"listings/{listing}/photos/{photo}.png"
            try:
                with urlopen(Request(upload["upload_url"], method="OPTIONS", headers={
                    "Origin": ORIGIN, "Access-Control-Request-Method": "PUT",
                    "Access-Control-Request-Headers": "content-type,if-none-match"}), timeout=15) as response:
                    allowed_headers = {value.strip().lower() for value in response.headers.get("Access-Control-Allow-Headers", "").split(",")}
                    if (response.headers.get("Access-Control-Allow-Origin") != ORIGIN
                            or "PUT" not in response.headers.get("Access-Control-Allow-Methods", "")
                            or not ({"content-type", "if-none-match"} <= allowed_headers or "*" in allowed_headers)):
                        raise RuntimeError("Bucket CORS does not allow the localhost PUT origin")
            except HTTPError as error:
                raise RuntimeError(f"Bucket CORS preflight blocked (HTTP {error.code}); owner must allow localhost PUT and content-type, if-none-match headers") from None
            print("PASS: real S3 CORS preflight for localhost PUT")
            object_key = planned_key
            with urlopen(Request(upload["upload_url"], data=PNG, headers=upload["required_headers"], method="PUT"), timeout=15) as response:
                if response.status != 200:
                    raise RuntimeError("S3 upload failed")
            verified = checked(client.post(path + f"/{photo}/verify", headers=headers))
            if verified["upload_status"] != "verified":
                raise RuntimeError("Property did not verify the image")
            print("PASS: Property initiation, presigned PUT, S3 HEAD and ETag/version-pinned Range verification")
            inventory = checked(client.get(path, headers=headers))
            with urlopen(inventory[0]["url"], timeout=15) as response:
                downloaded = response.read()
            if hashlib.sha256(downloaded).digest() != hashlib.sha256(PNG).digest():
                raise RuntimeError("Downloaded bytes differ")
            print(f"PASS: presigned GET SHA-256 matches ({len(PNG)} bytes)")
    finally:
        if object_key:
            try:
                head = s3.head_object(Bucket=BUCKET, Key=object_key)
            except ClientError as error:
                if error.response["Error"]["Code"] not in ("404", "NoSuchKey", "NotFound"):
                    raise
            else:
                params = {"Bucket": BUCKET, "Key": object_key}
                if head.get("VersionId"):
                    params["VersionId"] = head["VersionId"]
                s3.delete_object(**params)
                try:
                    s3.head_object(Bucket=BUCKET, Key=object_key)
                except ClientError as error:
                    if error.response["Error"]["Code"] not in ("404", "NoSuchKey", "NotFound"):
                        raise
                else:
                    raise RuntimeError("Test object still exists after cleanup")
                print("PASS: test object/version deleted; subsequent HEAD confirms absent")


def main():
    os.environ.update(AWS_PROFILE="estateflow-dev", ESTATEFLOW_S3_BUCKET=BUCKET,
                      ESTATEFLOW_S3_REGION=REGION,
                      ESTATEFLOW_PROPERTY_DATABASE_URL=harness.TEST_SETTINGS["ESTATEFLOW_TEST_PROPERTY_DATABASE_URL"])
    for key in ("ESTATEFLOW_S3_ENDPOINT_URL", "ESTATEFLOW_S3_PUBLIC_ENDPOINT_URL"):
        os.environ.pop(key, None)
    try:
        with closing(boto3.Session(profile_name="estateflow-dev", region_name=REGION).client("s3")) as s3:
            try:
                harness.run(*harness.COMPOSE, "up", "-d", "--wait", "db")
                harness.run(sys.executable, "-m", "alembic", "-c", "project/alembic.ini", "upgrade", "head")
                harness.psql("postgres", script="provision-property-runtime.sql")
                harness.psql("postgres", "-c", "ALTER ROLE estateflow_property PASSWORD 'disposable-property'")
                harness.psql("estateflow_migrator", script="grant-property-runtime.sql")
                roundtrip(s3)
            finally:
                harness.run(*harness.COMPOSE, "down", "--timeout", "5", timeout=30)
    except ClientError as error:
        print("BLOCKED: AWS operation", error.operation_name, "returned", error.response["Error"]["Code"])
        return 1
    except HTTPError as error:
        print("BLOCKED: S3 HTTP operation returned", error.code)
        return 1
    except (BotoCoreError, RuntimeError, OSError) as error:
        # SDK messages can contain credentials/locators; report the class only.
        print("BLOCKED:", str(error) if isinstance(error, RuntimeError) else type(error).__name__)
        return 1
    print("PASS: separate live S3 round trip completed using estateflow-dev in ap-south-1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
