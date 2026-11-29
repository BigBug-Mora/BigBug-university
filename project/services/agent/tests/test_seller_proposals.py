import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from project.services.agent.anthropic_messages import StructuredReply
from project.services.agent.executors import RunMetrics
from project.services.agent.tests.test_seller_chat import SellerChatFixture
from project.shared.service_auth import SERVICE_TOKEN_HEADER


class ProviderFixture:
    def __init__(self, indices):
        self.indices = indices
        self.payloads = []

    async def structured(self, system, content, schema, checkpoint):
        self.payloads.append(content)
        return StructuredReply(json.dumps({"indices": self.indices}), RunMetrics("fixture", 10, 5, 1))


class SellerProposalTests(SellerChatFixture):
    def setUp(self):
        super().setUp()
        self.use_workflow = True

    def proposal_path(self, proposal, conversation):
        return f"/listings/{proposal['listing_id']}/seller-chat/{conversation}/proposals/{proposal['id']}"

    def decision(self, proposal, conversation, decision="confirm"):
        return self.agent.post(self.proposal_path(proposal, conversation) + "/decision", headers=self.headers,
                               json={"decision": decision})

    def saved_draft(self, listing):
        return self.property.get(f"/listings/{listing}", headers=self.headers | {
            SERVICE_TOKEN_HEADER: "front-property",
        }).json()

    def edit(self, listing, parent, **fields):
        response = self.property.post(f"/listings/{listing}/revisions", headers=self.headers | {
            SERVICE_TOKEN_HEADER: "front-property",
        }, json={"edit_action_id": str(uuid4()), "parent_revision_id": parent,
                 "draft": {"property_type": "house", **fields}})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["revision"]["id"]

    def test_clarification_provenance_and_concurrent_confirmation(self):
        conversation = self.open_chat()
        ambiguous = self.post_turn(conversation, "The main road is roughly 15 feet wide.").json()
        self.assertEqual(ambiguous["follow_up"], "which_road")
        self.assertIsNone(ambiguous["proposal"])
        self.assertIsNone(self.post_turn(conversation, "Roughly 15 feet.").json()["proposal"])
        turn = self.post_turn(conversation, "The access road is roughly fifteen feet.").json()
        proposal = turn["proposal"]
        self.assertEqual(proposal["turn_id"], turn["turn_id"])
        self.assertEqual(proposal["base_revision_id"], self.revision)
        self.assertEqual(proposal["changes"], [{
            "field": "access_road_width", "value": "15", "unit": "ft", "approximate": True,
            "source": "seller", "per_area_unit": None,
        }])
        self.assertEqual(self.saved_draft(self.listing)["revision"]["id"], self.revision)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(lambda _: self.decision(proposal, conversation), range(2))
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.json(), first.json())
        saved = self.saved_draft(self.listing)
        self.assertEqual(saved["revision"]["revision_no"], 2)
        self.assertEqual(saved["revision"]["town"], "42 Fictional Lane")
        self.assertIs(saved["revision"]["vehicle_access"], False)
        self.assertEqual(saved["facts"][0]["source_kind"], "seller")
        self.assertTrue(saved["facts"][0]["approximate"])
        self.assertFalse(saved["facts"][0]["approved_for_public"])

    def test_apartment_and_land_fields_rejection_and_validation(self):
        apartment = self.create_draft(property_type="apartment", bedroom_count=None, bathroom_count=3,
                                      attached_bathroom_count=2)["listing_id"]
        conversation = self.open_chat(apartment)
        result = self.post_turn(conversation, "Floor 0, 0 parking spaces, 1,200 sq ft and no vehicle access.",
                                listing=apartment)
        proposal = result.json()["proposal"]
        changes = {item["field"]: item["value"] for item in proposal["changes"]}
        self.assertEqual(changes, {"parking_spaces": 0, "apartment_floor_no": 0, "floor_area": "1200"})
        uncertain = self.post_turn(conversation, "Parking might fit 2 or 3 parking spaces.", listing=apartment).json()
        self.assertIsNone(uncertain["proposal"])
        self.assertEqual(uncertain["follow_up"], "choose_value")
        invalid = self.post_turn(conversation, "1 parking space and 2 covered parking spaces.", listing=apartment)
        self.assertIsNone(invalid.json()["proposal"])
        bathrooms = self.post_turn(conversation, "Actually, there is 1 bathroom.", listing=apartment)
        self.assertIsNone(bathrooms.json()["proposal"])
        self.assertEqual(self.decision(proposal, conversation, "reject").json()["status"], "rejected")
        self.assertEqual(self.decision(proposal, conversation).status_code, 409)
        self.assertEqual(self.saved_draft(apartment)["revision"]["revision_no"], 1)
        plot = self.create_draft(property_type="land", bedroom_count=None)["listing_id"]
        conversation = self.open_chat(plot)
        result = self.post_turn(conversation, "About twenty-five perches, LKR 2.5 million per perch and we don't have well water.",
                                listing=plot)
        proposal = result.json()["proposal"]
        self.assertEqual({item["field"] for item in proposal["changes"]},
                         {"land_area", "entered_price", "has_well_water"})
        wrong_scope = self.agent.get(self.proposal_path(proposal, self.open_chat()), headers=self.headers)
        self.assertEqual(wrong_scope.status_code, 404)
        self.assertEqual(self.decision(proposal, conversation).status_code, 200)
        saved = self.saved_draft(plot)["revision"]
        self.assertEqual(saved["price_basis"], "per_unit")
        self.assertEqual(saved["price_area_unit"], "perch")
        self.assertEqual(saved["land_area_unit"], "perch")
        self.assertEqual(saved["land_area"], "25.000000")
        self.assertEqual(saved["entered_price"], "2500000.00")
        self.assertTrue(saved["land_area_approximate"])
        self.assertIs(saved["has_well_water"], False)

    def test_stale_proposal_and_lost_save_response(self):
        conversation = self.open_chat()
        first = self.post_turn(conversation, "There are two parking spaces.").json()["proposal"]
        newer = self.edit(self.listing, self.revision, town="Fixture town")
        stale = self.decision(first, conversation)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(stale.json()["status"], "stale")
        self.assertEqual(self.saved_draft(self.listing)["revision"]["id"], newer)
        second = self.post_turn(conversation, "There are two parking spaces.").json()["proposal"]
        self.drop_apply = True
        self.assertEqual(self.decision(second, conversation).status_code, 503)
        applied = self.saved_draft(self.listing)["revision"]["id"]
        newest = self.edit(self.listing, applied, town="Newest fixture town")
        retry = self.decision(second, conversation)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(retry.json()["applied_revision_id"], applied)
        self.assertEqual(self.saved_draft(self.listing)["revision"]["id"], newest)

    def test_model_only_receives_validated_candidates_and_invalid_output_writes_no_revision(self):
        self.provider = ProviderFixture([8])
        conversation = self.open_chat()
        turn = self.post_turn(conversation, "2 parking spaces at The Veranda Residence, yellow gate behind the arch.")
        self.assertEqual(turn.status_code, 503)
        payload = json.loads(self.provider.payloads[0][0]["text"])
        self.assertEqual(set(payload), {"property_type", "candidates"})
        self.assertEqual(payload["candidates"][0]["value"], 2)
        self.assertNotIn("Veranda", json.dumps(payload))
        self.assertEqual(self.saved_draft(self.listing)["revision"]["id"], self.revision)
        self.provider.indices = [1]
        result = self.post_turn(conversation, "There are two parking spaces.").json()
        self.assertEqual(result["proposal"]["changes"][0]["field"], "parking_spaces")
        other = self.agent.post(self.proposal_path(result["proposal"], conversation) + "/decision",
                                headers=self.headers | {"Authorization": self.other}, json={"decision": "confirm"})
        self.assertEqual(other.status_code, 404)
        self.assertEqual(self.saved_draft(self.listing)["revision"]["id"], self.revision)
