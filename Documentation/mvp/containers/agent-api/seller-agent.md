# Seller Agent

[Agent API](agent-api.md) · [Seller Agent product behavior](../../agent-details/agent-details.md#3-seller-agent)

## Listing preparation and specialist handoffs

Load the authorized seller draft from [Property service](../property-service/property-service.md). Extract structured proposals from seller input, keep unanswered fields unknown, and retain source and uncertainty. Ask for type-specific details where helpful. Submit seller-confirmed edits through the property boundary.

Engagement saves the exact proposal with the originating turn and base revision. Confirmation sends the stored patch through Property's typed draft save. Property returns the originally applied revision on retry and rejects an unapplied proposal if the base revision has changed. [Seller proposal API and review states](../../../implementation/phase-10/phase10.2.md)

Request a [Property Inspector](../agent-worker/property-inspector-agent.md) job for the current draft and photos. Present the findings as an optional checklist. For example, suggest a clearer entrance photo or a missing kitchen photo without making it a condition for publishing. Request a [Property Showcase Creator](../agent-worker/property-showcase-creator-agent.md) job with the approved publishable facts and relevant findings. Show the editable result and offer the separate owner review and publication action. Publication belongs to Property service.

## Seller inbox

1. Use [Engagement service](../engagement-service/engagement-service.md) to show the current grouped summary. Preserve property and inquiry scope. Each group can include several buyers who asked about the same underlying fact.
2. Interpret the seller's response as a proposed answer. Preserve qualifiers and ask for clarification when a response is ambiguous. For example, confirm whether an approximate width refers to the access road or the main road.
3. Show the proposed answer and visibility to the seller for explicit confirmation. The seller may answer, decline, or leave an item pending. For an ordinary fact, explain that Share answer updates the saved draft and makes this answer available to every buyer in the listing’s Property Chat. Pass the confirmed decision to Engagement. After a fact change suggest the editor's Regenerate showcase action.
4. Handle phone and exact-location requests separately. Show the request type and buyer, and let the seller select the specific details to share. Explain that the buyer can see later edits to those details. The backend serves the current values through the protected result.

## Verification

Check that suggested edits preserve unknowns and qualifiers, ignored photo suggestions leave the seller free to publish when requirements are met, and a public revision requires its own approval. Verify that an unapproved answer stays pending, private details reach only buyers with the corresponding grant, and one disclosure decision leaves the other detail protected.
