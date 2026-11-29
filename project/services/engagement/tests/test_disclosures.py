from datetime import datetime, timezone
import os
import unittest
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import psycopg

from project.services.engagement.accounts import AccountStore
from project.services.engagement.app import build_app
from project.services.engagement.conversations import ConversationStore
from project.services.engagement.disclosures import DisclosureStore
from project.shared.cognito import CognitoVerifier
from project.shared.service_auth import SERVICE_TOKEN_HEADER, ServiceAuthenticator
from project.tests.fixtures.identity_provider import CLIENT_ID, IdentityFixture


FRONTEND = "fixture-frontend-to-engagement"
PROPERTY = "fixture-property-to-engagement"
AGENT = "fixture-agent-to-engagement"


class FakePropertyClient:
    def __init__(self, owner_url: str, buyer_sub: str, seller_sub: str) -> None:
        self._owner_url = owner_url
        self.published_listings: set[UUID] = set()
        self.listings_by_seller: dict[str, list[dict]] = {}
        self.details_by_listing: dict[UUID, dict[UUID, dict]] = {}
        self.resolve_calls: list[tuple[UUID, str, list[dict]]] = []
        self._buyer_sub = buyer_sub
        self._seller_sub = seller_sub

    def _seller_owns(self, authorization: str, listing_id: UUID) -> bool:
        for seller_listings in self.listings_by_seller.values():
            if any(UUID(item["listing_id"]) == listing_id for item in seller_listings):
                return True
        return False

    def published_summary(self, authorization: str, listing_id: UUID) -> dict:
        if listing_id not in self.published_listings:
            raise HTTPException(404, "Listing unavailable")
        return {
            "listing_id": str(listing_id),
            "property_type": "house",
            "district": "Kandy",
            "town": "Peradeniya",
            "headline": "Fixture House",
        }

    def seller_listings(self, authorization: str) -> list[dict]:
        return self.listings_by_seller.get("seller", [])

    def seller_details(self, authorization: str, listing_id: UUID) -> dict:
        if not authorization.endswith("seller-token"):
            raise HTTPException(404, "Listing unavailable")
        if not self._seller_owns(authorization, listing_id):
            raise HTTPException(404, "Listing unavailable")
        details = list(self.details_by_listing.get(listing_id, {}).values())
        return {
            "listing": {
                "listing_id": str(listing_id),
                "property_type": "house",
                "district": "Kandy",
                "town": "Peradeniya",
                "headline": "Fixture House",
                "published": listing_id in self.published_listings,
            },
            "details": details,
        }

    def verify_grant(self, authorization: str, listing_id: UUID, request_kind: str,
                     private_detail_ids: list[UUID]) -> list[dict]:
        if not authorization.endswith("seller-token"):
            raise HTTPException(404, "Listing unavailable")
        allowed = {"phone"} if request_kind == "phone" else {"written_address", "map_pin"}
        listing_details = self.details_by_listing.get(listing_id, {})
        verified = []
        for detail_id in private_detail_ids:
            row = listing_details.get(detail_id)
            if row is None or row["detail_kind"] not in allowed:
                raise HTTPException(422, "Selected private details are unavailable for this request.")
            if row["retired_at"] is not None:
                raise HTTPException(409, "A selected private detail was removed.")
            verified.append({"id": str(detail_id), "detail_kind": row["detail_kind"], "slot_no": row["slot_no"]})
        return verified

    def resolve_grants(self, authorization: str, listing_id: UUID, request_kind: str,
                       grants: list[dict]) -> dict:
        self.resolve_calls.append((listing_id, request_kind, grants))
        listing_details = self.details_by_listing.get(listing_id, {})
        items = []
        for g in grants:
            row = listing_details.get(g["private_detail_id"])
            if row is None or row["detail_kind"] != g["detail_kind"]:
                raise HTTPException(404, "Granted detail unavailable")
            if row["retired_at"] is not None:
                items.append({
                    "private_detail_id": str(row["id"]),
                    "detail_kind": row["detail_kind"],
                    "slot_no": row["slot_no"],
                    "status": "unavailable",
                    "updated_at": row["updated_at"],
                    "retired_at": row["retired_at"],
                    "value": None,
                })
            else:
                items.append({
                    "private_detail_id": str(row["id"]),
                    "detail_kind": row["detail_kind"],
                    "slot_no": row["slot_no"],
                    "status": "active",
                    "updated_at": row["updated_at"],
                    "retired_at": None,
                    "value": row["value"],
                })
        return {"listing_id": str(listing_id), "request_kind": request_kind, "items": items}


class DisclosureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime_url = os.environ["ESTATEFLOW_TEST_ENGAGEMENT_DATABASE_URL"]
        cls.owner_url = os.environ["ESTATEFLOW_TEST_MIGRATOR_DATABASE_URL"]
        cls.identities = cls.enterClassContext(IdentityFixture())

    def setUp(self):
        self.buyer_sub = f"buyer-{uuid4()}"
        self.other_buyer_sub = f"other-buyer-{uuid4()}"
        self.seller_sub = f"seller-{uuid4()}"
        self.listing_id = uuid4()
        self.fake_property = FakePropertyClient(self.owner_url, self.buyer_sub, self.seller_sub)
        self.fake_property.published_listings.add(self.listing_id)
        self.fake_property.listings_by_seller["seller"] = [{
            "listing_id": str(self.listing_id),
            "property_type": "house",
            "district": "Kandy",
            "town": "Peradeniya",
            "headline": "Fixture House",
            "published": True,
        }]

        self.client = self.enterContext(TestClient(build_app(
            AccountStore(self.runtime_url),
            CognitoVerifier(self.identities.issuer, CLIENT_ID, allow_insecure_http=True),
            ServiceAuthenticator({"frontend": FRONTEND, "property": PROPERTY, "agent": AGENT}),
            {"frontend", "property", "agent"},
            ConversationStore(self.runtime_url),
            DisclosureStore(self.runtime_url, self.fake_property),
        )))
        self.buyer_token = self.identities.token(self.buyer_sub)
        self.other_buyer_token = self.identities.token(self.other_buyer_sub)
        self.seller_token = self.identities.token(self.seller_sub)
        self.seller_account_id = UUID(
            self.client.post("/internal/accounts/resolve", headers=self._headers(self.seller_token)).json()["account_id"]
        )
        self.buyer_account_id = UUID(
            self.client.post("/internal/accounts/resolve", headers=self._headers(self.buyer_token)).json()["account_id"]
        )
        self.other_buyer_account_id = UUID(
            self.client.post("/internal/accounts/resolve", headers=self._headers(self.other_buyer_token)).json()["account_id"]
        )
        self.addCleanup(self._cleanup)

        # Seed property.listings and property.private_details so FK on engagement.disclosure_grants is exercised cleanly.
        self.phone1_id = uuid4()
        self.phone2_id = uuid4()
        self.addr_id = uuid4()
        self.pin_id = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        with psycopg.connect(self.owner_url) as db:
            db.execute(
                "INSERT INTO property.listings (id, seller_account_id, create_action_id) VALUES (%s, %s, %s)",
                (self.listing_id, self.seller_account_id, uuid4()),
            )
            for detail_id, kind, slot in (
                (self.phone1_id, "phone", 1),
                (self.phone2_id, "phone", 2),
                (self.addr_id, "written_address", 1),
                (self.pin_id, "map_pin", 1),
            ):
                db.execute(
                    """INSERT INTO property.private_details
                       (id, listing_id, detail_kind, slot_no, encrypted_value, encryption_key_ref)
                       VALUES (%s, %s, %s, %s, %s, 'fixture')""",
                    (detail_id, self.listing_id, kind, slot, b"encrypted-fixture"),
                )
        self.fake_property.details_by_listing[self.listing_id] = {
            self.phone1_id: {"id": self.phone1_id, "detail_kind": "phone", "slot_no": 1,
                             "updated_at": now, "retired_at": None, "value": "+94770001111"},
            self.phone2_id: {"id": self.phone2_id, "detail_kind": "phone", "slot_no": 2,
                             "updated_at": now, "retired_at": None, "value": "+94770002222"},
            self.addr_id: {"id": self.addr_id, "detail_kind": "written_address", "slot_no": 1,
                           "updated_at": now, "retired_at": None, "value": "10 River View"},
            self.pin_id: {"id": self.pin_id, "detail_kind": "map_pin", "slot_no": 1,
                          "updated_at": now, "retired_at": None, "value": {"latitude": "7.29", "longitude": "80.63"}},
        }

    def _cleanup(self):
        with psycopg.connect(self.owner_url) as db:
            ids = [self.buyer_account_id, self.other_buyer_account_id, self.seller_account_id]
            convs = [row[0] for row in db.execute(
                "SELECT id FROM engagement.conversations WHERE participant_account_id = ANY(%s)", (ids,),
            ).fetchall()]
            if convs:
                db.execute("DELETE FROM engagement.messages WHERE conversation_id = ANY(%s)", (convs,))
                db.execute("DELETE FROM engagement.turns WHERE conversation_id = ANY(%s)", (convs,))
                db.execute("DELETE FROM engagement.conversations WHERE id = ANY(%s)", (convs,))
            reqs = [row[0] for row in db.execute(
                "SELECT id FROM engagement.disclosure_requests WHERE listing_id = %s", (self.listing_id,),
            ).fetchall()]
            if reqs:
                decs = [row[0] for row in db.execute(
                    "SELECT id FROM engagement.disclosure_decisions WHERE request_id = ANY(%s)", (reqs,),
                ).fetchall()]
                if decs:
                    db.execute("DELETE FROM engagement.disclosure_grants WHERE decision_id = ANY(%s)", (decs,))
                    db.execute("DELETE FROM engagement.disclosure_decisions WHERE id = ANY(%s)", (decs,))
                db.execute("DELETE FROM engagement.disclosure_requests WHERE id = ANY(%s)", (reqs,))
            db.execute("DELETE FROM property.private_details WHERE listing_id = %s", (self.listing_id,))
            db.execute("DELETE FROM property.listings WHERE id = %s", (self.listing_id,))
            db.execute("DELETE FROM account.accounts WHERE id = ANY(%s)", (ids,))

    def _headers(self, token, caller=FRONTEND):
        return {"Authorization": f"Bearer {token}", SERVICE_TOKEN_HEADER: caller}

    def test_request_replay_selective_grant_and_chat_notice_linking(self):
        # Seller uses a custom authorization marker only in FakePropertyClient checks for seller routes;
        # override seller_details / verify_grant check to match seller_account_id or seller token.
        self.fake_property.seller_details = lambda auth, lid: {
            "listing": self.fake_property.listings_by_seller["seller"][0],
            "details": list(self.fake_property.details_by_listing[lid].values()),
        } if auth == f"Bearer {self.seller_token}" else (_ for _ in ()).throw(HTTPException(404))
        self.fake_property.verify_grant = lambda auth, lid, rk, pids: (
            FakePropertyClient.verify_grant(self.fake_property, "seller-token", lid, rk, pids)
            if auth == f"Bearer {self.seller_token}" else (_ for _ in ()).throw(HTTPException(404))
        )

        # 1. Create phone request (with action_id replay & conflict checks).
        phone_action = str(uuid4())
        r1 = self.client.post("/disclosures/requests", headers=self._headers(self.buyer_token), json={
            "listing_id": str(self.listing_id), "request_kind": "phone", "action_id": phone_action,
        })
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.headers["cache-control"], "no-store")
        r1_data = r1.json()
        req1_id = r1_data["request"]["id"]
        conv_id = r1_data["conversation_id"]
        self.assertEqual(r1_data["notice_message"]["disclosure_notice"]["request_id"], req1_id)
        self.assertEqual(r1_data["notice_message"]["disclosure_notice"]["notice_status"], "pending")

        # Replay returns the same request and notice without creating duplicates.
        r1_replay = self.client.post("/disclosures/requests", headers=self._headers(self.buyer_token), json={
            "listing_id": str(self.listing_id), "request_kind": "phone", "action_id": phone_action,
        })
        self.assertEqual(r1_replay.status_code, 200)
        self.assertEqual(r1_replay.json()["request"]["id"], req1_id)

        # Reusing the same action_id for exact_location fails 409.
        self.assertEqual(
            self.client.post("/disclosures/requests", headers=self._headers(self.buyer_token), json={
                "listing_id": str(self.listing_id), "request_kind": "exact_location", "action_id": phone_action,
            }).status_code,
            409,
        )

        # Submitting a second pending phone request with a new action_id fails 409.
        self.assertEqual(
            self.client.post("/disclosures/requests", headers=self._headers(self.buyer_token), json={
                "listing_id": str(self.listing_id), "request_kind": "phone", "action_id": str(uuid4()),
            }).status_code,
            409,
        )

        # Pending exact_location request can be created independently.
        loc_action = str(uuid4())
        loc_res = self.client.post("/disclosures/requests", headers=self._headers(self.buyer_token), json={
            "listing_id": str(self.listing_id), "request_kind": "exact_location", "action_id": loc_action,
        })
        self.assertEqual(loc_res.status_code, 200, loc_res.text)
        loc_req_id = loc_res.json()["request"]["id"]

        # While pending, buyer result returns status=pending and does not call resolve_grants.
        pending_read = self.client.get(f"/disclosures/requests/{req1_id}", headers=self._headers(self.buyer_token))
        self.assertEqual(pending_read.status_code, 200)
        self.assertEqual(pending_read.json()["request"]["status"], "pending")
        self.assertEqual(pending_read.json()["items"], [])
        self.assertEqual(self.fake_property.resolve_calls, [])

        # Other buyer cannot read this buyer's disclosure result.
        self.assertEqual(
            self.client.get(f"/disclosures/requests/{req1_id}", headers=self._headers(self.other_buyer_token)).status_code,
            404,
        )

        # Seller declines phone req1; buyer cannot read phone, and notice links to req1_id.
        decline_action = str(uuid4())
        dec1 = self.client.post(f"/seller/disclosures/requests/{req1_id}/decide",
                                headers=self._headers(self.seller_token),
                                json={"action_id": decline_action, "outcome": "declined"})
        self.assertEqual(dec1.status_code, 200, dec1.text)
        self.assertEqual(dec1.json()["request"]["status"], "declined")
        self.assertEqual(dec1.json()["notice_message"]["disclosure_notice"]["notice_status"], "declined")

        # Deciding again with a new action_id fails 409.
        self.assertEqual(
            self.client.post(f"/seller/disclosures/requests/{req1_id}/decide",
                             headers=self._headers(self.seller_token),
                             json={"action_id": str(uuid4()), "outcome": "granted",
                                   "private_detail_ids": [str(self.phone1_id)]}).status_code,
            409,
        )

        # Buyer submits a new phone request req2 after req1 was declined.
        r2 = self.client.post("/disclosures/requests", headers=self._headers(self.buyer_token), json={
            "listing_id": str(self.listing_id), "request_kind": "phone", "action_id": str(uuid4()),
        })
        self.assertEqual(r2.status_code, 200, r2.text)
        req2_id = r2.json()["request"]["id"]
        self.assertNotEqual(req2_id, req1_id)

        # Seller grants ONLY phone1 (leaving phone2 ungranted) on req2, and grants written_address (not map_pin) on loc_req.
        g_phone = self.client.post(f"/seller/disclosures/requests/{req2_id}/decide",
                                   headers=self._headers(self.seller_token),
                                   json={"action_id": str(uuid4()), "outcome": "granted",
                                         "private_detail_ids": [str(self.phone1_id)]})
        self.assertEqual(g_phone.status_code, 200, g_phone.text)
        self.assertEqual(g_phone.json()["request"]["granted_detail_ids"], [str(self.phone1_id)])

        g_loc = self.client.post(f"/seller/disclosures/requests/{loc_req_id}/decide",
                                 headers=self._headers(self.seller_token),
                                 json={"action_id": str(uuid4()), "outcome": "granted",
                                       "private_detail_ids": [str(self.addr_id)]})
        self.assertEqual(g_loc.status_code, 200, g_loc.text)

        # Granted buyer resolves phone1 (not phone2) and written_address (not map_pin).
        res_phone = self.client.get(f"/disclosures/requests/{req2_id}", headers=self._headers(self.buyer_token))
        self.assertEqual(res_phone.status_code, 200)
        self.assertEqual([i["private_detail_id"] for i in res_phone.json()["items"]], [str(self.phone1_id)])
        self.assertEqual(res_phone.json()["items"][0]["value"], "+94770001111")

        # Conversation history links each notice to its exact request_id and preserves declined req1 notice!
        hist = self.client.get(f"/conversations/{conv_id}?listing_id={self.listing_id}",
                               headers=self._headers(self.buyer_token))
        self.assertEqual(hist.status_code, 200)
        notices = [m["disclosure_notice"] for m in hist.json()["messages"] if m["message_kind"] == "disclosure_status"]
        self.assertEqual(
            [(n["request_id"], n["request_kind"], n["notice_status"], n["current_status"]) for n in notices],
            [
                (req1_id, "phone", "pending", "declined"),
                (loc_req_id, "exact_location", "pending", "granted"),
                (req1_id, "phone", "declined", "declined"),
                (req2_id, "phone", "pending", "granted"),
                (req2_id, "phone", "granted", "granted"),
                (loc_req_id, "exact_location", "granted", "granted"),
            ],
        )
        # Ensure private values never entered messages.
        self.assertNotIn("+94770001111", hist.text)
        self.assertNotIn("10 River View", hist.text)

        # Runtime role cannot delete/tamper with disclosure decisions, grants, or messages.
        for sql in (
            "DELETE FROM engagement.disclosure_decisions",
            "DELETE FROM engagement.disclosure_grants",
            "UPDATE engagement.disclosure_decisions SET outcome = 'declined'",
            "UPDATE engagement.messages SET disclosure_request_id = NULL",
        ):
            with self.subTest(sql=sql), psycopg.connect(self.runtime_url) as db, \
                    self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute(sql)
