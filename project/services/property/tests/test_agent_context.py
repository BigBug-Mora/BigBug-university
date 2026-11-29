from decimal import Decimal
from uuid import UUID, uuid4
from unittest.mock import Mock
from fastapi.testclient import TestClient
from project.services.property.app import build_app
from project.services.property.actor import ActorAuthentication
from project.shared.service_auth import ServiceAuthenticator
from project.shared.inspection_context import INSPECTION_ACCOUNT_HEADER, INSPECTION_CONTEXT_PATH
from test_drafts import StoreCase


class AgentContextTests(StoreCase):
    def test_internal_reader_requires_agent_credential_and_frontend_routes_stay_scoped(self):
        _, draft = self.create()
        resolver = Mock()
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
        self.assertIsNone(self.client.get(path, headers=self.owner, params={"include_showcase": True})
                          .json()["expected_showcase_id"])
        self.assertEqual(self.client.get(path, headers=self.other).status_code, 404)
        self.assertEqual(self.client.get(path).status_code, 401)
        missing = path.rsplit("/", 1)[0] + "/" + str(uuid4())
        self.assertEqual(self.client.get(missing, headers=self.owner).status_code, 404)

    def test_inspection_context_is_worker_only_and_projects_saved_evidence(self):
        _, draft = self.create(property_type="apartment", apartment_floor_no=0, vehicle_access=False,
                               town="Omitted town", entered_price="1500000", price_basis="total", currency="LKR",
                               access_road_width={"number_value": "3.50", "unit": "m", "approximate": True,
                                                  "qualifier": "Unapproved seller note"})
        _, other_listing = self.create()
        resolver = Mock()
        auth = ActorAuthentication(Mock(), ServiceAuthenticator({"frontend": "front", "agent": "agent",
                                                                  "inspection-worker": "worker"}), resolver)
        listing_id = draft["listing_id"]
        revision_id = draft["revision"]["id"]
        path = INSPECTION_CONTEXT_PATH.format(listing_id=listing_id, revision_id=revision_id)
        headers = {"X-EstateFlow-Service-Token": "worker", INSPECTION_ACCOUNT_HEADER: self.owner["x-fixture-actor"]}
        with TestClient(build_app(auth)) as client:
            self.assertEqual(client.get(path).status_code, 401)
            for caller in ("front", "agent"):
                self.assertEqual(client.get(path, headers=headers | {"X-EstateFlow-Service-Token": caller}).status_code, 403)
            self.assertEqual(client.get(path, headers=headers | {INSPECTION_ACCOUNT_HEADER: self.other["x-fixture-actor"]}).status_code, 404)
            self.assertEqual(client.get(path, headers={"X-EstateFlow-Service-Token": "worker"}).status_code, 422)
            wrong_path = INSPECTION_CONTEXT_PATH.format(listing_id=listing_id, revision_id=other_listing["revision"]["id"])
            self.assertEqual(client.get(wrong_path, headers=headers).status_code, 404)
            self.assertEqual(client.get(path.removesuffix("/inspection-context"), headers=headers).status_code, 403)
            self.assertEqual(client.get(f"/listings/{listing_id}", headers=headers).status_code, 403)

            response = client.get(path, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        result = response.json()
        self.assertEqual(result["input_revision_id"], revision_id)
        self.assertEqual(result["photos"], [])
        facts = result["facts"]
        self.assertIs(type(facts["apartment_floor_no"]["value"]), int)
        self.assertEqual(facts["apartment_floor_no"]["value"], 0)
        self.assertIs(facts["vehicle_access"]["value"], False)
        self.assertEqual(facts["bedroom_count"]["state"], "unknown")
        self.assertIsNone(facts["bedroom_count"]["value"])
        width = facts["access_road_width"]
        self.assertEqual(Decimal(width["value"]), Decimal("3.50"))
        self.assertEqual({key: width[key] for key in ("state", "source_kind", "unit", "approximate")},
                         {"state": "known", "source_kind": "seller", "unit": "m", "approximate": True})
        self.assertTrue({"land_area", "house_storey_count", "entered_price", "town"}.isdisjoint(facts))
        self.assertNotIn("Unapproved seller note", response.text)
        resolver.resolve.assert_not_called()
