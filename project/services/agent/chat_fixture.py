"""Deterministic Property Chat model fixture for the disposable acceptance stack."""

from project.shared.chat_evidence import BuyerListingEvidence

from .anthropic_messages import ToolReply
from .executors import RunMetrics


def decide_chat_fixture(prompt_payload: str, evidence: BuyerListingEvidence,
                        recent_messages: list[dict], user_text: str) -> ToolReply:
    lower = user_text.lower()
    listing = str(evidence.listing_id)
    metrics = RunMetrics("fixture", 25, 12, 5)

    if "phone" in lower or "call" in lower or "mobile" in lower:
        return ToolReply({"listing_id": listing, "decision_kind": "request_phone"}, metrics)

    if "exact" in lower or "address" in lower or "pin" in lower or "gps" in lower:
        return ToolReply({"listing_id": listing, "decision_kind": "request_exact_location"}, metrics)

    if "town" in lower or "district" in lower:
        return ToolReply({
            "listing_id": listing, "decision_kind": "answer", "cited_fact_keys": ["town", "district"],
        }, metrics)

    if "covered" in lower:
        prior_text = " ".join(
            (m.get("body") or "").lower() for m in recent_messages if m.get("message_kind") in ("user_text", "agent_reply")
        )
        if "parking" in prior_text or "parking" in lower:
            fact = evidence.facts.get("covered_parking_spaces")
            if fact and fact.state == "known":
                return ToolReply({
                    "listing_id": listing, "decision_kind": "answer", "cited_fact_keys": ["covered_parking_spaces"],
                }, metrics)
            return ToolReply({
                "listing_id": listing, "decision_kind": "offer_inquiry",
                "fact_key": "covered_parking_spaces", "key_status": "existing",
                "question_summary": "Ask the seller how many covered parking spaces are included.",
            }, metrics)

    if "parking" in lower:
        fact = evidence.facts.get("parking_spaces")
        if fact and fact.state == "known":
            return ToolReply({
                "listing_id": listing, "decision_kind": "answer", "cited_fact_keys": ["parking_spaces"],
            }, metrics)

    if "road" in lower or "width" in lower:
        fact = evidence.facts.get("access_road_width")
        if fact and fact.state == "known":
            return ToolReply({
                "listing_id": listing, "decision_kind": "answer", "cited_fact_keys": ["access_road_width"],
            }, metrics)
        return ToolReply({
            "listing_id": listing, "decision_kind": "offer_inquiry",
            "fact_key": "access_road_width", "key_status": "existing",
            "question_summary": "Ask the seller for the access road width in feet or metres.",
        }, metrics)

    if "truck" in lower or "turn" in lower:
        entering = "enter" in lower or "entry" in lower
        key = "truck_gate_entry" if entering else "truck_turning_space"
        label = "Truck entry through gate" if entering else "Truck turning space inside gate"
        summary = ("Ask whether a large truck can enter through the gate." if entering
                   else "Ask whether a large truck can turn inside the gate.")
        fact = evidence.facts.get(key)
        if fact and fact.state == "known":
            return ToolReply({"listing_id": listing, "decision_kind": "answer", "cited_fact_keys": [key]}, metrics)
        if any(entry.fact_key == key for entry in evidence.catalog):
            return ToolReply({"listing_id": listing, "decision_kind": "offer_inquiry", "fact_key": key,
                              "key_status": "existing", "question_summary": summary}, metrics)
        return ToolReply({
            "listing_id": listing, "decision_kind": "offer_inquiry",
            "fact_key": key, "key_status": "proposed",
            "proposed_definition": {
                "display_name": label,
                "value_kind": "boolean",
                "applicable_property_types": [evidence.property_type],
            },
            "question_summary": summary,
        }, metrics)

    return ToolReply({
        "listing_id": listing, "decision_kind": "clarify",
        "clarification_prompt": "Which property detail would you like to confirm for this listing?",
    }, metrics)
