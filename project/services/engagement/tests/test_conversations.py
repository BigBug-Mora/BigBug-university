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
            db.execute("DELETE FROM engagement.inquiries WHERE listing_id = %s", (self.listing,))
            db.execute("DELETE FROM engagement.inquiry_groups WHERE listing_id = %s", (self.listing,))
            for table in ("buyer_visible_facts", "current_publications", "publications", "showcase_revisions",
                          "listing_revisions"):
                db.execute(f"DELETE FROM property.{table} WHERE listing_id = %s", (self.listing,))
            db.execute("DELETE FROM property.listings WHERE id = %s", (self.listing,))
            if keys := getattr(self, "registered_keys", None):
                db.execute("DELETE FROM property.fact_applicability WHERE fact_key = ANY(%s)", (keys,))
                db.execute("DELETE FROM property.fact_definitions WHERE fact_key = ANY(%s)", (keys,))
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

    def _publish_inquiry_listing(self):
        self.seller = self.client.post("/internal/accounts/resolve", headers=self._headers()).json()["account_id"]
        self.revision = uuid4()
        showcase, publication = uuid4(), uuid4()
        with psycopg.connect(self.owner_url) as db:
            db.execute("""INSERT INTO property.listings (id, seller_account_id, create_action_id)
                          VALUES (%s, %s, gen_random_uuid())""", (self.listing, self.seller))
            db.execute("""INSERT INTO property.listing_revisions
                          (id, listing_id, revision_no, edit_action_id, created_by_account_id, property_type, parking_spaces)
                          VALUES (%s, %s, 1, gen_random_uuid(), %s, 'house', 2)""",
                       (self.revision, self.listing, self.seller))
            db.execute("""INSERT INTO property.showcase_revisions
                          (id, listing_id, source_revision_id, action_id, headline, description)
                          VALUES (%s, %s, %s, gen_random_uuid(), 'Fixture house', 'Fictional inquiry listing')""",
                       (showcase, self.listing, self.revision))
            db.execute("""INSERT INTO property.publications
                          (id, listing_id, listing_revision_id, showcase_id, published_by, action_id)
                          VALUES (%s, %s, %s, %s, %s, gen_random_uuid())""",
                       (publication, self.listing, self.revision, showcase, self.seller))
            db.execute("INSERT INTO property.current_publications VALUES (%s, %s)", (self.listing, publication))

    def _save_offer(self, conversation, question, actions, token=None, listing_id=None):
        listing_id = str(listing_id or self.listing)
        claim = self.client.post(f"/conversations/{conversation}/turns/claim", headers=self._headers(token), json={
            "listing_id": listing_id, "client_action_id": str(uuid4()), "user_text": question,
        })
        self.assertEqual(claim.status_code, 200, claim.text)
        turn = claim.json()
        complete = self.client.post(f"/conversations/{conversation}/turns/{turn['turn']['id']}/complete",
                                    headers=self._headers(token), json={
            "listing_id": listing_id, "claim_token": turn["claim_token"],
            "reply_body": "Would you like me to request this detail?", "reply_actions": actions,
        })
        self.assertEqual(complete.status_code, 200, complete.text)
        return complete.json()["reply_message"]["id"]

    def _confirm_offer(self, conversation, offer, token=None, action_id=None, resolution=None, caller=AGENT):
        return self.client.post(f"/conversations/{conversation}/inquiry-offers/{offer}/confirm",
                                headers=self._headers(token, caller),
                                json={"action_id": str(action_id or uuid4()), "resolution": resolution})

    def _inquiry_groups(self):
        with psycopg.connect(self.owner_url) as db:
            return db.execute("""SELECT g.fact_key, g.status, count(i.id)
                                 FROM engagement.inquiry_groups g JOIN engagement.inquiries i ON i.group_id = g.id
                                 WHERE g.listing_id = %s GROUP BY g.id ORDER BY g.fact_key, g.status""",
                              (self.listing,)).fetchall()

    def _catalog(self):
        with psycopg.connect(self.owner_url) as db:
            rows = db.execute("SELECT fact_key FROM property.fact_applicability WHERE property_type = 'house'")
            return sorted(row[0] for row in rows)

    def test_confirmation_groups_concurrent_buyers_and_recovers_status_in_history(self):
        self._publish_inquiry_listing()
        buyer = self._open().json()["id"]
        other = self._open(token=self.other_token).json()["id"]
        covered = {"action_kind": "offer_inquiry", "key_status": "existing", "fact_key": "covered_parking_spaces"}
        first = self._save_offer(buyer, "How many places are under a roof?", {
            **covered, "question_summary": "Ask for the number of covered parking spaces.",
        })
        second = self._save_offer(other, "Does parking have covered spots?", {
            **covered, "question_summary": "Ask the seller how many spaces are covered.",
        }, self.other_token)
        self.assertEqual(self._inquiry_groups(), [])
        self.assertEqual(self._confirm_offer(buyer, first, token=self.other_token).status_code, 404)
        self.assertEqual(self._confirm_offer(buyer, second).status_code, 404)
        self.assertEqual(self._confirm_offer(buyer, first, caller=FRONTEND).status_code, 403)
        action = uuid4()
        barrier = Barrier(2, timeout=10)

        def confirm(conversation, offer, token):
            barrier.wait()
            response = self._confirm_offer(conversation, offer, token, action_id=action)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(confirm, buyer, first, self.buyer_token)
            two = pool.submit(confirm, other, second, self.other_token)
            first_result, second_result = one.result(), two.result()
        self.assertNotEqual(first_result["inquiry_id"], second_result["inquiry_id"])
        self.assertEqual(self._inquiry_groups(), [("covered_parking_spaces", "pending", 2)])
        self.assertEqual(self._confirm_offer(buyer, first, action_id=action).json(), first_result)
        self.assertEqual(self._confirm_offer(buyer, first).json(), first_result)
        history = self.client.get(f"/conversations/{buyer}", headers=self._headers(caller=FRONTEND))
        self.assertEqual(history.json()["messages"][-1]["inquiry"], {
            "inquiry_id": first_result["inquiry_id"], "status": "pending",
        })

        fresh = self._save_offer(buyer, "Covered parking?", {**covered, "question_summary": "Ask for covered spaces."})
        self.assertEqual(self._confirm_offer(buyer, fresh, action_id=action).status_code, 409)
        with psycopg.connect(self.owner_url) as db:
            db.execute("UPDATE engagement.inquiry_groups SET status = 'declined' WHERE listing_id = %s", (self.listing,))
        self.assertEqual(self._confirm_offer(buyer, first, action_id=action).json()["status"], "declined")
        self.assertEqual(self._confirm_offer(buyer, fresh).status_code, 200)
        self.assertEqual(self._inquiry_groups(), [("covered_parking_spaces", "declined", 2),
                                                  ("covered_parking_spaces", "pending", 1)])

    def test_confirmation_checks_current_evidence_and_rejects_private_or_unpublished_offers(self):
        self._publish_inquiry_listing()
        conversation = self._open().json()["id"]
        private = self._save_offer(conversation, "Can I have a phone number?",
                                   {"action_kind": "request_phone", "request_kind": "phone"})
        self.assertEqual(self._confirm_offer(conversation, private).status_code, 404)
        self.assertEqual(self._confirm_offer(conversation, private, action_id="bad-id").status_code, 422)
        covered = {"action_kind": "offer_inquiry", "key_status": "existing", "fact_key": "covered_parking_spaces",
                   "question_summary": "Ask for the covered parking count."}
        offer = self._save_offer(conversation, "How many spaces are covered?", covered)
        with psycopg.connect(self.owner_url) as db:
            field_revision = uuid4()
            db.execute("""INSERT INTO property.listing_revisions
                          (id, listing_id, revision_no, edit_action_id, created_by_account_id, parent_revision_id,
                           property_type, parking_spaces, covered_parking_spaces)
                          VALUES (%s, %s, 2, gen_random_uuid(), %s, %s, 'house', 2, 0)""",
                       (field_revision, self.listing, self.seller, self.revision))
            db.execute("""INSERT INTO property.buyer_visible_facts (listing_id, fact_key, field_revision_id)
                          VALUES (%s, 'covered_parking_spaces', %s)""", (self.listing, field_revision))
        self.assertEqual(self._confirm_offer(conversation, offer).json(), {"outcome": "available"})
        self.assertEqual(self._inquiry_groups(), [])
        unrelated = self._open(listing_id=self.other_listing).json()["id"]
        wrong_listing_offer = self._save_offer(unrelated, "Covered parking?", covered, listing_id=self.other_listing)
        self.assertEqual(self._confirm_offer(unrelated, wrong_listing_offer).status_code, 404)

    def test_new_fact_catalog_race_reuses_definition_and_rejects_incompatible_collision(self):
        self._publish_inquiry_listing()
        buyer = self._open().json()["id"]
        other = self._open(token=self.other_token).json()["id"]
        turning, entering = f"truck_turning_{uuid4().hex}", f"truck_entry_{uuid4().hex}"
        self.registered_keys = [turning, entering]

        def proposed(key, question, kind="boolean"):
            return {"action_kind": "offer_inquiry", "key_status": "proposed", "fact_key": key,
                    "question_summary": question, "proposed_definition": {
                        "display_name": question, "value_kind": kind, "applicable_property_types": ["house"],
                    }}

        question = "Can a large truck turn inside the gate?"
        one = self._save_offer(buyer, question, proposed(turning, question))
        paraphrase = "Is there room inside the gate to turn a large truck?"
        two = self._save_offer(other, paraphrase, proposed(turning, paraphrase), self.other_token)
        old_catalog = self._catalog()
        barrier = Barrier(2, timeout=10)

        def register(conversation, offer, token):
            barrier.wait()
            action = uuid4()
            result = self._confirm_offer(conversation, offer, token, action,
                                         {"fact_key": turning, "catalog_keys": old_catalog})
            self.assertEqual(result.status_code, 200, result.text)
            outcome = result.json()["outcome"]
            if outcome == "catalog_changed":
                retry = self._confirm_offer(conversation, offer, token, action,
                                            {"fact_key": turning, "catalog_keys": self._catalog(),
                                             "matched_existing": True})
                self.assertEqual(retry.status_code, 200, retry.text)
                self.assertEqual(retry.json()["outcome"], "confirmed")
            return outcome

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(register, buyer, one, self.buyer_token)
            second = pool.submit(register, other, two, self.other_token)
            self.assertEqual({first.result(), second.result()}, {"confirmed", "catalog_changed"})
        collision = self._save_offer(buyer, question, proposed(turning, question, kind="text"))
        rejected = self._confirm_offer(buyer, collision, resolution={
            "fact_key": turning, "catalog_keys": self._catalog(), "matched_existing": True,
        })
        self.assertEqual(rejected.status_code, 409, rejected.text)
        distinct = "Can a large truck enter through the gate?"
        entry_offer = self._save_offer(buyer, distinct, proposed(entering, distinct))
        entry = self._confirm_offer(buyer, entry_offer, resolution={"fact_key": entering, "catalog_keys": self._catalog()})
        self.assertEqual(entry.status_code, 200, entry.text)
        self.assertEqual(self._inquiry_groups(), [(entering, "pending", 1), (turning, "pending", 2)])
        for statement in (
            "UPDATE property.fact_definitions SET display_name = 'unauthorized'",
            "INSERT INTO engagement.inquiry_groups (status) VALUES ('answered')",
        ):
            with psycopg.connect(self.runtime_url) as db, self.assertRaises(psycopg.errors.InsufficientPrivilege):
                db.execute(statement)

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
