from concurrent.futures import ThreadPoolExecutor
import os
from threading import Barrier
import unittest
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import psycopg

from project.services.engagement.accounts import AccountStore
from project.services.engagement.app import build_app
from project.services.engagement.conversations import ConversationStore
from project.shared.cognito import CognitoVerifier
from project.shared.service_auth import SERVICE_TOKEN_HEADER, ServiceAuthenticator
from project.tests.fixtures.identity_provider import CLIENT_ID, IdentityFixture


FRONTEND = "fixture-frontend-to-engagement"
PROPERTY = "fixture-property-to-engagement"
AGENT = "fixture-agent-to-engagement"


class ConversationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime_url = os.environ["ESTATEFLOW_TEST_ENGAGEMENT_DATABASE_URL"]
        cls.owner_url = os.environ["ESTATEFLOW_TEST_MIGRATOR_DATABASE_URL"]
        cls.identities = cls.enterClassContext(IdentityFixture())

    def setUp(self):
        self.buyer_sub = f"buyer-{uuid4()}"
        self.other_sub = f"other-{uuid4()}"
        self.listing = uuid4()
        self.other_listing = uuid4()
        self.client = self.enterContext(TestClient(build_app(
            AccountStore(self.runtime_url),
            CognitoVerifier(self.identities.issuer, CLIENT_ID, allow_insecure_http=True),
            ServiceAuthenticator({"frontend": FRONTEND, "property": PROPERTY, "agent": AGENT}),
            {"frontend", "property", "agent"},
            ConversationStore(self.runtime_url),
        )))
        self.buyer_token = self.identities.token(self.buyer_sub)
        self.other_token = self.identities.token(self.other_sub)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        with psycopg.connect(self.owner_url) as db:
            ids = [row[0] for row in db.execute(
                "SELECT id FROM account.accounts WHERE cognito_subject IN (%s, %s)",
                (self.buyer_sub, self.other_sub),
            ).fetchall()]
            if ids:
                convs = [row[0] for row in db.execute(
                    "SELECT id FROM engagement.conversations WHERE participant_account_id = ANY(%s)",
                    (ids,),
                ).fetchall()]
                if convs:
                    db.execute("DELETE FROM engagement.messages WHERE conversation_id = ANY(%s)", (convs,))
                    db.execute("DELETE FROM engagement.turns WHERE conversation_id = ANY(%s)", (convs,))
                    db.execute("DELETE FROM engagement.conversations WHERE id = ANY(%s)", (convs,))
                db.execute("DELETE FROM account.accounts WHERE id = ANY(%s)", (ids,))

    def _headers(self, token=None, caller=AGENT):
        return {"Authorization": f"Bearer {token or self.buyer_token}", SERVICE_TOKEN_HEADER: caller}

    def _open(self, listing_id=None, token=None, caller=AGENT):
        return self.client.post("/conversations/buyer-property",
                                json={"listing_id": str(listing_id or self.listing)},
                                headers=self._headers(token, caller))

    def test_concurrent_opens_resolve_one_conversation_and_runtime_grants_are_scoped(self):
        barrier = Barrier(8, timeout=10)

        def open_one(_):
            barrier.wait()
            resp = self._open()
            self.assertEqual(resp.status_code, 200, resp.text)
            self.assertEqual(resp.headers.get("cache-control"), "no-store")
            return resp.json()["id"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = set(pool.map(open_one, range(8)))
        self.assertEqual(len(ids), 1)
        conv_id = next(iter(ids))

        # Frontend can read history, cannot open/claim/complete; Property cannot read history.
        self.assertEqual(self._open(caller=FRONTEND).status_code, 403)
        self.assertEqual(self.client.get(f"/conversations/{conv_id}", headers=self._headers(caller=FRONTEND)).status_code, 200)
        self.assertEqual(self.client.get(f"/conversations/{conv_id}", headers=self._headers(caller=PROPERTY)).status_code, 403)

        # Other account, wrong listing, or seller_listing chat_kind are rejected with 404.
        self.assertEqual(self.client.get(f"/conversations/{conv_id}", headers=self._headers(self.other_token, FRONTEND)).status_code, 404)
        self.assertEqual(self.client.get(f"/conversations/{conv_id}?listing_id={self.other_listing}",
                                         headers=self._headers(caller=FRONTEND)).status_code, 404)
        seller_conv = uuid4()
        buyer_acc = self.client.post("/internal/accounts/resolve", headers=self._headers()).json()["account_id"]
        with psycopg.connect(self.owner_url) as db:
            db.execute(
                "INSERT INTO engagement.conversations (id, listing_id, participant_account_id, chat_kind) VALUES (%s,%s,%s,'seller_listing')",
                (seller_conv, self.listing, buyer_acc),
            )
        self.assertEqual(self.client.get(f"/conversations/{seller_conv}", headers=self._headers(caller=FRONTEND)).status_code, 404)

        # Runtime role cannot delete/update messages or tamper with turn identity columns.
        for sql in (
            "DELETE FROM engagement.messages",
            "DELETE FROM engagement.conversations",
            "UPDATE engagement.messages SET body = 'tampered'",
            "UPDATE engagement.turns SET client_action_id = gen_random_uuid()",
        ):
            with self.subTest(sql=sql), psycopg.connect(self.runtime_url) as db, \
                    self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute(sql)

    def test_duplicate_replay_conflicting_action_and_lost_response_recovery(self):
        conv_id = self._open().json()["id"]
        action_id = str(uuid4())
        claim = self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": action_id, "user_text": "How many parking spaces?",
        })
        self.assertEqual(claim.status_code, 200, claim.text)
        c_data = claim.json()
        self.assertEqual(c_data["state"], "claimed")
        self.assertEqual(c_data["user_message"]["sequence_no"], 1)

        # Concurrent/in-flight duplicate while still running returns 409; different text also returns 409.
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": action_id, "user_text": "How many parking spaces?",
        }).status_code, 409)
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": action_id, "user_text": "Different question",
        }).status_code, 409)

        # Competing new turn while active turn is running returns 409.
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": str(uuid4()), "user_text": "Is it covered?",
        }).status_code, 409)

        # Complete the turn atomically with typed offer metadata.
        offer = {"action_kind": "offer_inquiry", "fact_key": "covered_parking_spaces", "key_status": "existing",
                 "question_summary": "Ask how many parking spaces are covered."}
        done = self.client.post(f"/conversations/{conv_id}/turns/{c_data['turn']['id']}/complete", headers=self._headers(), json={
            "listing_id": str(self.listing), "claim_token": c_data["claim_token"],
            "reply_body": "Parking spaces: 2. Covered count is unknown.", "reply_actions": offer,
        })
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json()["reply_message"]["sequence_no"], 2)

        # Lost response replay: re-claiming the same action returns completed outcome without duplicating messages.
        replay = self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": action_id, "user_text": "How many parking spaces?",
        })
        self.assertEqual(replay.status_code, 200)
        r_data = replay.json()
        self.assertEqual(r_data["state"], "completed")
        self.assertEqual(r_data["reply_message"]["reply_actions"], offer)

        # Reusing completed action with different text returns 409.
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": action_id, "user_text": "Changed text",
        }).status_code, 409)

        # History reload returns exact sequence 1, 2.
        hist = self.client.get(f"/conversations/{conv_id}?listing_id={self.listing}", headers=self._headers(caller=FRONTEND))
        self.assertEqual(hist.status_code, 200)
        self.assertEqual([(m["sequence_no"], m["message_kind"]) for m in hist.json()["messages"]],
                         [(1, "user_text"), (2, "agent_reply")])

    def test_expired_claim_recovery_fencing_and_failed_turn_recovery(self):
        conv_id = self._open().json()["id"]
        first_action = str(uuid4())
        c1 = self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": first_action, "user_text": "Question 1",
        }).json()

        # Simulate claim lease expiration.
        with psycopg.connect(self.owner_url) as db:
            db.execute("UPDATE engagement.turns SET claim_expires_at = now() - interval '5 seconds' WHERE id = %s",
                       (c1["turn"]["id"],))

        # Recover same action with a fresh claim token; old holder cannot complete.
        c1_recovered = self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": first_action, "user_text": "Question 1",
        })
        self.assertEqual(c1_recovered.status_code, 200, c1_recovered.text)
        c1_new = c1_recovered.json()
        self.assertNotEqual(c1_new["claim_token"], c1["claim_token"])
        self.assertEqual(c1_new["turn"]["attempt_no"], 2)
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/{c1['turn']['id']}/complete",
                                          headers=self._headers(), json={
            "listing_id": str(self.listing), "claim_token": c1["claim_token"], "reply_body": "Stale reply",
        }).status_code, 409)

        # Fail explicitly, then expire & supersede with a second turn; old action cannot be retried out of order.
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/{c1['turn']['id']}/fail",
                                          headers=self._headers(), json={
            "listing_id": str(self.listing), "claim_token": c1_new["claim_token"], "failure_code": "provider_timeout",
        }).status_code, 200)

        # Recover failed latest turn with same action, then let it expire and be superseded by Question 2.
        c1_retry = self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": first_action, "user_text": "Question 1",
        }).json()
        with psycopg.connect(self.owner_url) as db:
            db.execute("UPDATE engagement.turns SET claim_expires_at = now() - interval '5 seconds' WHERE id = %s",
                       (c1_retry["turn"]["id"],))

        second_action = str(uuid4())
        c2 = self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": second_action, "user_text": "Question 2",
        })
        self.assertEqual(c2.status_code, 200, c2.text)
        c2_data = c2.json()
        self.assertEqual(c2_data["user_message"]["sequence_no"], 2)
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/{c1_retry['turn']['id']}/complete",
                                          headers=self._headers(), json={
            "listing_id": str(self.listing), "claim_token": c1_retry["claim_token"], "reply_body": "Out of order",
        }).status_code, 409)
        self.assertEqual(self.client.post(f"/conversations/{conv_id}/turns/claim", headers=self._headers(), json={
            "listing_id": str(self.listing), "client_action_id": first_action, "user_text": "Question 1",
        }).status_code, 409)

        done2 = self.client.post(f"/conversations/{conv_id}/turns/{c2_data['turn']['id']}/complete",
                                 headers=self._headers(), json={
            "listing_id": str(self.listing), "claim_token": c2_data["claim_token"], "reply_body": "Answer 2",
        })
        self.assertEqual(done2.status_code, 200)
        self.assertEqual(done2.json()["reply_message"]["sequence_no"], 3)
