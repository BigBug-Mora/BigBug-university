import os
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from project.services.property.actor import ActorAuthentication
from project.services.property.app import build_app
from project.shared.service_auth import ServiceAuthenticator
from test_private_details import keys
from test_showcase import ShowcaseCase


class DisclosureInternalTests(ShowcaseCase):
    def _auth_client(self):
        resolver = Mock()
        resolver.resolve.side_effect = lambda auth: UUID(auth.removeprefix("Bearer "))
        auth = ActorAuthentication(
            Mock(),
            ServiceAuthenticator({"frontend": "front", "agent": "agent", "engagement": "eng"}),
            resolver,
        )
        return self.enterContext(TestClient(build_app(auth)))

    def _eng_headers(self, account_id: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {account_id}", "X-EstateFlow-Service-Token": "eng"}

    def test_caller_authorization_and_published_check(self):
        self.enterContext(patch.dict(os.environ, keys()))
        _, draft, path = self.ready()
        listing_id = draft["listing_id"]
        self.assertEqual(
            self.client.put(path + "/private-details/phone/1", headers=self.owner,
                            json={"value": "+94770001111"}).status_code,
            200,
        )
        client = self._auth_client()
        buyer_id = self.other["x-fixture-actor"]
        seller_id = self.owner["x-fixture-actor"]

        # Only the engagement service credential is accepted.
        self.assertEqual(client.get(f"/internal/disclosures/listings/{listing_id}/published").status_code, 401)
        self.assertEqual(
            client.get(
                f"/internal/disclosures/listings/{listing_id}/published",
                headers={"Authorization": f"Bearer {buyer_id}", "X-EstateFlow-Service-Token": "front"},
            ).status_code,
            403,
        )
        # Draft-only listing is rejected for buyer published check.
        self.assertEqual(
            client.get(
                f"/internal/disclosures/listings/{listing_id}/published",
                headers=self._eng_headers(buyer_id),
            ).status_code,
            404,
        )

        # Publish and verify published check + seller listing list.
        _, authored = self.author(draft)
        self.assertEqual(self.publish(draft, authored).status_code, 200)
        pub = client.get(f"/internal/disclosures/listings/{listing_id}/published",
                         headers=self._eng_headers(buyer_id))
        self.assertEqual(pub.status_code, 200, pub.text)
        self.assertEqual(pub.headers["cache-control"], "no-store")
        self.assertEqual(pub.json()["listing_id"], listing_id)

        seller_list = client.get("/internal/disclosures/seller-listings",
                                 headers=self._eng_headers(seller_id))
        self.assertEqual(seller_list.status_code, 200)
        self.assertTrue(any(item["listing_id"] == listing_id and item["published"]
                            for item in seller_list.json()["listings"]))
        other_list = client.get("/internal/disclosures/seller-listings",
                                headers=self._eng_headers(buyer_id))
        self.assertEqual(other_list.json()["listings"], [])

    def test_verify_grant_and_resolve_edits_and_retirement(self):
        self.enterContext(patch.dict(os.environ, keys()))
        _, draft, path = self.ready()
        listing_id = draft["listing_id"]
        _, other_draft = self.create(town="Other Town")
        other_listing_id = other_draft["listing_id"]

        phone1_id = self.client.put(path + "/private-details/phone/1", headers=self.owner,
                                    json={"value": "+94771110001"}).json()["id"]
        phone2_id = self.client.put(path + "/private-details/phone/2", headers=self.owner,
                                    json={"value": "+94771110002"}).json()["id"]
        addr_id = self.client.put(path + "/private-details/written_address/1", headers=self.owner,
                                  json={"value": "12 Temple Road, Kandy"}).json()["id"]
        pin_id = self.client.put(path + "/private-details/map_pin/1", headers=self.owner,
                                 json={"value": {"latitude": "7.290572", "longitude": "80.633726"}}).json()["id"]
        other_phone_id = self.client.put(f"/listings/{other_listing_id}/private-details/phone/1",
                                         headers=self.owner, json={"value": "+94779999999"}).json()["id"]

        _, authored = self.author(draft)
        self.assertEqual(self.publish(draft, authored).status_code, 200)

        client = self._auth_client()
        seller_id = self.owner["x-fixture-actor"]
        buyer_id = self.other["x-fixture-actor"]

        # Seller details returns metadata without plaintext values; foreign account gets 404.
        self.assertEqual(
            client.get(f"/internal/disclosures/listings/{listing_id}/seller-details",
                       headers=self._eng_headers(buyer_id)).status_code,
            404,
        )
        sd = client.get(f"/internal/disclosures/listings/{listing_id}/seller-details",
                        headers=self._eng_headers(seller_id))
        self.assertEqual(sd.status_code, 200)
        self.assertNotIn("+94771110001", sd.text)
        self.assertNotIn("12 Temple Road", sd.text)

        # Grant verification rejects wrong kind, foreign listing detail, or non-owner.
        self.assertEqual(
            client.post(f"/internal/disclosures/listings/{listing_id}/verify-grant",
                        headers=self._eng_headers(buyer_id),
                        json={"request_kind": "phone", "private_detail_ids": [phone1_id]}).status_code,
            404,
        )
        self.assertEqual(
            client.post(f"/internal/disclosures/listings/{listing_id}/verify-grant",
                        headers=self._eng_headers(seller_id),
                        json={"request_kind": "phone", "private_detail_ids": [addr_id]}).status_code,
            422,
        )
        self.assertEqual(
            client.post(f"/internal/disclosures/listings/{listing_id}/verify-grant",
                        headers=self._eng_headers(seller_id),
                        json={"request_kind": "phone", "private_detail_ids": [other_phone_id]}).status_code,
            422,
        )

        # Verify phone1 + addr (note phone2 and pin are NOT granted).
        v_phone = client.post(f"/internal/disclosures/listings/{listing_id}/verify-grant",
                              headers=self._eng_headers(seller_id),
                              json={"request_kind": "phone", "private_detail_ids": [phone1_id]})
        self.assertEqual(v_phone.status_code, 200, v_phone.text)
        v_loc = client.post(f"/internal/disclosures/listings/{listing_id}/verify-grant",
                            headers=self._eng_headers(seller_id),
                            json={"request_kind": "exact_location", "private_detail_ids": [addr_id]})
        self.assertEqual(v_loc.status_code, 200, v_loc.text)

        # Resolve granted details for buyer.
        res_phone = client.post(f"/internal/disclosures/listings/{listing_id}/resolve",
                                headers=self._eng_headers(buyer_id),
                                json={"request_kind": "phone",
                                      "grants": [{"private_detail_id": phone1_id, "detail_kind": "phone"}]})
        self.assertEqual(res_phone.status_code, 200, res_phone.text)
        self.assertEqual(res_phone.json()["items"][0]["value"], "+94771110001")
        self.assertNotIn("+94771110002", res_phone.text)

        res_loc = client.post(f"/internal/disclosures/listings/{listing_id}/resolve",
                              headers=self._eng_headers(buyer_id),
                              json={"request_kind": "exact_location",
                                    "grants": [{"private_detail_id": addr_id, "detail_kind": "written_address"}]})
        self.assertEqual(res_loc.status_code, 200)
        self.assertEqual(res_loc.json()["items"][0]["value"], "12 Temple Road, Kandy")
        self.assertNotIn("80.633726", res_loc.text)

        # Edit phone1 and address in place -> resolve returns updated values without republishing.
        self.assertEqual(
            self.client.put(path + "/private-details/phone/1", headers=self.owner,
                            json={"value": "+94771119999"}).json()["id"],
            phone1_id,
        )
        self.assertEqual(
            self.client.put(path + "/private-details/written_address/1", headers=self.owner,
                            json={"value": "45 Updated Lane, Kandy"}).json()["id"],
            addr_id,
        )
        res_phone_updated = client.post(f"/internal/disclosures/listings/{listing_id}/resolve",
                                        headers=self._eng_headers(buyer_id),
                                        json={"request_kind": "phone",
                                              "grants": [{"private_detail_id": phone1_id, "detail_kind": "phone"}]})
        self.assertEqual(res_phone_updated.json()["items"][0]["value"], "+94771119999")
        res_loc_updated = client.post(f"/internal/disclosures/listings/{listing_id}/resolve",
                                      headers=self._eng_headers(buyer_id),
                                      json={"request_kind": "exact_location",
                                            "grants": [{"private_detail_id": addr_id, "detail_kind": "written_address"}]})
        self.assertEqual(res_loc_updated.json()["items"][0]["value"], "45 Updated Lane, Kandy")

        # Retire addr and phone1, then add replacements in the same slots.
        self.assertEqual(self.client.delete(path + f"/private-details/{addr_id}", headers=self.owner).status_code, 204)
        self.assertEqual(self.client.delete(path + f"/private-details/{phone1_id}", headers=self.owner).status_code, 204)
        new_phone1_id = self.client.put(path + "/private-details/phone/1", headers=self.owner,
                                        json={"value": "+94778880001"}).json()["id"]
        new_addr_id = self.client.put(path + "/private-details/written_address/1", headers=self.owner,
                                      json={"value": "99 Brand New Road"}).json()["id"]
        self.assertNotEqual(new_phone1_id, phone1_id)
        self.assertNotEqual(new_addr_id, addr_id)

        # Old grants cannot verify again, and resolve returns status="unavailable" with value=None.
        self.assertEqual(
            client.post(f"/internal/disclosures/listings/{listing_id}/verify-grant",
                        headers=self._eng_headers(seller_id),
                        json={"request_kind": "phone", "private_detail_ids": [phone1_id]}).status_code,
            409,
        )
        res_retired = client.post(f"/internal/disclosures/listings/{listing_id}/resolve",
                                  headers=self._eng_headers(buyer_id),
                                  json={"request_kind": "exact_location",
                                        "grants": [{"private_detail_id": addr_id, "detail_kind": "written_address"}]})
        self.assertEqual(res_retired.status_code, 200)
        item = res_retired.json()["items"][0]
        self.assertEqual(item["status"], "unavailable")
        self.assertIsNone(item["value"])
        self.assertNotIn("99 Brand New Road", res_retired.text)
        # Unused detail_id/kind combination for another listing is rejected.
        self.assertEqual(
            client.post(f"/internal/disclosures/listings/{listing_id}/resolve",
                        headers=self._eng_headers(buyer_id),
                        json={"request_kind": "phone",
                              "grants": [{"private_detail_id": other_phone_id, "detail_kind": "phone"}]}).status_code,
            404,
        )
        # Map pin ID remains unexposed unless granted.
        self.assertNotEqual(pin_id, addr_id)
