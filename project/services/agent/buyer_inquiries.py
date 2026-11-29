"""Refresh the meaning of saved proposed facts before confirming an inquiry."""

import json

from fastapi import HTTPException
from langsmith import tracing_context
from pydantic import ValidationError

from project.shared.inquiries import CatalogResolution, ResolvedInquiryConfirmation

from .buyer_chat import ChatDecision, redact_sensitive
from .executors import ExecutionFailure


def resolve_candidate(decide, evidence, offer):
    if decide is None:
        raise HTTPException(503, "Fact matching unavailable")
    catalog = {fact.fact_key: fact for fact in evidence.catalog}
    question = redact_sensitive(offer.question_summary)
    payload = {
        "listing_id": str(evidence.listing_id),
        "property_type": evidence.property_type,
        "catalog": [fact.model_dump(mode="json") for fact in catalog.values()],
        "known_facts": {key: evidence.facts[key].model_dump(mode="json") for key in catalog
                        if key in evidence.facts and evidence.facts[key].state == "known"},
        "reserved_dedicated_fields": [fact.display_name for key, fact in evidence.facts.items()
                                      if key not in catalog and fact.storage_kind == "dedicated"],
        "question": question,
        "saved_candidate": {
            "fact_key": offer.fact_key,
            **offer.proposed_definition.model_dump(mode="json"),
        },
        "task": "Recheck the saved offer against the catalog. Use the saved candidate key if still new.",
    }
    try:
        with tracing_context(enabled=False):
            decision = ChatDecision.model_validate(decide(json.dumps(payload), evidence, [], question).data)
    except (ExecutionFailure, ValidationError):
        raise HTTPException(503, "Fact matching unavailable") from None
    if decision.listing_id != evidence.listing_id:
        raise HTTPException(503, "Fact matching unavailable")

    key = None
    if decision.decision_kind == "offer_inquiry":
        if decision.key_status == "existing" and decision.fact_key in catalog:
            key = decision.fact_key
        elif decision.key_status == "proposed" and decision.fact_key == offer.fact_key:
            key = offer.fact_key
    elif decision.decision_kind == "answer" and len(decision.cited_fact_keys) == 1:
        cited = decision.cited_fact_keys[0]
        if cited in catalog and cited in evidence.facts and evidence.facts[cited].state == "known":
            key = cited

    if key is None or (key in catalog and catalog[key].value_kind != offer.proposed_definition.value_kind):
        raise HTTPException(409, "Clarify which property fact you want to ask the seller about")
    matched = key in catalog and (decision.decision_kind == "answer" or decision.key_status == "existing")
    return CatalogResolution(fact_key=key, catalog_keys=sorted(catalog), matched_existing=matched)


def confirm_buyer_inquiry(services, decide, actor, conversation_id, offer_id, command):
    saved = services.saved_inquiry_offer(actor, conversation_id, offer_id)
    confirmation = ResolvedInquiryConfirmation(action_id=command.action_id)
    if saved.inquiry is not None or saved.offer.key_status == "existing":
        return services.confirm_inquiry(actor, conversation_id, offer_id, confirmation)

    for _ in range(3):
        evidence = services.buyer_evidence(actor, saved.listing_id)
        confirmation.resolution = resolve_candidate(decide, evidence, saved.offer)
        result = services.confirm_inquiry(actor, conversation_id, offer_id, confirmation)
        if result.outcome != "catalog_changed":
            return result
    raise HTTPException(409, "The fact catalog changed. Retry the inquiry confirmation")
