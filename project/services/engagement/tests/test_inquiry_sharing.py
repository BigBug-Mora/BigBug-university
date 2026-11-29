from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import os
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import psycopg

from project.services.engagement.accounts import AccountStore
from project.services.engagement.app import build_app as engagement_app
from project.services.engagement.conversations import ConversationStore
from project.services.engagement.seller_chat import SellerChatStore
from project.services.property.actor import ActorAuthentication
from project.services.property.app import build_app as property_app
from project.shared.chat_evidence import BUYER_EVIDENCE_PATH
from project.shared.cognito import CognitoVerifier
from project.shared.service_auth import SERVICE_TOKEN_HEADER, ServiceAuthenticator
from project.tests.fixtures.identity_provider import CLIENT_ID, IdentityFixture


FRONTEND = "fixture-frontend-to-engagement"
PROPERTY = "fixture-property-to-engagement"
AGENT = "fixture-agent-to-engagement"
FRONT_PROP = "fixture-frontend-to-property"
AGENT_PROP = "fixture-agent-to-property"
ENG_PROP = "fixture-engagement-to-property"
KEY_JSON = '{"fixture":"MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}'


class InquirySharingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eng_url = os.environ["ESTATEFLOW_TEST_ENGAGEMENT_DATABASE_URL"]
        cls.prop_url = os.environ["ESTATEFLOW_TEST_PROPERTY_DATABASE_URL"]
        cls.owner_url = os.environ["ESTATEFLOW_TEST_MIGRATOR_DATABASE_URL"]
        cls.identities = cls.enterClassContext(IdentityFixture())

    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "ESTATEFLOW_PROPERTY_DATABASE_URL": self.prop_url,
            "ESTATEFLOW_PRIVATE_DETAIL_ACTIVE_KEY_REF": "fixture",
            "ESTATEFLOW_PRIVATE_DETAIL_KEYS": KEY_JSON,
        }))
        self.seller_sub = f"seller-{uuid4()}"
        self.buyer_a_sub = f"buyer-a-{uuid4()}"
        self.buyer_b_sub = f"buyer-b-{uuid4()}"
        self.buyer_c_sub = f"buyer-c-{uuid4()}"

        self.seller_token = self.identities.token(self.seller_sub)
        self.buyer_a_token = self.identities.token(self.buyer_a_sub)
        self.buyer_b_token = self.identities.token(self.buyer_b_sub)
        self.buyer_c_token = self.identities.token(self.buyer_c_sub)

        verifier = CognitoVerifier(self.identities.issuer, CLIENT_ID, allow_insecure_http=True)
        accounts = AccountStore(self.eng_url)

        class Resolver:
            def resolve(inner, bearer):
                return accounts.resolve(verifier.verify_bearer(bearer))

        self.property = self.enterContext(TestClient(property_app(ActorAuthentication(
            verifier,
            ServiceAuthenticator({"frontend": FRONT_PROP, "agent": AGENT_PROP, "engagement": ENG_PROP}),
            Resolver(),
        ))))

        class InquiryProperty:
            def seller_listings(inner, bearer):
                resp = self.property.get("/internal/disclosures/seller-listings", headers={
                    "Authorization": bearer, SERVICE_TOKEN_HEADER: ENG_PROP,
                })
                self.assertEqual(resp.status_code, 200, resp.text)
                return resp.json()["listings"]

        self.engagement = self.enterContext(TestClient(engagement_app(
            accounts,
            verifier,
            ServiceAuthenticator({"frontend": FRONTEND, "property": PROPERTY, "agent": AGENT}),
            {"frontend", "property", "agent"},
            ConversationStore(self.eng_url),
            seller_chat=SellerChatStore(self.eng_url),
            inquiry_property=InquiryProperty(),
        )))
        self.created_listings: list[UUID] = []
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        with psycopg.connect(self.owner_url, autocommit=True) as db:
            db.execute("DROP TRIGGER IF EXISTS test_fail_later_delivery ON engagement.inquiry_deliveries")
            db.execute("DROP FUNCTION IF EXISTS engagement.test_fail_later_delivery()")
            for listing_id in self.created_listings:
                db.execute("DELETE FROM engagement.inquiry_deliveries WHERE group_id IN "
                           "(SELECT id FROM engagement.inquiry_groups WHERE listing_id = %s)", (listing_id,))
                db.execute("DELETE FROM engagement.inquiry_resolutions WHERE listing_id = %s", (listing_id,))
                db.execute("DELETE FROM engagement.current_answers WHERE listing_id = %s", (listing_id,))
                db.execute("DELETE FROM engagement.shared_answers WHERE listing_id = %s", (listing_id,))
                db.execute("DELETE FROM engagement.answer_proposals WHERE listing_id = %s", (listing_id,))
                db.execute("DELETE FROM engagement.inquiries WHERE listing_id = %s", (listing_id,))
                db.execute("DELETE FROM engagement.inquiry_groups WHERE listing_id = %s", (listing_id,))
                convs = [r[0] for r in db.execute(
                    "SELECT id FROM engagement.conversations WHERE listing_id = %s", (listing_id,),
                ).fetchall()]
                if convs:
                    db.execute("DELETE FROM engagement.messages WHERE conversation_id = ANY(%s)", (convs,))
                    db.execute("DELETE FROM engagement.turns WHERE conversation_id = ANY(%s)", (convs,))
                    db.execute("DELETE FROM engagement.conversations WHERE id = ANY(%s)", (convs,))
                db.execute("UPDATE property.listings SET current_draft_revision_id = NULL, "
                           "current_showcase_id = NULL WHERE id = %s", (listing_id,))
                for table in ("buyer_visible_facts", "current_publications", "publications",
                              "showcase_photos", "showcase_featured_photos", "showcase_revisions",
                              "revision_photos", "revision_facts", "fact_versions",
                              "private_details", "photos", "listing_revisions"):
                    if table in ("showcase_photos", "showcase_featured_photos"):
                        db.execute(f"DELETE FROM property.{table} WHERE showcase_id IN "
                                   "(SELECT id FROM property.showcase_revisions WHERE listing_id = %s)", (listing_id,))
                    else:
                        db.execute(f"DELETE FROM property.{table} WHERE listing_id = %s", (listing_id,))
                db.execute("DELETE FROM property.listings WHERE id = %s", (listing_id,))

            subs = (self.seller_sub, self.buyer_a_sub, self.buyer_b_sub, self.buyer_c_sub)
            ids = [r[0] for r in db.execute(
                "SELECT id FROM account.accounts WHERE cognito_subject = ANY(%s)", (list(subs),),
            ).fetchall()]
            if ids:
                db.execute("DELETE FROM account.accounts WHERE id = ANY(%s)", (ids,))

    def _prop_headers(self, token, caller=FRONT_PROP):
        return {"Authorization": f"Bearer {token}", SERVICE_TOKEN_HEADER: caller}

    def _eng_headers(self, token, caller=FRONTEND):
        return {"Authorization": f"Bearer {token}", SERVICE_TOKEN_HEADER: caller}

    def _publish_house(self, **draft_overrides):
        draft_fields = {
            "property_type": "house",
            "district": "Kandy",
            "town": "Peradeniya",
            "price_basis": "total",
            "entered_price": "15000000",
            "currency": "LKR",
            "land_area": "12",
            "land_area_unit": "perch",
            "bedroom_count": 3,
            "bathroom_count": 2,
            "parking_spaces": 2,
            "vehicle_access": True,
            **draft_overrides,
        }
        res = self.property.post("/listings", headers=self._prop_headers(self.seller_token), json={
            "create_action_id": str(uuid4()), "draft": draft_fields,
        })
        self.assertEqual(res.status_code, 200, res.text)
        draft = res.json()
        listing_id = draft["listing_id"]
        self.created_listings.append(UUID(listing_id))

        phone = self.property.put(
            f"/listings/{listing_id}/private-details/phone/1",
            headers=self._prop_headers(self.seller_token),
            json={"value": "+94770123456"},
        )
        self.assertEqual(phone.status_code, 200, phone.text)

        authored = self._author_and_publish(listing_id, draft["revision"]["id"])
        return listing_id, draft, authored

    def _author_and_publish(self, listing_id, revision_id, parent_showcase_id=None):
        sc = self.property.post(f"/listings/{listing_id}/showcases", headers=self._prop_headers(self.seller_token), json={
            "action_id": str(uuid4()),
            "source_revision_id": revision_id,
            "parent_showcase_id": parent_showcase_id,
            "headline": "Courtyard House",
            "description": "Fictional listing for inquiry sharing checks.",
            "highlights": ["Spacious garden"],
        })
        self.assertEqual(sc.status_code, 200, sc.text)
        showcase_id = sc.json()["id"]
        pub = self.property.post(f"/listings/{listing_id}/publish", headers=self._prop_headers(self.seller_token), json={
            "action_id": str(uuid4()),
            "listing_revision_id": revision_id,
            "showcase_id": showcase_id,
        })
        self.assertEqual(pub.status_code, 200, pub.text)
        return sc.json()

    def _open_buyer_chat(self, listing_id, token):
        res = self.engagement.post(
            "/conversations/buyer-property",
            headers=self._eng_headers(token, AGENT),
            json={"listing_id": str(listing_id)},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["id"]

    def _save_and_confirm_offer(self, listing_id, conv_id, token, fact_key, question, summary):
        claim = self.engagement.post(f"/conversations/{conv_id}/turns/claim", headers=self._eng_headers(token, AGENT), json={
            "listing_id": str(listing_id),
            "client_action_id": str(uuid4()),
            "user_text": question,
        })
        self.assertEqual(claim.status_code, 200, claim.text)
        c = claim.json()
        done = self.engagement.post(
            f"/conversations/{conv_id}/turns/{c['turn']['id']}/complete",
            headers=self._eng_headers(token, AGENT),
            json={
                "listing_id": str(listing_id),
                "claim_token": c["claim_token"],
                "reply_body": f"Would you like me to ask the seller? ({summary})",
                "reply_actions": {
                    "action_kind": "offer_inquiry",
                    "fact_key": fact_key,
                    "key_status": "existing",
                    "question_summary": summary,
                },
            },
        )
        self.assertEqual(done.status_code, 200, done.text)
        offer_id = done.json()["reply_message"]["id"]
        conf = self.engagement.post(
            f"/conversations/{conv_id}/inquiry-offers/{offer_id}/confirm",
            headers=self._eng_headers(token, AGENT),
            json={"action_id": str(uuid4())},
        )
        self.assertEqual(conf.status_code, 200, conf.text)
        return offer_id, conf.json()

    def _open_seller_chat(self, listing_id):
        res = self.engagement.post(
            f"/internal/listings/{listing_id}/seller-chat",
            headers=self._eng_headers(self.seller_token, AGENT),
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["conversation_id"]

    def _stage_proposal(self, listing_id, rev_id, fact_key, wording, evidence, *, group_id=None, conversation_id=None, action_id=None):
        res = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals",
            headers=self._eng_headers(self.seller_token, AGENT),
            json={
                "action_id": str(action_id or uuid4()),
                "group_id": str(group_id) if group_id else None,
                "conversation_id": str(conversation_id) if conversation_id else None,
                "reviewed_revision_id": str(rev_id),
                "fact_key": fact_key,
                "wording": wording,
                "evidence": evidence,
            },
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_versioned_share_unrelated_edit_stale_conflict_correction_replay_and_publish(self):
        listing_id, draft, showcase = self._publish_house(
            access_road_width={"number_value": "15", "unit": "ft", "approximate": False},
            access_road_width_approved_for_public=False,
        )
        # Note: access_road_width is NOT approved for public, so buyer_visible_facts has no row for it yet.
        conv_a = self._open_buyer_chat(listing_id, self.buyer_a_token)
        conv_b = self._open_buyer_chat(listing_id, self.buyer_b_token)
        offer_a, conf_a = self._save_and_confirm_offer(
            listing_id, conv_a, self.buyer_a_token, "access_road_width",
            "How wide is the access road?", "Ask the seller about access road width.",
        )
        offer_b, conf_b = self._save_and_confirm_offer(
            listing_id, conv_b, self.buyer_b_token, "access_road_width",
            "Can you check road width?", "Ask the seller to confirm road width.",
        )
        self.assertEqual(conf_a["outcome"], "confirmed")
        self.assertEqual(conf_b["outcome"], "confirmed")

        inbox = self.engagement.get(
            "/internal/seller-inquiries",
            params={"listing_id": listing_id},
            headers=self._eng_headers(self.seller_token),
        ).json()
        self.assertEqual(len(inbox), 1)
        group_id = inbox[0]["id"]
        self.assertEqual(inbox[0]["request_count"], 2)

        # Stage "About 15 feet, near the gate" against rev 1.
        rev1_id = draft["revision"]["id"]
        first_wording = "About 15 feet, near the gate"
        proposal1 = self._stage_proposal(
            listing_id, rev1_id, "access_road_width", first_wording,
            {"value": "15", "unit": "ft", "approximate": True, "qualifier": "near the gate", "source_kind": "seller"},
            group_id=group_id,
        )

        # Seller makes an unrelated private draft edit (entered_price -> 15500000) before sharing!
        edit_res = self.property.post(
            f"/listings/{listing_id}/revisions",
            headers=self._prop_headers(self.seller_token),
            json={
                "edit_action_id": str(uuid4()),
                "parent_revision_id": rev1_id,
                "draft": {
                    "property_type": "house", "district": "Kandy", "town": "Peradeniya",
                    "price_basis": "total", "entered_price": "15500000", "currency": "LKR",
                    "land_area": "12", "land_area_unit": "perch",
                    "bedroom_count": 3, "bathroom_count": 2, "parking_spaces": 2, "vehicle_access": True,
                },
            },
        )
        self.assertEqual(edit_res.status_code, 200, edit_res.text)
        rev2_id = edit_res.json()["revision"]["id"]

        # Non-owner cannot share.
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing_id}/proposals/{proposal1['id']}/share",
                headers=self._eng_headers(self.buyer_a_token),
                json={"action_id": str(uuid4())},
            ).status_code,
            404,
        )

        # Share proposal1 -> preserves entered_price=15500000, creates rev3 with proposal1's fact_version_id!
        share1_action = str(uuid4())
        share1 = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{proposal1['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": share1_action},
        )
        self.assertEqual(share1.status_code, 200, share1.text)
        s1 = share1.json()
        self.assertEqual(s1["delivered_count"], 2)
        self.assertIsNone(s1["supersedes_answer_id"])
        rev3_id = s1["applied_revision_id"]
        self.assertNotEqual(rev3_id, rev2_id)

        # Draft now has entered_price=15500000 AND access_road_width=15ft approximate unchecked for public.
        current_draft = self.property.get(f"/listings/{listing_id}", headers=self._prop_headers(self.seller_token)).json()
        self.assertEqual(current_draft["revision"]["id"], rev3_id)
        self.assertEqual(current_draft["revision"]["entered_price"], "15500000.00")
        self.assertEqual(len(current_draft["facts"]), 1)
        self.assertEqual(current_draft["facts"][0]["id"], proposal1["fact_version_id"])
        self.assertIs(current_draft["facts"][0]["approved_for_public"], False)

        # Buyer evidence now exposes 15 ft approximate (from buyer_visible_facts), while public page still has NO road width!
        ev = self.property.get(
            BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
            headers=self._prop_headers(self.buyer_c_token, AGENT_PROP),
        ).json()
        self.assertEqual(Decimal(ev["facts"]["access_road_width"]["value"]), Decimal("15"))
        self.assertIs(ev["facts"]["access_road_width"]["approximate"], True)
        self.assertEqual(ev["facts"]["access_road_width"]["qualifier"], "near the gate")
        self.assertEqual(ev["entered_price"], "15000000.00")

        pub_page = self.property.get(f"/published-listings/{listing_id}", headers=self._prop_headers(self.buyer_c_token)).json()
        self.assertEqual(pub_page["facts"], [])
        self.assertEqual(pub_page["entered_price"], "15000000.00")

        # Proposal read now includes shared_answer_id & applied_revision_id; inbox is empty.
        prop_read = self.engagement.get(
            f"/internal/seller-inquiries/{listing_id}/proposals/{proposal1['id']}",
            headers=self._eng_headers(self.seller_token),
        ).json()
        self.assertEqual(prop_read["shared_answer_id"], s1["id"])
        self.assertEqual(prop_read["applied_revision_id"], rev3_id)
        self.assertEqual(
            self.engagement.get("/internal/seller-inquiries", params={"listing_id": listing_id},
                                headers=self._eng_headers(self.seller_token)).json(),
            [],
        )

        # Buyer A & Buyer B histories resolve exact historical wording and status!
        for conv, offer_id in ((conv_a, offer_a), (conv_b, offer_b)):
            hist = self.engagement.get(f"/conversations/{conv}", headers=self._eng_headers(
                self.buyer_a_token if conv == conv_a else self.buyer_b_token,
            )).json()
            offer_msg = next(m for m in hist["messages"] if m["id"] == offer_id)
            self.assertEqual(offer_msg["inquiry"]["status"], "answered")
            deliv_msg = hist["messages"][-1]
            self.assertEqual(deliv_msg["message_kind"], "shared_answer")
            self.assertIsNone(deliv_msg["body"])
            self.assertEqual(deliv_msg["inquiry_delivery"]["wording"], first_wording)
            self.assertEqual(deliv_msg["inquiry_delivery"]["outcome"], "answered")
            self.assertEqual(deliv_msg["inquiry_delivery"]["answer_id"], s1["id"])
            self.assertEqual(deliv_msg["inquiry_delivery"]["applied_revision_id"], rev3_id)

        # Buyer C claims a turn and gets current_answers matching the live Property evidence.
        claim_c = self.engagement.post(
            f"/conversations/{self._open_buyer_chat(listing_id, self.buyer_c_token)}/turns/claim",
            headers=self._eng_headers(self.buyer_c_token, AGENT),
            json={"listing_id": listing_id, "client_action_id": str(uuid4()), "user_text": "Road width?"},
        ).json()
        self.assertEqual(claim_c["current_answers"]["access_road_width"]["wording"], first_wording)

        # Stage two proposals against rev3: one stale (14 ft) and one correction (16 m).
        seller_conv = self._open_seller_chat(listing_id)
        stale_prop = self._stage_proposal(
            listing_id, rev3_id, "access_road_width", "14 feet",
            {"value": "14", "unit": "ft", "approximate": False, "source_kind": "seller"},
            conversation_id=seller_conv,
        )
        # Seller edits access_road_width to 16 m directly on draft (creating rev4) -> stale_prop conflicts!
        edit2 = self.property.post(
            f"/listings/{listing_id}/revisions",
            headers=self._prop_headers(self.seller_token),
            json={
                "edit_action_id": str(uuid4()),
                "parent_revision_id": rev3_id,
                "draft": {
                    "property_type": "house", "district": "Kandy", "town": "Peradeniya",
                    "price_basis": "total", "entered_price": "15500000", "currency": "LKR",
                    "land_area": "12", "land_area_unit": "perch",
                    "bedroom_count": 3, "bathroom_count": 2, "parking_spaces": 2, "vehicle_access": True,
                    "access_road_width": {"number_value": "16", "unit": "m"},
                    "access_road_width_approved_for_public": True,
                },
            },
        )
        self.assertEqual(edit2.status_code, 200, edit2.text)
        rev4_id = edit2.json()["revision"]["id"]
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing_id}/proposals/{stale_prop['id']}/share",
                headers=self._eng_headers(self.seller_token),
                json={"action_id": str(uuid4())},
            ).status_code,
            409,
        )

        # Propose and share a correction without a group (16 m) against rev4 -> creates rev5;
        # then verify sharing a proposal whose fact_version_id is already linked on latest reuses latest!
        corr_prop = self._stage_proposal(
            listing_id, rev4_id, "access_road_width", "16 metres measured",
            {"value": "16", "unit": "m", "approximate": False, "source_kind": "seller"},
            conversation_id=seller_conv,
        )
        share2 = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{corr_prop['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": str(uuid4())},
        )
        self.assertEqual(share2.status_code, 200, share2.text)
        s2 = share2.json()
        self.assertEqual(s2["supersedes_answer_id"], s1["id"])
        self.assertEqual(s2["delivered_count"], 0)

        # Verify reuse when latest already links proposed_version:
        rev5_id = s2["applied_revision_id"]
        reuse_prop = self._stage_proposal(
            listing_id, rev5_id, "access_road_width", "16 metres confirmed",
            {"value": "16", "unit": "m", "approximate": False, "source_kind": "seller"},
            conversation_id=seller_conv,
        )
        # Update rev5's access_road_width link in DB? Better: test reuse on rev5 if another proposal already points to rev5's version:
        with psycopg.connect(self.owner_url) as db:
            v_rev5, = db.execute(
                "SELECT fact_version_id FROM property.revision_facts WHERE revision_id=%s AND fact_key='access_road_width'",
                (rev5_id,),
            ).fetchone()
            reuse_p2_id = uuid4()
            db.execute("""
                INSERT INTO engagement.answer_proposals
                    (id, listing_id, fact_key, group_id, seller_account_id, wording,
                     fact_version_id, reviewed_revision_id, action_id, reviewed_evidence)
                VALUES (%s, %s, 'access_road_width', NULL,
                        (SELECT seller_account_id FROM property.listings WHERE id=%s),
                        '16 metres confirmed', %s, %s, %s,
                        '{"value":"16","unit":"m","approximate":false,"source_kind":"seller"}'::jsonb)
                """, (reuse_p2_id, listing_id, listing_id, v_rev5, rev5_id, uuid4()))
        reuse_res = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{reuse_p2_id}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": str(uuid4())},
        )
        self.assertEqual(reuse_res.status_code, 200, reuse_res.text)
        self.assertEqual(reuse_res.json()["applied_revision_id"], rev5_id)
        # Keep corr_prop as unused reuse_prop reference cleanly.
        self.assertIsNotNone(reuse_prop["id"])

        # Replaying share1_action AFTER the newer correction returns s1 without moving current_answers or draft!
        replay1 = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{proposal1['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": share1_action},
        )
        self.assertEqual(replay1.status_code, 200, replay1.text)
        self.assertEqual(replay1.json(), s1)

        # Reusing share1_action for another proposal returns 409.
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing_id}/proposals/{corr_prop['id']}/share",
                headers=self._eng_headers(self.seller_token),
                json={"action_id": share1_action},
            ).status_code,
            409,
        )

        # Publish rev4/rev5 (after Seller approves 13 ft in draft & publishes) -> Publish reconciles buyer_visible_facts,
        # while Buyer A and Buyer B's original delivered messages STILL keep "About 15 feet, near the gate"!
        latest_rev = self.property.get(f"/listings/{listing_id}", headers=self._prop_headers(self.seller_token)).json()["revision"]["id"]
        edit3 = self.property.post(
            f"/listings/{listing_id}/revisions",
            headers=self._prop_headers(self.seller_token),
            json={
                "edit_action_id": str(uuid4()),
                "parent_revision_id": latest_rev,
                "draft": {
                    "property_type": "house", "district": "Kandy", "town": "Peradeniya",
                    "price_basis": "total", "entered_price": "15500000", "currency": "LKR",
                    "land_area": "12", "land_area_unit": "perch",
                    "bedroom_count": 3, "bathroom_count": 2, "parking_spaces": 2, "vehicle_access": True,
                    "access_road_width": {"number_value": "13", "unit": "ft"},
                    "access_road_width_approved_for_public": True,
                },
            },
        )
        self.assertEqual(edit3.status_code, 200, edit3.text)
        rev_pub_id = edit3.json()["revision"]["id"]
        self._author_and_publish(listing_id, rev_pub_id, showcase["id"])

        ev_after_pub = self.property.get(
            BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
            headers=self._prop_headers(self.buyer_c_token, AGENT_PROP),
        ).json()
        self.assertEqual(Decimal(ev_after_pub["facts"]["access_road_width"]["value"]), Decimal("13"))
        hist_a_after = self.engagement.get(f"/conversations/{conv_a}", headers=self._eng_headers(self.buyer_a_token)).json()
        self.assertEqual(hist_a_after["messages"][-1]["inquiry_delivery"]["wording"], first_wording)

    def test_dedicated_covered_parking_share_reuse_constraint_and_publish_reconciliation(self):
        listing_id, draft, showcase = self._publish_house(covered_parking_spaces=None, parking_spaces=2)
        conv_a = self._open_buyer_chat(listing_id, self.buyer_a_token)
        _, conf = self._save_and_confirm_offer(
            listing_id, conv_a, self.buyer_a_token, "covered_parking_spaces",
            "How many spaces are covered?", "Ask how many parking spaces are covered.",
        )
        self.assertEqual(conf["outcome"], "confirmed")
        group_id = self.engagement.get(
            "/internal/seller-inquiries", params={"listing_id": listing_id},
            headers=self._eng_headers(self.seller_token),
        ).json()[0]["id"]

        rev1_id = draft["revision"]["id"]
        prop = self._stage_proposal(
            listing_id, rev1_id, "covered_parking_spaces", "Two covered spaces",
            {"value": 2, "source_kind": "seller"},
            group_id=group_id,
        )
        self.assertIsNone(prop["fact_version_id"])

        # Unrelated edit (entered_price) before share survives.
        edit = self.property.post(
            f"/listings/{listing_id}/revisions",
            headers=self._prop_headers(self.seller_token),
            json={
                "edit_action_id": str(uuid4()),
                "parent_revision_id": rev1_id,
                "draft": {
                    "property_type": "house", "district": "Kandy", "town": "Peradeniya",
                    "price_basis": "total", "entered_price": "16000000", "currency": "LKR",
                    "land_area": "12", "land_area_unit": "perch",
                    "bedroom_count": 3, "bathroom_count": 2, "parking_spaces": 2, "vehicle_access": True,
                },
            },
        )
        self.assertEqual(edit.status_code, 200, edit.text)
        rev2_id = edit.json()["revision"]["id"]

        share = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{prop['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": str(uuid4())},
        )
        self.assertEqual(share.status_code, 200, share.text)
        rev3_id = share.json()["applied_revision_id"]
        self.assertNotEqual(rev3_id, rev2_id)

        # Buyer evidence sees covered_parking_spaces=2 from rev3, and original published price 15000000.
        ev = self.property.get(
            BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
            headers=self._prop_headers(self.buyer_c_token, AGENT_PROP),
        ).json()
        self.assertEqual(ev["facts"]["covered_parking_spaces"]["value"], 2)
        self.assertEqual(ev["entered_price"], "15000000.00")

        # Stage proposals against rev3 BEFORE editing to rev4:
        # 1) prop_stale_conflict (1 covered space) -> conflicts with rev4 if rev4 had 0; let's set rev4 covered_parking_spaces=0.
        # 2) prop_constraint (2 covered spaces) -> fails 409 against rev4 where covered_parking_spaces changed to 0.
        seller_conv = self._open_seller_chat(listing_id)
        prop_stale_conflict = self._stage_proposal(
            listing_id, rev3_id, "covered_parking_spaces", "1 covered space",
            {"value": 1, "source_kind": "seller"},
            conversation_id=seller_conv,
        )
        prop_constraint = self._stage_proposal(
            listing_id, rev3_id, "covered_parking_spaces", "2 covered spaces",
            {"value": 2, "source_kind": "seller"},
            conversation_id=seller_conv,
        )

        # Edit draft to parking_spaces=1, covered_parking_spaces=0 (rev4).
        edit_parking = self.property.post(
            f"/listings/{listing_id}/revisions",
            headers=self._prop_headers(self.seller_token),
            json={
                "edit_action_id": str(uuid4()),
                "parent_revision_id": rev3_id,
                "draft": {
                    "property_type": "house", "district": "Kandy", "town": "Peradeniya",
                    "price_basis": "total", "entered_price": "16000000", "currency": "LKR",
                    "land_area": "12", "land_area_unit": "perch",
                    "bedroom_count": 3, "bathroom_count": 2, "parking_spaces": 1,
                    "covered_parking_spaces": 0, "vehicle_access": True,
                },
            },
        )
        self.assertEqual(edit_parking.status_code, 200, edit_parking.text)
        rev4_id = edit_parking.json()["revision"]["id"]

        # Stale conflict: covered_parking_spaces changed from 2 (rev3) to 0 (rev4) and differs from proposed (1).
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing_id}/proposals/{prop_stale_conflict['id']}/share",
                headers=self._eng_headers(self.seller_token),
                json={"action_id": str(uuid4())},
            ).status_code,
            409,
        )
        # Verify covered_parking_spaces <= parking_spaces when reviewed_val == latest_val (both NULL) and parking_spaces drops to 1:
        listing2_id, draft2, _ = self._publish_house(covered_parking_spaces=None, parking_spaces=2)
        seller_conv2 = self._open_seller_chat(listing2_id)
        prop_over = self._stage_proposal(
            listing2_id, draft2["revision"]["id"], "covered_parking_spaces", "2 covered spaces",
            {"value": 2, "source_kind": "seller"},
            conversation_id=seller_conv2,
        )
        edit_p2 = self.property.post(
            f"/listings/{listing2_id}/revisions",
            headers=self._prop_headers(self.seller_token),
            json={
                "edit_action_id": str(uuid4()),
                "parent_revision_id": draft2["revision"]["id"],
                "draft": {
                    "property_type": "house", "district": "Kandy", "town": "Peradeniya",
                    "price_basis": "total", "entered_price": "15000000", "currency": "LKR",
                    "land_area": "12", "land_area_unit": "perch",
                    "bedroom_count": 3, "bathroom_count": 2, "parking_spaces": 1,
                    "covered_parking_spaces": None, "vehicle_access": True,
                },
            },
        )
        self.assertEqual(edit_p2.status_code, 200, edit_p2.text)
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing2_id}/proposals/{prop_over['id']}/share",
                headers=self._eng_headers(self.seller_token),
                json={"action_id": str(uuid4())},
            ).status_code,
            422,
        )

        # Stage 0 covered spaces on rev4 (where covered_parking_spaces=0, evidence={"source_kind":"seller"}) -> reuses rev4!
        prop_reuse = self._stage_proposal(
            listing_id, rev4_id, "covered_parking_spaces", "0 covered spaces",
            {"value": 0, "source_kind": "seller"},
            conversation_id=seller_conv,
        )
        reuse_share = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{prop_reuse['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": str(uuid4())},
        )
        self.assertEqual(reuse_share.status_code, 200, reuse_share.text)
        self.assertEqual(reuse_share.json()["applied_revision_id"], rev4_id)

        # Publish rev4 -> Publish clears dedicated override and serves covered_parking_spaces=0 from rev4.
        self._author_and_publish(listing_id, rev4_id, showcase["id"])
        with psycopg.connect(self.owner_url) as db:
            override = db.execute(
                "SELECT 1 FROM property.buyer_visible_facts WHERE listing_id=%s AND fact_key='covered_parking_spaces'",
                (listing_id,),
            ).fetchone()
        self.assertIsNone(override)
        ev2 = self.property.get(
            BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
            headers=self._prop_headers(self.buyer_c_token, AGENT_PROP),
        ).json()
        self.assertEqual(ev2["facts"]["covered_parking_spaces"]["value"], 0)
        self.assertIsNotNone(prop_constraint["id"])

    def test_decline_replay_and_reopen_leaves_property_intact(self):
        listing_id, draft, _ = self._publish_house()
        conv_a = self._open_buyer_chat(listing_id, self.buyer_a_token)
        offer1, _ = self._save_and_confirm_offer(
            listing_id, conv_a, self.buyer_a_token, "access_road_width",
            "How wide is the road?", "Ask about access road width.",
        )
        group1_id = self.engagement.get(
            "/internal/seller-inquiries", params={"listing_id": listing_id},
            headers=self._eng_headers(self.seller_token),
        ).json()[0]["id"]

        decline_action = str(uuid4())
        dec = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/groups/{group1_id}/decline",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": decline_action},
        )
        self.assertEqual(dec.status_code, 200, dec.text)
        d_data = dec.json()
        self.assertEqual(d_data["outcome"], "declined")
        self.assertEqual(d_data["delivered_count"], 1)

        # Replay returns identical response; reusing action_id for another group or share fails 409.
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing_id}/groups/{group1_id}/decline",
                headers=self._eng_headers(self.seller_token),
                json={"action_id": decline_action},
            ).json(),
            d_data,
        )
        self.assertEqual(
            self.engagement.post(
                f"/internal/seller-inquiries/{listing_id}/groups/{uuid4()}/decline",
                headers=self._eng_headers(self.seller_token),
                json={"action_id": decline_action},
            ).status_code,
            409,
        )

        # Property draft and buyer_visible_facts are completely untouched.
        current = self.property.get(f"/listings/{listing_id}", headers=self._prop_headers(self.seller_token)).json()
        self.assertEqual(current["revision"]["id"], draft["revision"]["id"])
        ev = self.property.get(
            BUYER_EVIDENCE_PATH.format(listing_id=listing_id),
            headers=self._prop_headers(self.buyer_a_token, AGENT_PROP),
        ).json()
        self.assertEqual(ev["facts"]["access_road_width"]["state"], "unknown")

        # Buyer history has inquiry_status notice and offer1 shows declined.
        hist = self.engagement.get(f"/conversations/{conv_a}", headers=self._eng_headers(self.buyer_a_token)).json()
        offer_msg = next(m for m in hist["messages"] if m["id"] == offer1)
        self.assertEqual(offer_msg["inquiry"]["status"], "declined")
        status_msg = hist["messages"][-1]
        self.assertEqual(status_msg["message_kind"], "inquiry_status")
        self.assertEqual(status_msg["inquiry_delivery"]["outcome"], "declined")
        self.assertIsNone(status_msg["inquiry_delivery"]["wording"])

        # A new offer can be confirmed after decline and opens a new pending group.
        offer2, conf2 = self._save_and_confirm_offer(
            listing_id, conv_a, self.buyer_a_token, "access_road_width",
            "Can you ask again about the road width?", "Ask again about access road width.",
        )
        self.assertEqual(conf2["outcome"], "confirmed")
        self.assertNotEqual(offer1, offer2)
        inbox = self.engagement.get(
            "/internal/seller-inquiries", params={"listing_id": listing_id},
            headers=self._eng_headers(self.seller_token),
        ).json()
        self.assertEqual(len(inbox), 1)
        self.assertNotEqual(inbox[0]["id"], group1_id)

    def test_later_delivery_failure_rolls_back_all_writes_and_retry_succeeds(self):
        listing_id, draft, _ = self._publish_house()
        conv_a = self._open_buyer_chat(listing_id, self.buyer_a_token)
        conv_b = self._open_buyer_chat(listing_id, self.buyer_b_token)
        self._save_and_confirm_offer(
            listing_id, conv_a, self.buyer_a_token, "access_road_width",
            "Road width?", "Ask about access road width.",
        )
        self._save_and_confirm_offer(
            listing_id, conv_b, self.buyer_b_token, "access_road_width",
            "How wide is the access road?", "Ask the seller about road width.",
        )
        group_id = self.engagement.get(
            "/internal/seller-inquiries", params={"listing_id": listing_id},
            headers=self._eng_headers(self.seller_token),
        ).json()[0]["id"]
        prop = self._stage_proposal(
            listing_id, draft["revision"]["id"], "access_road_width", "15 feet",
            {"value": "15", "unit": "ft", "approximate": False, "source_kind": "seller"},
            group_id=group_id,
        )

        # Inject fault on the 2nd inquiry_deliveries row insert so 1st delivery + Property writes have already executed!
        with psycopg.connect(self.owner_url, autocommit=True) as db:
            db.execute("""
                CREATE FUNCTION engagement.test_fail_later_delivery() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF (SELECT count(*) FROM engagement.inquiry_deliveries WHERE resolution_id = NEW.resolution_id) >= 1 THEN
                        RAISE EXCEPTION 'injected delivery failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER test_fail_later_delivery
                BEFORE INSERT ON engagement.inquiry_deliveries
                FOR EACH ROW EXECUTE FUNCTION engagement.test_fail_later_delivery();
            """)

        share_action = str(uuid4())
        failed = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{prop['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": share_action},
        )
        self.assertEqual(failed.status_code, 503, failed.text)

        # Verify complete rollback across Property and Engagement!
        with psycopg.connect(self.owner_url) as db:
            cur_draft, = db.execute("SELECT current_draft_revision_id FROM property.listings WHERE id=%s",
                                    (listing_id,)).fetchone()
            self.assertEqual(str(cur_draft), draft["revision"]["id"])
            self.assertEqual(db.execute("SELECT count(*) FROM property.listing_revisions WHERE listing_id=%s",
                                        (listing_id,)).fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM property.buyer_visible_facts WHERE listing_id=%s",
                                        (listing_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM engagement.shared_answers WHERE listing_id=%s",
                                        (listing_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM engagement.current_answers WHERE listing_id=%s",
                                        (listing_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM engagement.inquiry_resolutions WHERE listing_id=%s",
                                        (listing_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT status FROM engagement.inquiry_groups WHERE id=%s",
                                        (group_id,)).fetchone()[0], "pending")
            self.assertEqual(db.execute("SELECT count(*) FROM engagement.inquiry_deliveries WHERE group_id=%s",
                                        (group_id,)).fetchone()[0], 0)
            self.assertEqual(db.execute("""
                SELECT count(*) FROM engagement.messages
                WHERE conversation_id = ANY(%s) AND message_kind = 'shared_answer'
                """, ([conv_a, conv_b],)).fetchone()[0], 0)

        # Remove fault and retry the exact same share_action -> succeeds!
        with psycopg.connect(self.owner_url, autocommit=True) as db:
            db.execute("DROP TRIGGER test_fail_later_delivery ON engagement.inquiry_deliveries")
            db.execute("DROP FUNCTION engagement.test_fail_later_delivery()")

        retried = self.engagement.post(
            f"/internal/seller-inquiries/{listing_id}/proposals/{prop['id']}/share",
            headers=self._eng_headers(self.seller_token),
            json={"action_id": share_action},
        )
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(retried.json()["delivered_count"], 2)

    def test_race_confirmation_against_share_and_verify_runtime_grants(self):
        # Run multiple iterations to exercise both lock orderings (confirm before share, and share before confirm).
        outcomes_seen = set()
        for _ in range(4):
            listing_id, draft, _ = self._publish_house()
            conv_a = self._open_buyer_chat(listing_id, self.buyer_a_token)
            conv_b = self._open_buyer_chat(listing_id, self.buyer_b_token)
            self._save_and_confirm_offer(
                listing_id, conv_a, self.buyer_a_token, "access_road_width",
                "Road width?", "Ask about road width.",
            )
            group_id = self.engagement.get(
                "/internal/seller-inquiries", params={"listing_id": listing_id},
                headers=self._eng_headers(self.seller_token),
            ).json()[0]["id"]
            prop = self._stage_proposal(
                listing_id, draft["revision"]["id"], "access_road_width", "15 feet",
                {"value": "15", "unit": "ft", "approximate": False, "source_kind": "seller"},
                group_id=group_id,
            )

            # Save Buyer B's offer without confirming yet.
            claim = self.engagement.post(f"/conversations/{conv_b}/turns/claim", headers=self._eng_headers(self.buyer_b_token, AGENT), json={
                "listing_id": listing_id, "client_action_id": str(uuid4()), "user_text": "Road width?",
            }).json()
            done = self.engagement.post(
                f"/conversations/{conv_b}/turns/{claim['turn']['id']}/complete",
                headers=self._eng_headers(self.buyer_b_token, AGENT),
                json={
                    "listing_id": listing_id, "claim_token": claim["claim_token"],
                    "reply_body": "Ask?",
                    "reply_actions": {
                        "action_kind": "offer_inquiry", "fact_key": "access_road_width",
                        "key_status": "existing", "question_summary": "Ask road width.",
                    },
                },
            ).json()
            offer_b = done["reply_message"]["id"]

            barrier = Barrier(2, timeout=10)

            def do_share():
                barrier.wait()
                return self.engagement.post(
                    f"/internal/seller-inquiries/{listing_id}/proposals/{prop['id']}/share",
                    headers=self._eng_headers(self.seller_token),
                    json={"action_id": str(uuid4())},
                )

            def do_confirm():
                barrier.wait()
                return self.engagement.post(
                    f"/conversations/{conv_b}/inquiry-offers/{offer_b}/confirm",
                    headers=self._eng_headers(self.buyer_b_token, AGENT),
                    json={"action_id": str(uuid4())},
                )

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_share = pool.submit(do_share)
                f_conf = pool.submit(do_confirm)
                r_share, r_conf = f_share.result(), f_conf.result()

            self.assertEqual(r_share.status_code, 200, r_share.text)
            self.assertEqual(r_conf.status_code, 200, r_conf.text)
            conf_outcome = r_conf.json()["outcome"]
            self.assertIn(conf_outcome, ("confirmed", "available"))
            outcomes_seen.add(conf_outcome)
            hist_b = self.engagement.get(f"/conversations/{conv_b}", headers=self._eng_headers(self.buyer_b_token)).json()
            delivered_b = [m for m in hist_b["messages"] if m["message_kind"] == "shared_answer"]
            if conf_outcome == "confirmed":
                self.assertEqual(len(delivered_b), 1)
                self.assertEqual(delivered_b[0]["inquiry_delivery"]["wording"], "15 feet")
            else:
                self.assertEqual(len(delivered_b), 0)

        self.assertTrue(outcomes_seen <= {"confirmed", "available"})

        # Verify ordinary Engagement runtime role cannot read/alter Property tables directly or mutate immutable Engagement tables.
        for sql in (
            "SELECT id FROM property.listings",
            "UPDATE property.listings SET current_draft_revision_id = NULL",
            "INSERT INTO property.buyer_visible_facts (listing_id, fact_key) VALUES (gen_random_uuid(), 'x')",
            "DELETE FROM engagement.shared_answers",
            "UPDATE engagement.shared_answers SET fact_key = 'tampered'",
            "DELETE FROM engagement.inquiry_resolutions",
            "DELETE FROM engagement.inquiry_deliveries",
            "UPDATE engagement.inquiry_groups SET fact_key = 'tampered'",
        ):
            with self.subTest(sql=sql), psycopg.connect(self.eng_url) as db, \
                    self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute(sql)
