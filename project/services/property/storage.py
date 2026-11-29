"""Scoped S3 transfers. Configuration and SDK errors never reach clients or logs."""

import os
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException


class MissingObject(Exception):
    pass


class Storage:
    def __init__(self, bucket, region, endpoint, public_endpoint, upload_ttl, read_ttl):
        self.bucket, self.upload_ttl, self.read_ttl = bucket, upload_ttl, read_ttl
        config = Config(signature_version="s3v4", s3={"addressing_style": "path"},
                        connect_timeout=3, read_timeout=5,
                        retries={"total_max_attempts": 2, "mode": "standard"})
        session = boto3.Session(region_name=region)
        self.client = session.client("s3", endpoint_url=endpoint or None, config=config)
        self.signer = (session.client("s3", endpoint_url=public_endpoint, config=config)
                       if public_endpoint and public_endpoint != endpoint else self.client)

    def upload(self, photo):
        # A previously issued URL must never replace bytes already verified or published.
        headers = {"Content-Type": photo["content_type"], "If-None-Match": "*"}
        url = self._call(lambda: self.signer.generate_presigned_url(
            "put_object", Params={"Bucket": self.bucket, "Key": photo["object_key"],
                                  "ContentType": photo["content_type"], "IfNoneMatch": "*"},
            ExpiresIn=self.upload_ttl))
        return {"upload_url": url, "required_headers": headers, "expires_in": self.upload_ttl}

    def read(self, photo, *, internal=False):
        params = {"Bucket": self.bucket, "Key": photo["object_key"]}
        if photo["object_version"]:
            params["VersionId"] = photo["object_version"]
        signer = self.client if internal else self.signer
        return self._call(lambda: signer.generate_presigned_url(
            "get_object", Params=params, ExpiresIn=self.read_ttl))

    def inspect(self, key):
        head = self._call(lambda: self.client.head_object(Bucket=self.bucket, Key=key))
        params = {"Bucket": self.bucket, "Key": key, "Range": "bytes=0-31",
                  "IfMatch": head["ETag"]}
        if head.get("VersionId"):
            params["VersionId"] = head["VersionId"]
        response = self._call(lambda: self.client.get_object(**params))
        try:
            header = self._call(lambda: response["Body"].read(32))
        finally:
            response["Body"].close()
        return head, header

    @staticmethod
    def _call(operation):
        try:
            return operation()
        except ClientError as error:
            # Adapter boundary: HEAD uses generic 404 rather than a modeled exception.
            if error.response["Error"]["Code"] in ("404", "NoSuchKey", "NoSuchVersion", "NotFound"):
                raise MissingObject from None
            raise HTTPException(503, "Photo storage unavailable") from None
        except BotoCoreError:
            raise HTTPException(503, "Photo storage unavailable") from None


@lru_cache(maxsize=4)
def _storage(*settings):
    try:
        return Storage(*settings)
    except BotoCoreError:
        raise HTTPException(503, "Photo storage unavailable") from None


def get_storage():
    bucket, region = (os.getenv("ESTATEFLOW_S3_" + name) for name in ("BUCKET", "REGION"))
    try:
        ttls = [int(os.getenv("ESTATEFLOW_S3_" + name + "_TTL", "300"))
                for name in ("UPLOAD", "READ")]
        if not bucket or not region or any(not 1 <= ttl <= 900 for ttl in ttls):
            raise ValueError
    except ValueError:
        raise HTTPException(503, "Photo storage unavailable") from None
    return _storage(bucket, region, os.getenv("ESTATEFLOW_S3_ENDPOINT_URL"),
                    os.getenv("ESTATEFLOW_S3_PUBLIC_ENDPOINT_URL"), *ttls)
