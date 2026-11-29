import json
import unittest
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx2 as httpx
from fastapi.testclient import TestClient

from project.services.agent.anthropic_messages import ToolReply
from project.services.agent.app import build_app
from project.services.agent.buyer_chat import redact_sensitive
from project.services.agent.executors import RunMetrics, TransientFailure
from project.services.agent.tests.support import AgentCase
from project.shared.chat_evidence import BUYER_EVIDENCE_PATH


class BuyerChatTests(AgentCase):
    def setUp(self):
        super().setUp()
        self.conv_id = uuid4()
        self.turn_id = uuid4()
        self.claim_token = uuid4()
        self.user_msg_id = uuid4()
        self.reply_msg_id = uuid4()
        self.evidence_status = 200
        self.evidence = {
            "listing_id": str(self.listing),
            "published_revision_id": str(self.revision),
            "property_type": "house",
            "district": "Kandy",
            "town": "Peradeniya",
            "price_basis": "total",
            "entered_price": "15000000.00",
            "currency": "LKR",
            "price_area_unit": None,
            "total_asking_price": "15000000.00",
            "total_derived_from_approximate_area": False,
            "facts": {
                "parking_spaces": {
                    "fact_key": "parking_spaces", "display_name": "Parking spaces",
                    "value_kind": "number", "storage_kind": "dedicated", "state": "known",
                    "value": 2, "source_kind": "seller",
                },
                "covered_parking_spaces": {
                    "fact_key": "covered_parking_spaces",
                    "display_name": "Number of covered parking spaces",
                    "value_kind": "number", "storage_kind": "dedicated", "state": "unknown",
                },
                "access_road_width": {
                    "fact_key": "access_road_width", "display_name": "Access road width",
                    "value_kind": "number", "storage_kind": "versioned", "state": "disputed",
                    "unit": "ft",
                },
            },
            "catalog": [
                {"fact_key": "access_road_width", "display_name": "Access road width",
                 "value_kind": "number", "canonical_unit": None, "storage_kind": "versioned"},
                {"fact_key": "covered_parking_spaces",
                 "display_name": "Number of covered parking spaces",
                 "value_kind": "number", "canonical_unit": None, "storage_kind": "dedicated"},
            ],
        }
        self.history_messages = []
        self.current_answers = {}
        self.claim_state = "claimed"
        self.completed_replay = None
        self.engagement_posts = []
        self.saved_offer = None
        self.confirmation_results = []
        self.decide = Mock(return_value=ToolReply({
            "listing_id": str(self.listing),
            "decision_kind": "answer",
            "cited_fact_keys": ["parking_spaces"],
        }, RunMetrics("claude-haiku-5-5", 120, 24, 15)))
        prior = self.services.transport

        def serve(request):
            path = request.url.path
            offer_path = f"/conversations/{self.conv_id}/inquiry-offers/{self.reply_msg_id}"
            if path == offer_path:
                self.calls.append(request)
                if self.saved_offer is None or request.headers["authorization"] != "Bearer owner":
                    return httpx.Response(404)
                return httpx.Response(200, json=self.saved_offer)
            if path == offer_path + "/confirm":
                self.engagement_posts.append(("confirm", json.loads(request.content)))
                return httpx.Response(200, json=self.confirmation_results.pop(0))
            if path == BUYER_EVIDENCE_PATH.format(listing_id=self.listing):
                self.calls.append(request)
                if self.evidence_status != 200:
                    return httpx.Response(self.evidence_status)
                return httpx.Response(200, json=self.evidence)
            if path == "/conversations/buyer-property":
                self.calls.append(request)
                return httpx.Response(200, json={
                    "id": str(self.conv_id), "listing_id": str(self.listing),
                    "participant_account_id": str(self.owner), "chat_kind": "buyer_property",
                    "created_at": "2026-11-29T00:00:00Z",
                })
            if path == f"/conversations/{self.conv_id}":
                self.calls.append(request)
                if request.headers["authorization"] != "Bearer owner":
                    return httpx.Response(404)
                return httpx.Response(200, json={
                    "conversation": {"id": str(self.conv_id), "listing_id": str(self.listing),
                                     "participant_account_id": str(self.owner), "chat_kind": "buyer_property",
                                     "created_at": "2026-11-29T00:00:00Z"},
                    "messages": self.history_messages,
                    "latest_turn": None,
                })
            if path == f"/conversations/{self.conv_id}/turns/claim":
                body = json.loads(request.content)
                self.engagement_posts.append(("claim", body))
                if self.claim_state == "completed" and self.completed_replay is not None:
                    return httpx.Response(200, json=self.completed_replay)
                return httpx.Response(200, json={
                    "state": "claimed",
                    "conversation_id": str(self.conv_id),
                    "claim_token": str(self.claim_token),
                    "turn": {"id": str(self.turn_id), "conversation_id": str(self.conv_id),
                             "client_action_id": body["client_action_id"], "status": "running",
                             "attempt_no": 1, "failure_code": None,
                             "created_at": "2026-11-29T00:00:00Z", "finished_at": None},
                    "user_message": {"id": str(self.user_msg_id), "conversation_id": str(self.conv_id),
                                     "turn_id": str(self.turn_id), "sequence_no": len(self.history_messages) + 1,
                                     "message_kind": "user_text", "body": body["user_text"],
                                     "reply_actions": None, "created_at": "2026-11-29T00:00:00Z"},
                    "reply_message": None,
                    "recent_messages": self.history_messages,
                    "current_answers": self.current_answers,
                })
            if path == f"/conversations/{self.conv_id}/turns/{self.turn_id}/complete":
                body = json.loads(request.content)
                self.engagement_posts.append(("complete", body))
                return httpx.Response(200, json={
                    "turn": {"id": str(self.turn_id), "conversation_id": str(self.conv_id),
                             "client_action_id": str(uuid4()), "status": "completed",
                             "attempt_no": 1, "failure_code": None,
                             "created_at": "2026-11-29T00:00:00Z", "finished_at": "2026-11-29T00:00:01Z"},
                    "user_message": {"id": str(self.user_msg_id), "conversation_id": str(self.conv_id),
                                     "turn_id": str(self.turn_id), "sequence_no": len(self.history_messages) + 1,
                                     "message_kind": "user_text", "body": "Q",
                                     "reply_actions": None, "created_at": "2026-11-29T00:00:00Z"},
                    "reply_message": {"id": str(self.reply_msg_id), "conversation_id": str(self.conv_id),
                                      "turn_id": str(self.turn_id), "sequence_no": len(self.history_messages) + 2,
                                      "message_kind": "agent_reply", "body": body["reply_body"],
                                      "reply_actions": body["reply_actions"],
                                      "created_at": "2026-11-29T00:00:01Z"},
                })
            if path == f"/conversations/{self.conv_id}/turns/{self.turn_id}/fail":
                body = json.loads(request.content)
                self.engagement_posts.append(("fail", body))
                return httpx.Response(200, json={
                    "id": str(self.turn_id), "conversation_id": str(self.conv_id),
                    "client_action_id": str(uuid4()), "status": "failed", "attempt_no": 1,
                    "failure_code": body["failure_code"], "created_at": "2026-11-29T00:00:00Z",
                    "finished_at": "2026-11-29T00:00:01Z",
                })
            if path.startswith("/conversations/"):
                return httpx.Response(404)
            return prior.handle_request(request)

        self.services.transport = httpx.MockTransport(serve)
        self.client = self.enterContext(TestClient(build_app(
            self.settings, self.authentication, self.services, decide_chat=self.decide)))

    def _turn(self, message="Does it have parking?", *, action_id=None, headers=None, conv_id=None):
        return self.client.post(f"/buyer/chats/{conv_id or self.conv_id}/turns", json={
            "listing_id": str(self.listing),
            "client_action_id": str(action_id or uuid4()),
            "message": message,
        }, headers=self.headers if headers is None else headers)

    def test_confirm_saved_offer_rechecks_catalog_after_concurrent_registration(self):
        path = f"/buyer/chats/{self.conv_id}/inquiry-offers/{self.reply_msg_id}/confirm"
        request = {"action_id": str(uuid4())}
        registered = "truck_turning_space"
        offer_key = "turn_large_truck_behind_gate"
        self.saved_offer = {"listing_id": str(self.listing), "offer": {
            "action_kind": "offer_inquiry", "fact_key": offer_key, "key_status": "proposed",
            "question_summary": "Can a large truck turn inside the gate?",
            "proposed_definition": {"display_name": "Large truck turning space", "value_kind": "boolean",
                                    "applicable_property_types": ["house"]},
        }}
        confirmation = {"outcome": "confirmed", "inquiry_id": str(uuid4()), "status": "pending"}
        self.confirmation_results = [{"outcome": "catalog_changed"}, confirmation]

        def resolve(_payload, evidence, _history, _question):
            has_match = any(entry.fact_key == registered for entry in evidence.catalog)
            if not has_match:
                self.evidence["catalog"].append({"fact_key": registered, "display_name": "Truck turning space",
                                                 "storage_kind": "versioned", "value_kind": "boolean"})
            return ToolReply({"listing_id": str(self.listing), "decision_kind": "offer_inquiry",
                              "key_status": "existing" if has_match else "proposed",
                              "fact_key": registered if has_match else offer_key}, RunMetrics("fixture", 1, 1, 1))

        self.decide.side_effect = resolve
        response = self.client.post(path, json=request, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), confirmation)
        self.assertEqual(self.decide.call_count, 2)
        first, second = [body for kind, body in self.engagement_posts if kind == "confirm"]
        self.assertEqual(first["resolution"]["fact_key"], offer_key)
        self.assertEqual(second["resolution"]["fact_key"], registered)
        self.assertIn(registered, second["resolution"]["catalog_keys"])
        self.assertEqual(first["action_id"], second["action_id"])

        self.saved_offer["inquiry"] = {"inquiry_id": confirmation["inquiry_id"], "status": "pending"}
        self.confirmation_results = [confirmation]
        self.assertEqual(self.client.post(path, json=request, headers=self.headers).json(), confirmation)
        self.assertEqual(self.decide.call_count, 2)
        self.assertIsNone(self.engagement_posts[-1][1]["resolution"])

    def test_open_chat_and_followup_uses_fresh_evidence_and_redacts_secrets(self):
        opened = self.client.post("/buyer/chats", json={"listing_id": str(self.listing)}, headers=self.headers)
        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(opened.json()["conversation_id"], str(self.conv_id))

        # Follow-up after parking discussion uses updated fresh evidence + redacts pasted credentials.
        self.history_messages = [
            {"id": str(uuid4()), "conversation_id": str(self.conv_id), "turn_id": str(uuid4()),
             "sequence_no": 1, "message_kind": "user_text", "body": "Does it have parking?",
             "reply_actions": None, "created_at": "2026-11-29T00:00:00Z"},
            {"id": str(uuid4()), "conversation_id": str(self.conv_id), "turn_id": str(uuid4()),
             "sequence_no": 2, "message_kind": "agent_reply", "body": "Parking spaces: 2 (seller-stated).",
             "reply_actions": {"action_kind": "grounded_answer", "cited_fact_keys": ["parking_spaces"]},
             "created_at": "2026-11-29T00:00:01Z"},
        ]
        self.evidence["facts"]["covered_parking_spaces"] = {
            "fact_key": "covered_parking_spaces", "display_name": "Number of covered parking spaces",
            "value_kind": "number", "storage_kind": "dedicated", "state": "known",
            "value": 1, "source_kind": "seller",
        }
        self.decide.return_value = ToolReply({
            "listing_id": str(self.listing), "decision_kind": "answer",
            "cited_fact_keys": ["covered_parking_spaces"],
        }, RunMetrics("claude-haiku-5-5", 140, 20, 12))

        res = self._turn("Is it covered? Bearer super-secret-token sk-ant-secret-key-123")
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers["cache-control"], "no-store")
        reply = res.json()["reply_message"]
        self.assertIn("Number of covered parking spaces: 1 (seller-stated).", reply["body"])
        self.assertEqual(reply["reply_actions"], {
            "action_kind": "grounded_answer", "cited_fact_keys": ["covered_parking_spaces"],
        })

        prompt_payload = self.decide.call_args.args[0]
        self.assertNotIn("super-secret-token", prompt_payload)
        self.assertNotIn("sk-ant-secret-key-123", prompt_payload)
        self.assertIn("Does it have parking?", prompt_payload)
        run = self.row("SELECT * FROM agent.runs WHERE actor_account_id=%s", (self.owner,))
        self.assertEqual((run["workflow"], run["status"], run["conversation_id"], run["turn_id"]),
                         ("buyer_agent", "succeeded", self.conv_id, self.turn_id))
        self.assertNotIn("Is it covered", str(run))
        self.assertNotIn("super-secret-token", str(run))

    def test_foreign_conversation_stops_before_evidence_and_completed_replay_skips_model(self):
        foreign = uuid4()
        self.assertEqual(self._turn(conv_id=foreign).status_code, 404)
        self.assertEqual(self._turn(headers=self.other_headers).status_code, 404)
        self.decide.assert_not_called()
        self.assertNotIn(BUYER_EVIDENCE_PATH.format(listing_id=self.listing),
                         [c.url.path for c in self.calls])

        # Completed replay returns Engagement outcome without calling the model or inserting a run.
        self.claim_state = "completed"
        self.completed_replay = {
            "state": "completed",
            "conversation_id": str(self.conv_id),
            "turn": {"id": str(self.turn_id), "conversation_id": str(self.conv_id),
                     "client_action_id": str(uuid4()), "status": "completed", "attempt_no": 1,
                     "failure_code": None, "created_at": "2026-11-29T00:00:00Z", "finished_at": "2026-11-29T00:00:01Z"},
            "user_message": {"id": str(self.user_msg_id), "conversation_id": str(self.conv_id),
                             "turn_id": str(self.turn_id), "sequence_no": 1, "message_kind": "user_text",
                             "body": "Does it have parking?", "reply_actions": None, "created_at": "2026-11-29T00:00:00Z"},
            "reply_message": {"id": str(self.reply_msg_id), "conversation_id": str(self.conv_id),
                              "turn_id": str(self.turn_id), "sequence_no": 2, "message_kind": "agent_reply",
                              "body": "Parking spaces: 2 (seller-stated).",
                              "reply_actions": {"action_kind": "grounded_answer", "cited_fact_keys": ["parking_spaces"]},
                              "created_at": "2026-11-29T00:00:01Z"},
            "recent_messages": [],
        }
        replay = self._turn("Does it have parking?")
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(replay.json()["reply_message"]["body"], "Parking spaces: 2 (seller-stated).")
        self.decide.assert_not_called()
        self.assertIsNone(self.row("SELECT 1 FROM agent.runs WHERE actor_account_id=%s", (self.owner,)))

    def test_offers_private_intents_and_invalid_output_or_timeout_recovery(self):
        # 1. Disputed/unknown existing key -> offer_inquiry (no inquiry ID).
        self.decide.return_value = ToolReply({
            "listing_id": str(self.listing), "decision_kind": "offer_inquiry",
            "fact_key": "access_road_width", "key_status": "existing",
            "question_summary": "Ask the seller to confirm the access road width.",
        }, RunMetrics("claude-haiku-5-5", 100, 30, 10))
        offer_res = self._turn("How wide is the road?")
        self.assertEqual(offer_res.status_code, 200, offer_res.text)
        actions = offer_res.json()["reply_message"]["reply_actions"]
        self.assertEqual(actions["action_kind"], "offer_inquiry")
        self.assertEqual(actions["key_status"], "existing")
        self.assertNotIn("inquiry_id", actions)

        # 2. Phone and exact location produce distinct typed actions.
        self.decide.return_value = ToolReply({
            "listing_id": str(self.listing), "decision_kind": "request_phone",
        }, RunMetrics("claude-haiku-5-5", 80, 12, 8))
        phone_res = self._turn("Can I get the seller's phone number?")
        self.assertEqual(phone_res.status_code, 200)
        self.assertEqual(phone_res.json()["reply_message"]["reply_actions"]["action_kind"], "request_phone")

        self.decide.return_value = ToolReply({
            "listing_id": str(self.listing), "decision_kind": "request_exact_location",
        }, RunMetrics("claude-haiku-5-5", 80, 12, 8))
        loc_res = self._turn("What is the exact address and GPS pin?")
        self.assertEqual(loc_res.status_code, 200)
        self.assertEqual(loc_res.json()["reply_message"]["reply_actions"]["action_kind"], "request_exact_location")
        self.assertIn("Peradeniya, Kandy", loc_res.json()["reply_message"]["body"])

        # 3. Model citing another listing or unknown/invented key fails validation and fails the turn cleanly.
        for bad in (
            {"listing_id": str(uuid4()), "decision_kind": "answer", "cited_fact_keys": ["parking_spaces"]},
            {"listing_id": str(self.listing), "decision_kind": "answer", "cited_fact_keys": ["access_road_width"]},
            {"listing_id": str(self.listing), "decision_kind": "answer", "cited_fact_keys": ["invented_key"]},
            {"listing_id": str(self.listing), "decision_kind": "offer_inquiry", "fact_key": "phone",
             "key_status": "proposed", "question_summary": "Ask phone",
             "proposed_definition": {"display_name": "Phone", "value_kind": "text",
                                     "applicable_property_types": ["house"]}},
        ):
            self.engagement_posts.clear()
            self.decide.return_value = ToolReply(bad, RunMetrics("claude-haiku-5-5", 50, 10, 5))
            self.assertEqual(self._turn("Bad model output").status_code, 503)
            self.assertEqual([tag for tag, _ in self.engagement_posts], ["claim", "fail"])

        # 4. Provider timeout fails the turn and lets the buyer retry with the same client_action_id.
        action = uuid4()
        self.engagement_posts.clear()
        self.decide.side_effect = TransientFailure("anthropic_unavailable")
        self.assertEqual(self._turn("Is there water?", action_id=action).status_code, 503)
        self.assertEqual(self.engagement_posts[-1], ("fail", {
            "listing_id": str(self.listing), "claim_token": str(self.claim_token),
            "failure_code": "model_unavailable",
        }))
        self.decide.side_effect = None
        self.decide.return_value = ToolReply({
            "listing_id": str(self.listing), "decision_kind": "answer", "cited_fact_keys": ["town"],
        }, RunMetrics("claude-haiku-5-5", 60, 12, 6))
        recovered = self._turn("Is there water?", action_id=action)
        self.assertEqual(recovered.status_code, 200, recovered.text)
        self.assertEqual(redact_sensitive("Bearer abc.def.ghi sk-ant-12345"), "[REDACTED] [REDACTED]")

    def test_current_approved_wording_displays_only_when_matching_property_evidence(self):
        self.evidence["facts"]["access_road_width"] = {
            "fact_key": "access_road_width",
            "display_name": "Access road width",
            "value_kind": "number",
            "storage_kind": "versioned",
            "state": "known",
            "value": "15",
            "unit": "ft",
            "approximate": True,
            "source_kind": "seller",
            "qualifier": "near the gate",
        }
        self.current_answers = {
            "access_road_width": {
                "fact_key": "access_road_width",
                "answer_id": str(uuid4()),
                "applied_revision_id": str(uuid4()),
                "fact_version_id": str(uuid4()),
                "wording": "About 15 feet, near the gate",
                "evidence": {
                    "value": "15",
                    "unit": "ft",
                    "approximate": True,
                    "qualifier": "near the gate",
                    "certainty": None,
                    "source_kind": "seller",
                },
                "shared_at": "2026-11-29T00:00:00Z",
            }
        }
        self.decide.return_value = ToolReply({
            "listing_id": str(self.listing),
            "decision_kind": "answer",
            "cited_fact_keys": ["access_road_width"],
        }, RunMetrics("claude-haiku-5-5", 100, 20, 10))

        matched = self._turn("How wide is the access road?")
        self.assertEqual(matched.status_code, 200, matched.text)
        self.assertIn("Seller answer: About 15 feet, near the gate", matched.json()["reply_message"]["body"])

        # After a later publish changes Property's value to 13 ft, stale current_answers wording is suppressed.
        self.evidence["facts"]["access_road_width"]["value"] = "13"
        self.evidence["facts"]["access_road_width"]["approximate"] = False
        self.evidence["facts"]["access_road_width"]["qualifier"] = None
        superseded = self._turn("How wide is the access road now?")
        self.assertEqual(superseded.status_code, 200, superseded.text)
        body = superseded.json()["reply_message"]["body"]
        self.assertIn("Access road width: 13 ft", body)
        self.assertNotIn("About 15 feet, near the gate", body)
