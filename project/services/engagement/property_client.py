"""Receiver-scoped, actor-authenticated HTTP client from Engagement to Property."""

from http.client import HTTPConnection, HTTPException as ClientHTTPException, HTTPSConnection
import json
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import HTTPException

NO_STORE = {"Cache-Control": "no-store"}


class PropertyClient:
    _timeout = 4
    _max_response_bytes = 256 * 1024

    def __init__(self, origin: str, service_token: str) -> None:
        url = urlsplit(origin)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            raise ValueError("Configure an HTTP or HTTPS origin for Property.")
        self._connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
        self._host = url.hostname
        self._port = url.port
        self._service_token = service_token

    def _request(self, method: str, path: str, authorization: str, body: dict | None = None) -> dict:
        headers = {
            "Authorization": authorization,
            "X-EstateFlow-Service-Token": self._service_token,
        }
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body).encode()

        connection = self._connection(self._host, self._port, timeout=self._timeout)
        try:
            connection.request(method, path, body=payload, headers=headers)
            with connection.getresponse() as response:
                raw = response.read(self._max_response_bytes + 1)
                if len(raw) > self._max_response_bytes:
                    raise HTTPException(503, "Property service unavailable", headers=NO_STORE)
                parsed = json.loads(raw) if raw else None
                if response.status == 200 and isinstance(parsed, dict):
                    return parsed
                detail = parsed.get("detail") if isinstance(parsed, dict) and isinstance(parsed.get("detail"), str) else None
                if response.status == 401:
                    raise HTTPException(401, "Unauthorized", headers=NO_STORE)
                if response.status == 403:
                    raise HTTPException(403, "Forbidden", headers=NO_STORE)
                if response.status == 404:
                    raise HTTPException(404, detail or "Listing unavailable", headers=NO_STORE)
                if response.status == 409:
                    raise HTTPException(409, detail or "Conflict", headers=NO_STORE)
                if response.status == 422:
                    raise HTTPException(422, detail or "Invalid disclosure selection.", headers=NO_STORE)
                raise HTTPException(503, "Property service unavailable", headers=NO_STORE)
        except HTTPException:
            raise
        except (OSError, ClientHTTPException, ValueError, RecursionError):
            raise HTTPException(503, "Property service unavailable", headers=NO_STORE) from None
        finally:
            connection.close()

    def published_summary(self, authorization: str, listing_id: UUID) -> dict:
        return self._request("GET", f"/internal/disclosures/listings/{listing_id}/published", authorization)

    def seller_listings(self, authorization: str) -> list[dict]:
        result = self._request("GET", "/internal/disclosures/seller-listings", authorization)
        listings = result.get("listings")
        if not isinstance(listings, list):
            raise HTTPException(503, "Property service unavailable", headers=NO_STORE)
        return listings

    def seller_details(self, authorization: str, listing_id: UUID) -> dict:
        return self._request("GET", f"/internal/disclosures/listings/{listing_id}/seller-details", authorization)

    def verify_grant(self, authorization: str, listing_id: UUID, request_kind: str,
                     private_detail_ids: list[UUID]) -> list[dict]:
        result = self._request(
            "POST",
            f"/internal/disclosures/listings/{listing_id}/verify-grant",
            authorization,
            {
                "request_kind": request_kind,
                "private_detail_ids": [str(item) for item in private_detail_ids],
            },
        )
        details = result.get("details")
        if not isinstance(details, list):
            raise HTTPException(503, "Property service unavailable", headers=NO_STORE)
        return details

    def resolve_grants(self, authorization: str, listing_id: UUID, request_kind: str,
                       grants: list[dict]) -> dict:
        return self._request(
            "POST",
            f"/internal/disclosures/listings/{listing_id}/resolve",
            authorization,
            {
                "request_kind": request_kind,
                "grants": [
                    {
                        "private_detail_id": str(item["private_detail_id"]),
                        "detail_kind": item["detail_kind"],
                    }
                    for item in grants
                ],
            },
        )
