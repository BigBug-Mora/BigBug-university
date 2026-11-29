from decimal import Decimal
from unittest.mock import Mock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from project.services.property.actor import ActorAuthentication
from project.services.property.app import build_app
from project.shared.chat_evidence import BUYER_EVIDENCE_PATH, BuyerListingEvidence
from project.shared.service_auth import ServiceAuthenticator
from test_showcase import ShowcaseCase


class BuyerEvidenceTests(ShowcaseCase):
    def _publish_listing(self, **changes):
        _, draft, path = self.ready(**changes)
        self.assertEqual(
            self.client.put(path + "/private-details/written_address/1", headers=self.owner,
                            json={"value": "99 Secret Lane, Kandy"}).status_code,
            200,
        )
        _, authored = self.author(draft)
        published = self.publish(draft, authored)
        self.assertEqual(published.status_code, 200, published.text)
        return draft, path, authored, published.json()

    def test_requires_agent_credential_and_rejects_draft(self):
        _, draft = self.create(town="Draft Town", district="Draft District")
        resolver = Mock()
        resolver.resolve.return_value = UUID(self.other["x-fixture-actor"])
        auth = ActorAuthentication(Mock(), ServiceAuthenticator({"frontend": "front", "agent": "agent"}), resolver)
        path = BUYER_EVIDENCE_PATH.format(listing_id=draft["listing_id"])
        with TestClient(build_app(auth)) as client:
            self.assertEqual(client.get(path).status_code, 401)
            self.assertEqual(client.get(path, headers={"Authorization": "Bearer b",
                                                       "X-EstateFlow-Service-Token": "front"}).status_code, 403)
            self.assertEqual(client.get(path, headers={"Authorization": "Bearer b",
                                                       "X-EstateFlow-Service-Token": "agent"}).status_code, 404)

    def test_projects_approved_pointers_fallback_states_and_excludes_private_details(self):
        first_draft, first_path, _, _ = self._publish_listing(
            town="Kandy",
            district="Kandy",
            bedroom_count=0,
            parking_spaces=2,
            covered_parking_spaces=0,
            vehicle_access=False,
            land_area="15.5",
            land_area_unit="perch",
            land_area_approximate=True,
            access_road_width={"number_value": "15", "unit": "ft", "approximate": False, "qualifier": "Front gate"},
            access_road_width_approved_for_public=True,
        )
        second_draft, _, _, _ = self._publish_listing(
            property_type="land",
            town="Galle",
            district="Galle",
            bedroom_count=None,
            bathroom_count=None,
            vehicle_access=True,
            access_road_width={"number_value": "20", "unit": "ft"},
            access_road_width_approved_for_public=True,
        )

        # Save a newer private draft edit (13 ft, 3 bedrooms) without publishing.
        newer_rev = self.edit(first_path, first_draft, {
            "property_type": "house", "town": "Kandy", "district": "Kandy",
            "price_basis": "total", "entered_price": "100000", "currency": "LKR",
            "land_area": "15.5", "land_area_unit": "perch", "land_area_approximate": True,
            "bedroom_count": 3, "bathroom_count": 0,
            "parking_spaces": 2, "covered_parking_spaces": 2,
            "access_road_width": {"number_value": "13", "unit": "ft"},
            "access_road_width_approved_for_public": False,
        })

        # Simulate independently shared chat pointers (14 ft road width + covered_parking_spaces=2 from newer_rev).
        shared_version = uuid4()
        self.db.execute(
            """INSERT INTO property.fact_versions
               (id, listing_id, fact_key, version_no, value_kind, evidence_state,
                number_value, source_kind, unit, approximate, qualifier)
               VALUES (%s, %s, 'access_road_width', 99, 'number', 'known', 14, 'seller', 'ft', true, 'Shared chat note')""",
            (shared_version, first_draft["listing_id"]),
        )
        self.db.execute(
            """UPDATE property.buyer_visible_facts
               SET fact_version_id=%s, field_revision_id=NULL
               WHERE listing_id=%s AND fact_key='access_road_width'""",
            (shared_version, first_draft["listing_id"]),
        )
        self.db.execute(
            """INSERT INTO property.buyer_visible_facts (listing_id, fact_key, field_revision_id)
               VALUES (%s, 'covered_parking_spaces', %s)
               ON CONFLICT (listing_id, fact_key)
               DO UPDATE SET field_revision_id=EXCLUDED.field_revision_id, fact_version_id=NULL""",
            (first_draft["listing_id"], newer_rev["revision"]["id"]),
        )

        # Public page still sees the original published 15 ft and 0 covered parking.
        public = self.client.get("/published-listings/" + first_draft["listing_id"], headers=self.other)
        self.assertEqual(public.status_code, 200)
        self.assertEqual(public.json()["covered_parking_spaces"], 0)
        self.assertEqual(Decimal(public.json()["facts"][0]["number_value"]), Decimal("15"))

        # Buyer evidence sees shared chat values (14 ft, covered_parking_spaces=2) and published fallback (bedroom_count=0).
        response = self.client.get(BUYER_EVIDENCE_PATH.format(listing_id=first_draft["listing_id"]), headers=self.other)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        evidence = BuyerListingEvidence.model_validate(response.json())
        self.assertEqual(evidence.published_revision_id, UUID(first_draft["revision"]["id"]))
        self.assertEqual((evidence.district, evidence.town), ("Kandy", "Kandy"))
        self.assertEqual(evidence.facts["bedroom_count"].value, 0)
        self.assertIs(type(evidence.facts["bedroom_count"].value), int)
        self.assertIs(evidence.facts["vehicle_access"].value, False)
        self.assertEqual(evidence.facts["covered_parking_spaces"].value, 2)
        self.assertIs(evidence.facts["land_area"].approximate, True)
        road = evidence.facts["access_road_width"]
        self.assertEqual((road.state, Decimal(road.value), road.unit, road.approximate, road.qualifier),
                         ("known", Decimal("14"), "ft", True, "Shared chat note"))
        self.assertEqual(evidence.facts["has_mains_water"].state, "unknown")
        self.assertIsNone(evidence.facts["has_mains_water"].value)
        self.assertNotIn("+15550101111", response.text)
        self.assertNotIn("99 Secret Lane", response.text)
        self.assertNotIn("A considered home", response.text)

        # Disputed versioned fact stays explicit and has no value; second listing stays isolated.
        disputed_version = uuid4()
        self.db.execute(
            """INSERT INTO property.fact_versions
               (id, listing_id, fact_key, version_no, value_kind, evidence_state, source_kind)
               VALUES (%s, %s, 'access_road_width', 99, 'number', 'disputed', 'seller')""",
            (disputed_version, second_draft["listing_id"]),
        )
        self.db.execute(
            """UPDATE property.buyer_visible_facts SET fact_version_id=%s
               WHERE listing_id=%s AND fact_key='access_road_width'""",
            (disputed_version, second_draft["listing_id"]),
        )
        second_resp = self.client.get(BUYER_EVIDENCE_PATH.format(listing_id=second_draft["listing_id"]), headers=self.other)
        self.assertEqual(second_resp.status_code, 200)
        second_ev = BuyerListingEvidence.model_validate(second_resp.json())
        self.assertEqual(second_ev.town, "Galle")
        self.assertEqual(second_ev.facts["access_road_width"].state, "disputed")
        self.assertIsNone(second_ev.facts["access_road_width"].value)
        self.assertNotIn("bedroom_count", second_ev.facts)
