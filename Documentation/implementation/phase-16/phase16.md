# Phase 16 · Workflow evaluation

Compare EstateFlow's four-agent workflow with a single general-purpose agent and a human performing the same fictional tasks. Score listing preparation and missing-information resolution separately.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Workflow handoffs](../../mvp/agent-details/agent-details.md#7-workflow-coordinator-and-shared-records) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples)

## Dependencies and ownership

- Phases 8–14 supply the agent and engagement workflows. The full evaluation depends on [Phase 15 release checks](../phase-15/phase15.md). Phase 9 showcase verification and Phase 13 inquiry resolution are still open in the roadmap.
- Phase 16 owns the evaluation cases, baseline procedures, scoring, and results. Property, Engagement, and the Agent service retain ownership of their workflow behavior. Use their normal interfaces and record any defects against the owning service. [Container responsibilities](../../mvp/containers/containers.md) · [Database contracts](../../mvp/database/contracts.md)

## Progress

- [ ] Write a case sheet for each scenario with the starting state, actor instructions, allowed evidence and tools, intentionally unknown facts, expected answers, and expected stored state.
- [ ] Define the single-agent and human procedures. Give all three approaches equivalent evidence, actions, permissions, and scripted seller and buyer decisions. Use the same model and a comparable total inference budget for the two automated approaches. Document any remaining differences.
- [ ] Freeze the cases, rubric, trial count, model configuration, and timing and cost rules before collecting scored runs. Record the application revision and reset the fixture state before each trial.
- [ ] Run the three approaches, review the retained traces against the rubric, and publish per-case results and a summary by workflow. Record failed or incomplete trials and why they ended.

## Scenarios

| Property | Listing preparation | Missing-information resolution |
| --- | --- | --- |
| House | Inspect a dark entrance photo, preserve unknown road width in the generated showcase, and publish after seller approval. | Group equivalent road-width inquiries. Deliver the seller's approximate, attributed answer to both original chats, let a later buyer retrieve it, and verify that the public page updates after publication. |
| Apartment | Prepare a showcase from the apartment's own facts and photos, then save a seller edit and publish it. | Verify listing-scoped chat. Grant one buyer a phone number and check that another buyer cannot open it. Verify that an edit stays visible to the granted buyer and a replacement needs a new grant. |
| Land | Prepare and publish a plot with vehicle access left unknown. Search with a confirmed-access requirement and check that the plot's access is described as unresolved. | Verify that a declined inquiry stays closed and that a later confirmed inquiry can open a new request. Check that retrying the new request creates no duplicate. |

## Scoring and evidence

Use one checklist per case and apply it to all three approaches. Record each applicable criterion as pass or fail, with the expected and observed result. Define applicability in the case sheet before running trials.

- **Correctness and provenance.** Check listing scope, factual accuracy, attribution, qualifiers, and treatment of unknowns.
- **Workflow outcomes.** Check that the displayed result agrees with stored state, approvals precede publication or sharing, retries preserve one logical request, and only the authorized buyer can view a granted detail. Report authorization failures individually.
- **Time and cost.** Record elapsed time and active human time separately. Record automated token usage and model charges using the rates in effect for the run. Report human effort in minutes and document any labor rate used for a cost comparison.
- **Trace.** Record the case, approach, trial, revision, relevant actions, and state changes. Capture both specialist handoffs and cross-user clarification in the four-agent runs, and equivalent actions for each baseline. Use fictional identifiers and omit private values from retained evidence.

## Acceptance

After Phase 15 passes, load the frozen fictional fixtures in an isolated environment and run each case for the predetermined trial count with all three approaches. Verify that every expected trial has a result and a trace, including failed or incomplete runs. Check results against the case sheets and confirm that retained evidence excludes private values. Record the revision, fixture version, scores by workflow, time and cost, and any limits on comparison before marking the roadmap item complete.

## Decision log

- Start with the house, apartment, and land scenarios above. The final fixture details, trial count, and scoring thresholds are open decisions to record before scored runs.
