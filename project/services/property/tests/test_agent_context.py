from uuid import uuid4
from unittest.mock import Mock
from fastapi.testclient import TestClient
from project.services.property.app import build_app
from project.services.property.actor import ActorAuthentication
from project.shared.service_auth import ServiceAuthenticator
from test_drafts import StoreCase


class AgentContextTests(StoreCase):
    def test_internal_reader_requires_agent_credential_and_frontend_routes_stay_scoped(self):
        _, draft = self.create()
        resolver = Mock()
        from uuid import UUID
        resolver.resolve.return_value = UUID(self.owner["x-fixture-actor"])
        auth = ActorAuthentication(Mock(), ServiceAuthenticator({"frontend": "front", "agent": "agent"}), resolver)
        with TestClient(build_app(auth)) as client:
            path = f"/internal/listings/{draft['listing_id']}/revisions/{draft['revision']['id']}"
            headers = {"Authorization": "Bearer fixture", "X-EstateFlow-Service-Token": "agent"}
            self.assertEqual(client.get(path, headers=headers).status_code, 200)
            self.assertEqual(client.get(path, headers=headers | {"X-EstateFlow-Service-Token": "front"}).status_code, 403)
            self.assertEqual(client.get("/listings/" + draft["listing_id"], headers=headers).status_code, 403)
            result = client.get("/published-listings", headers=headers)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.headers["cache-control"], "no-store")
            self.assertEqual(client.get("/published-listings", headers={"X-EstateFlow-Service-Token": "agent"}).status_code, 401)
            self.assertEqual(client.get("/published-listings/" + draft["listing_id"], headers=headers).status_code, 403)

    def test_revision_owner_and_listing_binding(self):
        _, draft = self.create()
        path = f"/internal/listings/{draft['listing_id']}/revisions/{draft['revision']['id']}"
        result = self.client.get(path, headers=self.owner)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertEqual(set(result.json()), {"listing_id", "listing_revision_id"})
        self.assertEqual(self.client.get(path, headers=self.other).status_code, 404)
        self.assertEqual(self.client.get(path).status_code, 401)
        missing = path.rsplit("/", 1)[0] + "/" + str(uuid4())
        self.assertEqual(self.client.get(missing, headers=self.owner).status_code, 404)
