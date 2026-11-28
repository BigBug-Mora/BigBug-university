"""Acquire fictional OIDC fixture tokens without logging them."""
import base64
import hashlib
import re
from uuid import uuid4
from urllib.parse import urlsplit, parse_qs
from .identity_acceptance import TEST_SETTINGS


def access_token(client, identity):
    verifier = uuid4().hex + uuid4().hex
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    provider = "http://127.0.0.1:47121"
    callback = TEST_SETTINGS["AUTH_URL"] + "/api/auth/callback/cognito"
    response = client.get(provider + "/authorize", params={
        "client_id": TEST_SETTINGS["ESTATEFLOW_COGNITO_CLIENT_ID"], "redirect_uri": callback,
        "scope": "openid", "response_type": "code", "prompt": "login", "code_challenge_method": "S256",
        "code_challenge": challenge, "state": uuid4().hex, "nonce": uuid4().hex})
    match = re.search(r"finish\?id=([a-f0-9-]+)", response.text)
    if not match:
        raise RuntimeError("Fixture login unavailable")
    response = client.get(provider + "/finish", params={"id": match[1], "approve": "1", "identity": identity})
    code = parse_qs(urlsplit(response.headers["location"]).query)["code"][0]
    response = client.post(provider + "/token", auth=(TEST_SETTINGS["ESTATEFLOW_COGNITO_CLIENT_ID"],
        TEST_SETTINGS["ESTATEFLOW_COGNITO_CLIENT_SECRET"]), data={
            "code": code, "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": callback})
    if response.status_code != 200:
        raise RuntimeError("Fixture token unavailable")
    return response.json()["access_token"]
