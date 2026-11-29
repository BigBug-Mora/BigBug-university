import os
import unittest
from uuid import UUID, uuid4
from fastapi.testclient import TestClient
import httpx2 as httpx
from project.shared.cognito import InvalidAccessToken
from project.shared.service_auth import ServiceAuthenticator
from project.services.agent.app import build_app
from project.services.agent.clients import Authentication, Services
from project.services.agent.config import Settings
from project.services.agent.db import transaction, one


class Verifier:
    def verify_bearer(self, authorization):
        if authorization not in ("Bearer owner", "Bearer other"):
            raise InvalidAccessToken


class AgentCase(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(execution_scope="unit-" + uuid4().hex[:12],
                                 database_url=os.environ["ESTATEFLOW_AGENT_DATABASE_URL"],
                                 retry_base_seconds=.1, retry_max_seconds=.2)
        self.owner, self.other = uuid4(), uuid4()
        self.listing, self.revision = uuid4(), uuid4()
        self.headers = {"Authorization": "Bearer owner", "X-EstateFlow-Service-Token": "fixture-frontend-agent"}
        self.other_headers = self.headers | {"Authorization": "Bearer other"}
        self.calls = []
        self.expected_showcase_id = None

        def serve(request):
            self.calls.append(request)
            if request.url.path == "/internal/accounts/resolve":
                assert request.headers["X-EstateFlow-Service-Token"] == "fixture-agent-engagement"
                return httpx.Response(200, json={"account_id": str(self.owner if request.headers["Authorization"] == "Bearer owner" else self.other)})
            assert request.headers["X-EstateFlow-Service-Token"] == "fixture-agent-property"
            path = f"/internal/listings/{self.listing}/revisions/{self.revision}"
            if request.url.path != path or request.headers["Authorization"] != "Bearer owner":
                return httpx.Response(404)
            result = {"listing_id": str(self.listing), "listing_revision_id": str(self.revision)}
            if request.url.params.get("include_showcase") == "true":
                result["expected_showcase_id"] = self.expected_showcase_id
            return httpx.Response(200, json=result)

        services = Services("http://engagement", "http://property", "fixture-agent-engagement", "fixture-agent-property", httpx.MockTransport(serve))
        authentication = Authentication(Verifier(), ServiceAuthenticator({"frontend": "fixture-frontend-agent"}), services)
        self.services, self.authentication = services, authentication
        self.client = self.enterContext(TestClient(build_app(self.settings, authentication, services)))

    def command(self, **fields):
        return {"request_action_id": str(uuid4()), "listing_id": str(self.listing),
                "listing_revision_id": str(self.revision), "job_kind": "inspect_listing", "input_snapshot": {}, **fields}

    def submit(self, command=None, headers=None):
        response = self.client.post("/jobs", json=command or self.command(), headers=self.headers if headers is None else headers)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()

    def row(self, sql, params=()):
        with transaction(self.settings) as db:
            return one(db, sql, params)

    def execute(self, sql, params=()):
        with transaction(self.settings) as db:
            db.exec_driver_sql(sql, params)
