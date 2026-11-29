"""Bounded seller preparation. Model output selects locally grounded facts."""

import json
import logging
import os
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import Field, StrictInt

from project.shared.seller_chat import Preparation
from project.shared.seller_proposals import Change, FollowUp, ProposedChanges, SellerModel

from .anthropic_messages import AnthropicMessages
from .seller_evidence import changes_in


LOGGER = logging.getLogger(__name__)
FIRST_QUESTION = {
    "house": ("bedroom_count", "How many bedrooms does the house have? You can also describe floor area and parking."),
    "apartment": ("apartment_floor_no", "Which floor is the apartment on? You can also describe the unit area and parking."),
    "land": ("land_area", "What is the plot area and unit? You can also tell me about road access and utilities."),
}
SYSTEM = (
    "Select the useful seller-provided changes from the numbered candidates for the given property type. "
    "Return only candidate indices from the provided list. The server established their values and qualifiers. "
    "Select related changes together, such as a total and its included count. Use an empty list if none apply."
)


class Selection(SellerModel):
    indices: list[Annotated[StrictInt, Field(ge=1, le=8)]] = Field(max_length=8)


@dataclass(frozen=True)
class SellerReply:
    reply: str
    follow_up: FollowUp | None = None
    proposal: ProposedChanges | None = None


@dataclass(frozen=True)
class SellerRun:
    context: Preparation
    changes: list[Change]
    clarification: FollowUp | None
    correction: bool
    previous_follow_up: FollowUp | None
    provider: AnthropicMessages | None


class SellerState(TypedDict, total=False):
    candidates: list[Change]
    reply: SellerReply


def matches(change, fact, context):
    if fact.state != "known" or fact.unit != change.unit:
        return False
    if change.unit is not None:
        same = Decimal(change.value) == Decimal(fact.value)
    else:
        same = change.value == fact.value
    if change.field == "entered_price":
        same = same and change.per_area_unit == context.price_area_unit
    return same and change.approximate == bool(fact.approximate)


def default_question(context):
    first, question = FIRST_QUESTION[context.property_type]
    if context.facts.get(first) is None or context.facts[first].state != "known":
        return SellerReply(question, follow_up=first)
    if context.facts.get("access_road_width") and context.facts["access_road_width"].state != "known":
        return SellerReply("How wide is the access road to the property? Include the unit.",
                           follow_up="access_road_width")
    return SellerReply("Tell me another detail, such as the asking price or whether the property has vehicle access.")


def review_evidence(_state, runtime: Runtime[SellerRun]):
    run = runtime.context
    if run.clarification == "choose_value":
        return {"reply": SellerReply("I found more than one possible value. Which value should the draft use?",
                                     follow_up="choose_value")}
    if run.clarification == "which_road":
        return {"reply": SellerReply(
            "Does that width describe the main road or the access road to the property? "
            "Please give the access road width and unit if you know them.", follow_up="which_road",
        )}
    by_field = {}
    for change in run.changes:
        key = change.field
        if key not in run.context.facts or (change.per_area_unit and run.context.property_type != "land"):
            continue
        if key in by_field and by_field[key] != change:
            return {"reply": SellerReply(
                f"I found different values for {key.replace('_', ' ')}. Which one should I use?", follow_up=key,
            )}
        by_field[key] = change
    candidates = []
    for key, change in by_field.items():
        current = run.context.facts[key]
        if matches(change, current, run.context):
            continue
        if current.state != "unknown" and not (run.correction or run.previous_follow_up == key):
            return {"reply": SellerReply(
                f"That differs from the saved {key.replace('_', ' ')}. What value should replace it?",
                follow_up=key,
            )}
        candidates.append(change)
    if len(candidates) > 8:
        return {"reply": SellerReply("Please describe up to eight changes at a time.")}
    return {"candidates": candidates}


async def select_changes(state: SellerState, runtime: Runtime[SellerRun]):
    run = runtime.context
    if "reply" in state:
        return {}
    candidates = state["candidates"]
    if not candidates:
        return {"reply": default_question(run.context)}
    if run.provider is not None:
        content = [{"type": "text", "text": json.dumps({
            "property_type": run.context.property_type,
            "candidates": [{"index": index, **item.model_dump(mode="json")}
                           for index, item in enumerate(candidates, 1)],
        })}]
        reply = await run.provider.structured(SYSTEM, content, Selection.model_json_schema(), lambda: None)
        chosen = Selection.model_validate_json(reply.text).indices
        if len(set(chosen)) != len(chosen) or any(index > len(candidates) for index in chosen):
            raise ValueError("Unsupported seller candidate")
        LOGGER.info("Seller model completed in %s ms (%s input, %s output tokens)",
                    reply.metrics.provider_ms, reply.metrics.input_tokens, reply.metrics.output_tokens)
        if not chosen:
            return {"reply": default_question(run.context)}
        candidates = [candidates[index - 1] for index in chosen]
    return {"reply": SellerReply(
        "Review the proposed changes and confirm them to save a new draft revision.",
        proposal=ProposedChanges(base_revision_id=run.context.revision_id, changes=candidates),
    )}


graph = (
    StateGraph(SellerState, context_schema=SellerRun)
    .add_node("review_evidence", review_evidence)
    .add_node("select_changes", select_changes)
    .add_edge(START, "review_evidence")
    .add_edge("review_evidence", "select_changes")
    .add_edge("select_changes", END)
    .compile()
)


async def preparation_reply(context, text, follow_up, *, provider=None):
    changes, clarification, correction = changes_in(text, context.property_type, follow_up)
    with tracing_context(enabled=False):
        state = await graph.ainvoke({}, context=SellerRun(
            context, changes, clarification, correction, follow_up, provider,
        ))
    return state["reply"]


async def configured_reply(context, text, follow_up):
    provider = (AnthropicMessages.from_env("ESTATEFLOW_SELLER_MODEL_ID")
                if os.getenv("ESTATEFLOW_SELLER_LIVE_ENABLED") == "1" else None)
    return await preparation_reply(context, text, follow_up, provider=provider)
