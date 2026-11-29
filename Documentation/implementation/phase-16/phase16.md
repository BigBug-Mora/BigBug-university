# Phase 16 · Workflow evaluation

Compare EstateFlow's four-agent workflow with a single general-purpose agent and a human performing the same fictional tasks. Score listing preparation and missing-information resolution separately.

[Roadmap](../roadmap.md) · [Repository layout](../repository-layout.md) · [Workflow handoffs](../../mvp/agent-details/agent-details.md#7-workflow-coordinator-and-shared-records) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples)

## Dependencies and ownership

- Phases 8–14 supply the agent and engagement workflows. [Phase 15](../phase-15/phase15.md) verified the release workflows locally, in CI, and against shared AWS. Phase 16 uses an isolated disposable stack.
- Phase 16 owns the evaluation cases, baseline procedures, scoring, and results. Property, Engagement, and the Agent service retain ownership of their workflow behavior. Use their normal interfaces and record any defects against the owning service. [Container responsibilities](../../mvp/containers/containers.md) · [Database contracts](../../mvp/database/contracts.md)

## Progress

- [x] Define the six [case sheets and procedures](phase16.1.md), including starting state, staged evidence, approved actions, unknowns, expected results, and role boundaries.
- [x] Record the case specification, rubric, trial count, model and inference limits, timing, and cost rules in [Phase 16.1](phase16.1.md).
- [x] Verify fixture setup for all six cases against the disposable app and map each procedure to the owning interfaces.
- [ ] Implement the live pilot runner with a role-scoped action adapter and usage capture for the automated approaches. Dry-run it against the fixtures before collecting scored trials.
- [ ] Run and score the four-agent and single-agent pilots. Report failed or incomplete trials with their reasons.
- [ ] Run and score the human pilot. Pending at the user's direction.
- [ ] Review all retained traces, confirm that private values are absent, and publish per-case results and separate summaries by workflow.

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

Load the frozen fictional fixtures in an isolated environment and run all 18 planned trials under the [Phase 16.1 protocol](phase16.1.md). Validate the redacted records with `python -m project.tests.integration.workflow_evaluation <redacted-evidence.json> --require-all`. Verify that every expected trial has a result and a trace, including failed or incomplete runs. Check results against the case sheets and confirm that retained evidence excludes private values. Record the revision, fixture version, scores by workflow, time and cost, and any limits on comparison before marking the roadmap item complete.

## Decision log

- Use one pilot trial per approach and case, and present results as descriptive counts. Treat authorization failures individually, even if all other checks pass.
- Keep the human trials pending as requested on 2026-11-29. Equipment checks and model-free runs verify the fixture tooling and do not count toward the scored comparison.

## Verification

- Ran the seven existing browser preflight checks for release workflows, Property Chat, inquiries, disclosures, and search on the disposable stack at application revision `e93b1ef`. All seven passed. These checks use deterministic model fixtures.
- Ran `python -m project.tests.integration.workflow_evaluation_seed <case-id>` for all six cases on a fresh disposable stack. The tests reached the intended starting states and verified readable published targets for all three resolution cases. The seed smoke exited with status `0`.
- Ran the report validator with dry records covering the 18 planned trials, usage and cost calculations, authorization failures, incomplete records, duplicate rejection, rejection of extra fields or unknown trace events, and the exit code when planned records are missing. All assertions passed.
- Verified the manual stack startup, the seller and three separate buyer sign-ins, a generated house input image, and a seeded apartment resolution listing.
