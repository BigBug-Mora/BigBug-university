import asyncio
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from uuid import uuid4

import httpx2 as httpx
import psycopg
from fastapi.testclient import TestClient

from project.services.agent.app import build_app
from project.services.agent.clients import Authentication, Services
from project.services.agent.seller_workflow import SellerReply, preparation_reply
from project.services.engagement.accounts import AccountStore
from project.services.engagement.app import build_app as engagement_app
from project.services.engagement.seller_chat import SellerChatStore
from project.services.property.actor import ActorAuthentication
from project.services.property.app import build_app as property_app
from project.shared.cognito import CognitoVerifier
from project.shared.service_auth import SERVICE_TOKEN_HEADER, ServiceAuthenticator
from project.tests.fixtures.identity_provider import CLIENT_ID, IdentityFixture


class SellerChatFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.identity = cls.enterClassContext(IdentityFixture())

    def setUp(self):
        url = os.environ["ESTATEFLOW_TEST_ENGAGEMENT_DATABASE_URL"]
        self.enterContext(patch.dict(os.environ, ESTATEFLOW_PROPERTY_DATABASE_URL=
                                     os.environ["ESTATEFLOW_TEST_PROPERTY_DATABASE_URL"]))
        self.admin = self.enterContext(psycopg.connect(os.environ["ESTATEFLOW_TEST_MIGRATOR_DATABASE_URL"], autocommit=True))
        verifier = CognitoVerifier(self.identity.issuer, CLIENT_ID, allow_insecure_http=True)
        accounts = AccountStore(url)

        class InquiryProperty:
            def seller_listings(inner, bearer):
                response = self.property.get("/internal/disclosures/seller-listings", headers={
                    "Authorization": bearer, SERVICE_TOKEN_HEADER: "engagement-property",
                })
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()["listings"]

        self.engagement = self.enterContext(TestClient(engagement_app(
            accounts, verifier, ServiceAuthenticator({"agent": "from-agent", "property": "from-property",
                                                       "frontend": "front-engagement"}),
            {"agent", "property"}, SellerChatStore(url), inquiry_property=InquiryProperty(),
        )))

        class Resolver:
            def resolve(inner, bearer):
                return accounts.resolve(verifier.verify_bearer(bearer))

        self.property = self.enterContext(TestClient(property_app(ActorAuthentication(
            verifier, ServiceAuthenticator({"frontend": "front-property", "agent": "agent-property",
                                            "engagement": "engagement-property"}), Resolver(),
        ))))
        self.drop_finish = False
        self.drop_apply = False
        self.contexts = []
        self.entered = Event()
        self.release = Event()
        self.block = False
        self.fail = False
        self.use_workflow = False
        self.provider = None

        def forward(request):
            target = self.engagement if request.url.host == "engagement" else self.property
            response = target.request(request.method, request.url.raw_path.decode(),
                                      headers=dict(request.headers), content=request.content)
            if self.drop_finish and request.url.path.endswith("/finish"):
                self.drop_finish = False
                raise httpx.ReadError("fixture lost the committed response")
            if self.drop_apply and request.url.path.endswith("/apply"):
                self.drop_apply = False
                raise httpx.ReadError("fixture lost the committed Property reply")
            return httpx.Response(response.status_code, content=response.content)

        async def reply(context, text, follow_up):
            self.contexts.append(context)
            if self.use_workflow:
                return await preparation_reply(context, text, follow_up, provider=self.provider)
            self.entered.set()
            if self.block:
                await asyncio.to_thread(self.release.wait, 6)
            if self.fail:
                raise RuntimeError("fixture handler failed")
            return SellerReply("Describe the rooms and access.")

        services = Services("http://engagement", "http://property", "from-agent", "agent-property",
                            httpx.MockTransport(forward))
        auth = Authentication(verifier, ServiceAuthenticator({"frontend": "front-agent"}), services)
        self.agent = self.enterContext(TestClient(build_app(None, auth, services, seller_reply=reply)))
        self.owner = f"Bearer {self.identity.token(str(uuid4()))}"
        self.other = f"Bearer {self.identity.token(str(uuid4()))}"
        self.headers = {"Authorization": self.owner, SERVICE_TOKEN_HEADER: "front-agent"}
        draft = self.create_draft()
        self.listing = draft["listing_id"]
        self.revision = draft["revision"]["id"]
        self.base = f"/listings/{self.listing}/seller-chat"

    def create_draft(self, **fields):
        response = self.property.post("/listings", headers={
            "Authorization": self.owner, SERVICE_TOKEN_HEADER: "front-property",
        }, json={"create_action_id": str(uuid4()), "draft": {
            "property_type": "house", "bedroom_count": 0, "vehicle_access": False,
            "town": "42 Fictional Lane", **fields,
        }})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def open_chat(self, listing=None):
        base = self.base if listing is None else f"/listings/{listing}/seller-chat"
        response = self.agent.post(base, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["conversation_id"]

    def post_turn(self, conversation, text="There is no vehicle access.", *, action=None, listing=None):
        base = self.base if listing is None else f"/listings/{listing}/seller-chat"
        return self.agent.post(f"{base}/{conversation}/turns", headers=self.headers,
                               json={"client_action_id": action or str(uuid4()), "text": text})


class SellerChatTests(SellerChatFixture):

    def test_inquiry_inbox_and_answer_review_through_service_boundaries(self):
        conversation = self.open_chat()
        seller, = self.admin.execute(
            "SELECT participant_account_id FROM engagement.conversations WHERE id=%s", (conversation,),
        ).fetchone()
        buyer_account = self.engagement.post("/internal/accounts/resolve", headers={
            "Authorization": self.other, SERVICE_TOKEN_HEADER: "from-agent",
        }).json()["account_id"]
        buyer_chat, road, parking = uuid4(), uuid4(), uuid4()
        self.admin.execute("""INSERT INTO engagement.conversations
                            (id, listing_id, participant_account_id, chat_kind)
                            VALUES (%s,%s,%s,'buyer_property')""", (buyer_chat, self.listing, buyer_account))
        for group, fact, question in (
            (road, "access_road_width", "How wide is the access road?"),
            (parking, "covered_parking_spaces", "How many parking spaces are covered?"),
        ):
            self.admin.execute("INSERT INTO engagement.inquiry_groups (id, listing_id, fact_key) VALUES (%s,%s,%s)",
                               (group, self.listing, fact))
            self.admin.execute("""INSERT INTO engagement.inquiries
                                (id, listing_id, group_id, buyer_conversation_id, confirmation_action_id, original_question)
                                VALUES (%s,%s,%s,%s,%s,%s)""",
                               (uuid4(), self.listing, group, buyer_chat, uuid4(), question))
        inbox = "/internal/seller-inquiries"
        frontend = {"Authorization": self.owner, SERVICE_TOKEN_HEADER: "front-engagement"}
        owned = self.engagement.get(inbox, headers=frontend).json()
        self.assertEqual({row["id"] for row in owned}, {str(road), str(parking)})
        self.assertTrue(all(row["request_count"] == 1 and "buyer_conversation_id" not in row for row in owned))
        self.assertEqual(self.engagement.get(inbox, headers=frontend | {"Authorization": self.other}).json(), [])
        self.assertEqual(self.engagement.get(inbox, params={"listing_id": self.listing}, headers=frontend | {
            "Authorization": self.other,
        }).status_code, 404)

        chat_path = f"{self.base}/{conversation}/answer-proposals"
        parking_path = f"/listings/{self.listing}/inquiry-groups/{parking}/answer-proposals"
        wrong_road = self.agent.post(chat_path, headers=self.headers, json={
            "action_id": str(uuid4()), "group_id": str(road), "text": "The main road is 15 feet wide.",
        })
        self.assertIn("access road or the main road", wrong_road.json()["clarification"])
        negated_width = self.agent.post(chat_path, headers=self.headers, json={
            "action_id": str(uuid4()), "group_id": str(road), "text": "The access road is not 15 feet wide.",
        })
        self.assertIn("clarification", negated_width.json())
        yes = self.agent.post(parking_path, headers=self.headers, json={"action_id": str(uuid4()), "text": "Yes"})
        self.assertIn("count", yes.json()["clarification"])
        request = {"action_id": str(uuid4()), "group_id": str(road), "text": "About 15 feet, near the gate"}
        result = self.agent.post(chat_path, headers=self.headers, json=request)
        self.assertEqual(result.status_code, 200, result.text)
        proposal = result.json()
        self.assertEqual(proposal["wording"], request["text"])
        self.assertEqual(proposal["evidence"], {
            "value": "15", "unit": "ft", "approximate": True, "qualifier": "near the gate",
            "certainty": None, "source_kind": "seller",
        })
        self.assertEqual(self.agent.post(chat_path, headers=self.headers, json=request).json(), proposal)
        self.assertEqual(self.agent.post(chat_path, headers=self.headers, json=request | {
            "text": "About 16 feet",
        }).status_code, 409)
        self.assertEqual(self.agent.get(f"{self.base}/{conversation}", headers=self.headers).json()["messages"][-1]
                         ["answer_proposal_id"], proposal["id"])
        self.assertEqual(self.engagement.get(f"{inbox}/{self.listing}/proposals/{proposal['id']}",
                                             headers=frontend).json(), proposal)
        self.assertEqual(self.engagement.get(f"{inbox}/{self.listing}/groups/{road}",
                                             headers=frontend).json()["latest_proposal_id"], proposal["id"])
        draft_before, = self.admin.execute("SELECT current_draft_revision_id FROM property.listings WHERE id=%s",
                                           (self.listing,)).fetchone()
        self.assertEqual(str(draft_before), self.revision)
        self.assertEqual(self.admin.execute("SELECT count(*) FROM property.buyer_visible_facts WHERE listing_id=%s",
                                            (self.listing,)).fetchone()[0], 0)
        self.assertEqual(self.admin.execute("SELECT status FROM engagement.inquiry_groups WHERE id=%s",
                                            (road,)).fetchone()[0], "pending")
        state = self.admin.execute("SELECT source_account_id, unit, approximate FROM property.fact_versions WHERE id=%s",
                                   (proposal["fact_version_id"],)).fetchone()
        self.assertEqual(state, (seller, "ft", True))

        count = self.agent.post(parking_path, headers=self.headers, json={
            "action_id": str(uuid4()), "text": "two covered spaces",
        })
        self.assertEqual(count.status_code, 200, count.text)
        self.assertEqual(count.json()["evidence"]["value"], 2)
        self.assertIsNone(count.json()["fact_version_id"])
        correction = self.agent.post(chat_path, headers=self.headers, json={
            "action_id": str(uuid4()), "fact_key": "access_road_width", "text": "16 metres",
        })
        self.assertEqual(correction.status_code, 200, correction.text)
        self.assertIsNone(correction.json()["group_id"])
        self.assertNotEqual(correction.json()["fact_version_id"], proposal["fact_version_id"])
        invalid = self.engagement.post(f"{inbox}/{self.listing}/proposals", headers={
            "Authorization": self.owner, SERVICE_TOKEN_HEADER: "from-agent",
        }, json={
            "action_id": str(uuid4()), "group_id": str(road), "reviewed_revision_id": self.revision,
            "fact_key": "access_road_width", "wording": "15 acres", "evidence": {"value": "15", "unit": "acre"},
        })
        self.assertEqual(invalid.status_code, 422, invalid.text)

    def test_lost_completion_response_replays_and_history_is_paginated(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: self.open_chat(), range(2)))
        self.assertEqual(first, second)
        action = str(uuid4())
        self.drop_finish = True
        self.assertEqual(self.post_turn(first, action=action).status_code, 503)
        replay = self.post_turn(first, action=action)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json(), self.post_turn(first, action=action).json())
        self.assertEqual(self.post_turn(first, "Different input", action=action).status_code, 409)
        self.assertEqual(len(self.contexts), 1)
        context = self.contexts[0]
        self.assertEqual(str(context.revision_id), self.revision)
        self.assertIs(context.facts["vehicle_access"].value, False)
        self.assertEqual(context.facts["bedroom_count"].value, 0)
        self.assertEqual(context.facts["parking_spaces"].state, "unknown")
        self.assertNotIn("Fictional Lane", context.model_dump_json())
        for _ in range(4):
            self.assertEqual(self.post_turn(first, "The price is 25000000.").status_code, 200)
        path = f"{self.base}/{first}"
        page = self.agent.get(path, headers=self.headers)
        self.assertEqual(page.headers["cache-control"], "no-store")
        self.assertEqual([m["sequence_no"] for m in page.json()["messages"]], list(range(3, 11)))
        older = self.agent.get(path, headers=self.headers, params={"before": page.json()["next_before"]}).json()
        self.assertIsNone(older["next_before"])
        self.assertEqual([m["kind"] for m in older["messages"]], ["user_text", "agent_reply"])
        self.assertEqual(older["messages"][-1]["turn_id"], replay.json()["turn_id"])

    def test_owner_listing_kind_caller_and_private_input(self):
        conversation = self.open_chat()
        other_listing = self.create_draft()["listing_id"]
        path = f"{self.base}/{conversation}"
        self.assertEqual(self.agent.get(path, headers=self.headers | {"Authorization": self.other}).status_code, 404)
        self.assertEqual(self.agent.get(path, headers=self.headers | {SERVICE_TOKEN_HEADER: "from-agent"}).status_code, 401)
        self.assertEqual(self.post_turn(conversation, listing=other_listing).status_code, 404)
        internal = f"/internal{path}"
        self.assertEqual(self.engagement.get(internal, headers=self.headers | {
            SERVICE_TOKEN_HEADER: "from-property",
        }).status_code, 403)
        account = self.admin.execute(
            "SELECT participant_account_id FROM engagement.conversations WHERE id=%s", (conversation,),
        ).fetchone()[0]
        buyer_chat = uuid4()
        self.admin.execute(
            "INSERT INTO engagement.conversations (id, listing_id, participant_account_id, chat_kind) "
            "VALUES (%s,%s,%s,'buyer_property')", (buyer_chat, self.listing, account),
        )
        self.assertEqual(self.agent.get(f"{self.base}/{buyer_chat}", headers=self.headers).status_code, 404)
        for text in ("+94 77 123 4567.", "42 Fictional Lane", "6.9271, 79.8612"):
            response = self.post_turn(conversation, text)
            self.assertEqual(response.status_code, 422)
            self.assertIn("protected listing editor", response.text)
            self.assertNotIn(text, response.text)
        malformed = self.agent.post(f"{path}/turns", headers=self.headers,
                                    json={"client_action_id": "private fixture", "text": "private fixture"})
        self.assertEqual(malformed.status_code, 422)
        self.assertNotIn("private fixture", malformed.text)
        too_large = self.post_turn(conversation, "x" * 17_000)
        self.assertEqual(too_large.status_code, 413)
        self.assertEqual(self.agent.get(path, headers=self.headers).json()["messages"], [])
        self.assertEqual(self.contexts, [])
        with psycopg.connect(os.environ["ESTATEFLOW_TEST_PROPERTY_DATABASE_URL"]) as db:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute("SELECT id FROM engagement.conversations")

    def test_expired_attempt_is_fenced_and_failed_turn_can_retry(self):
        conversation = self.open_chat()
        action = str(uuid4())
        self.block = True
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.post_turn, conversation, action=action)
            try:
                self.assertTrue(self.entered.wait(3))
                running = self.post_turn(conversation, action=action)
                self.assertEqual(running.status_code, 202, running.text)
                self.assertNotIn("claim_token", running.json())
                self.assertEqual(self.post_turn(conversation).status_code, 409)
                self.admin.execute("UPDATE engagement.turns SET claim_expires_at=clock_timestamp()-interval '1 second' "
                                   "WHERE id=%s", (running.json()["turn_id"],))
                self.block = False
                recovered = self.post_turn(conversation, action=action)
                self.assertEqual(recovered.status_code, 200, recovered.text)
            finally:
                self.release.set()
            self.assertEqual(first.result().status_code, 409)
        self.assertEqual(recovered.json()["turn_id"], running.json()["turn_id"])
        new_action = str(uuid4())
        self.fail = True
        self.assertEqual(self.post_turn(conversation, action=new_action).status_code, 503)
        self.fail = False
        self.assertEqual(self.post_turn(conversation, action=new_action).status_code, 200)
        messages = self.agent.get(f"{self.base}/{conversation}", headers=self.headers).json()["messages"]
        self.assertEqual([m["sequence_no"] for m in messages], [1, 2, 3, 4])

    def test_new_submission_supersedes_expired_turn(self):
        conversation = self.open_chat()
        path = f"/internal{self.base}/{conversation}/turns"
        action = str(uuid4())
        internal_headers = self.headers | {SERVICE_TOKEN_HEADER: "from-agent"}
        response = self.engagement.post(path, headers=internal_headers, json={
            "client_action_id": action, "text": "There is no vehicle access.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        claim = response.json()
        self.admin.execute("UPDATE engagement.turns SET claim_expires_at=clock_timestamp()-interval '1 second' "
                           "WHERE id=%s", (claim["turn_id"],))
        self.assertEqual(self.post_turn(conversation, "There are two bedrooms.").status_code, 200)
        self.assertEqual(self.post_turn(conversation, action=action).status_code, 409)
        late = self.engagement.post(f"{path}/{claim['turn_id']}/finish", headers=internal_headers,
                                    json={"claim_token": claim["claim_token"], "reply": "Stale reply"})
        self.assertEqual(late.status_code, 409)
        messages = self.agent.get(f"{self.base}/{conversation}", headers=self.headers).json()["messages"]
        self.assertEqual([(m["sequence_no"], m["turn_status"]) for m in messages],
                         [(1, "failed"), (2, "completed"), (3, "completed")])
