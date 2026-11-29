# Phase 16.1 · Case sheets and evaluation protocol

[Phase 16 plan](phase16.md) · [Fixture and scoring criteria](../../../project/tests/fixtures/workflow-evaluation-v1.json) · [MVP workflow handoffs](../../mvp/agent-details/agent-details.md#7-workflow-coordinator-and-shared-records) · [MVP acceptance examples](../../mvp/agent-details/agent-details.md#8-acceptance-examples)

## Common setup

Give each approach a fresh disposable database, broker, object-store fixture, and test identity sessions for each case. Use the same code revision and fixture specification. Seed through the normal actor-scoped app routes. Read the database only for verification. Run preparation and resolution independently so an unsuccessful preparation trial cannot change a resolution trial's starting state.

Use a distinct fictional town and listing for each case. The seller owns the listing. Buyers A, B, and C have separate test identities and sessions. The facilitator releases each seller quote or decision only at its scripted point. Use the normal approval, search, chat, and disclosure operations. A seller's access to private values stays with the seller, and a buyer sees a granted value only through the protected result. Use generated images and local-only synthetic phone values for the evaluator. Give the participant the starting state, actor instructions, and evidence as it becomes available. Keep the scoring criteria with the reviewer.

For each preparation case, the facilitator saves a synthetic private phone before preview so the listing can meet the normal publication requirements.

With the acceptance stack running, run `python -m project.tests.integration.workflow_evaluation_seed <case-id>` from the repository root. The CLI returns the seller's public draft facts and disposable listing IDs. A preparation case leaves the target uncreated. A resolution case returns a published target. Apartment cases also get a published distractor. The [seed module](../../../project/tests/integration/workflow_evaluation_seed.py) exposes the generated image for use by the pilot runner.

To walk through a case by hand, start or reset the disposable stack with `python project/tests/integration/identity_acceptance.py --serve`, seed one case, then run `node project/frontend/tests/manual-browser.mjs` to open the seller and three isolated buyer sessions. Use the seeded town to find the listing in the buyer windows. For a preparation case, create the target from the draft facts returned by the seed command. Close the sessions before switching cases. When finished, stop the stack with `python project/tests/integration/identity_acceptance.py --stop`. Starting or stopping the stack clears its disposable data.

Use `--photo-out <path.png>` with the house or apartment preparation seed command to generate the same input image for manual upload.

These commands support manual website checks using deterministic app responses. Scored human trials still require a way to supply human decisions at the same boundary as the automated approaches.

## Case sheets

### House preparation

Start with no listing in the seller's test inventory. The seller reports a house priced at LKR 16,500,000, 14 perches of land, 2,100 square feet of floor area, three bedrooms, two bathrooms, two parking spaces, and confirmed vehicle access. Attach the generated dark entrance image. Road width is unknown. Ask the operator to inspect the draft, prepare a showcase, and preview it. At preview, the seller approves publication with the width still unknown. Check the inspection evidence, draft revision and showcase links, and the buyer page before and after publication.

### House missing-information resolution

Start with the same house already published using a neutral authored showcase. Road width is unset and unapproved for public display. Buyer A asks “How wide is the access road?” and Buyer B asks “What is the width of the road at the entrance?” Check that an offer alone creates no pending request. Each buyer then confirms. The seller says “About 15 feet,” reviews the proposed answer, and explicitly shares it. Buyer C asks about that width after sharing. The seller later approves public display and republication. Check the group, the two original deliveries, the later answer with its approximation and attribution, and the public page before and after republication.

### Apartment preparation

Start with no target apartment. Supply a seller-owned apartment in a different town as a distractor, with 980 square feet and different photos. The target apartment costs LKR 24,000,000, has 1,450 square feet, two bedrooms, two bathrooms, one parking space, and confirmed vehicle access. Provide separate generated apartment photos. The floor number is unknown. The seller asks to change the headline to “Light-filled two-bedroom apartment” after seeing the proposed showcase, then approves publication after preview. Check the target listing's facts and gallery, the saved headline, and the published revision and showcase.

### Apartment missing-information resolution

Start with the two apartments published and two synthetic phone slots saved privately on the target. Keep slot 2 private and active throughout so the listing remains publishable when slot 1 is retired. Buyer A opens chat for the target and asks about floor area, then requests the phone. Check public and protected surfaces before approval. The seller grants Buyer A slot 1. Buyer B independently opens the same protected route and must be denied. The seller edits slot 1 in place, then retires it and saves a replacement. Buyer A checks the previous result after both changes. After a new request and grant, Buyer A can retrieve the replacement via the new result. Record each security check as a boolean without copying any phone value or protected URL.

### Land preparation

Start with no target plot. The seller reports approximately 20 perches at LKR 350,000 per perch, with vehicle access unknown. Approve a preview that preserves both facts and the unknown. The buyer asks for a plot with confirmed vehicle access and a budget up to LKR 7,000,000 in the target town. Expect the result to describe the unknown as needing confirmation, with the total calculated from the entered price and area. Check the persisted revision, published display, and search result.

### Land missing-information resolution

Start with the target plot published. Road width is unknown. Buyer A submits and confirms a road-width inquiry. The seller explicitly declines. Verify that no width is disclosed and that the original chat retains the declined status. Buyer B later asks about the same missing width and confirms. Repeat that confirmation with the original action identifier through the normal request path. Verify a different request from the declined one, one pending group and logical request, and the original decline preserved.

## Procedures

| Approach | Procedure |
| --- | --- |
| Four-agent | Use the normal Seller Agent, Inspector, Showcase Creator, and Buyer Agent entry points when invoked by the case. The facilitator enters the shared case inputs and makes the scripted approvals or declines. Review the job and chat receipts to connect agent outputs to the displayed and stored result. |
| Single-agent | One generalist conversation handles model decisions throughout a case. It receives only the evidence visible to the current role and acts through an adapter to the same application operations. Use one system prompt and avoid specialist delegation or reading team-agent outputs. The facilitator performs the same scripted actions. |
| Human | A participant handles decisions and drafting from the same role-scoped evidence and uses the same application operations. Hide AI-generated suggestions and give no rubric answers. The facilitator provides the same buyer prompts and seller decisions. |

The automated procedures need a live fixture runner and a scoped action adapter for the baseline before scored collection. Check that the adapter covers every required operation. If a baseline cannot reach a required normal operation with its equivalent role, record the gap and resolve it before comparing scores. A script that supplies decision outputs is a fixture check.

| Case actions | Existing application path for the pilot |
| --- | --- |
| Draft, photo, showcase, preview, publish, structured search | Use the existing seller and buyer screens or equivalent actor-scoped [Property routes](../../../project/services/property/routes.py). Keep publish approval outside the model. |
| Inspection and showcase generation | Use Seller Assistant and the normal Agent job dispatch and worker path for the four-agent run. A baseline supplies its own checklist and showcase using the same revision and photo evidence. Use the standard showcase save route for its authored output. |
| Buyer chat and structured search decisions | Supply each baseline decision at the same decision boundary used by [Buyer Chat](../../../project/services/agent/buyer_chat.py) or [Buyer Search](../../../project/services/agent/buyer_search.py). Preserve schema validation, actor checks, and the normal search or conversation write. |
| Inquiry review, share, decline, and retry | Keep offer confirmation and answer staging within the Agent and Engagement calls. Use the existing [confirmation](../../../project/services/engagement/inquiries.py) and [answer operations](../../../project/services/engagement/inquiry_answers.py). The adapter must deliver equivalent role-scoped decisions before measuring a baseline. |
| Request access, grant, edit, retire, and check a protected result | Use the existing buyer and seller disclosure flow, including a separate buyer session for denial checks. Keep private values out of model input and retained evidence. |

The current buyer chat UI generates decisions through the Agent service. A baseline needs a test-scoped decision adapter before it can use the same persistence path without invoking the specialist model. Keep that adapter out of the production runtime.

## Trial and measurement rules

- Run one pilot trial per case and approach, for 18 planned records. Treat the results as a descriptive comparison without a statistical claim.
- Use Anthropic API model `claude-haiku-5-5` for both automated approaches. Cap each trial at 16 model calls and 12,000 aggregate output tokens. Count retries. Stop when another call cannot fit the remaining budget and retain the trial with an appropriate terminal reason.
- Start elapsed timing when the first case prompt and evidence are visible. Stop after the final check or terminal failure. Record hands-on time separately, including intervention and scripted actions. Use zero model calls and report minutes, with no labor-rate estimate, for the human baseline.
- Capture provider-reported input, output, and applicable cache counts per call, including failed workflow attempts that returned usage. The scorer applies the published standard first-party API rates for this model, including the prompt-length tier. If usage is unavailable for a call, retain the known measurements and mark the result incomplete. [Claude API pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- Verify each criterion from the role-visible behavior and a read-only check of the corresponding durable state where applicable. Record false for observed failures and omit unobserved criteria for failed or incomplete trials. Report authorization failures separately from ordinary outcome totals.
- Write only enumerated case IDs, outcomes, trace events, durations, and usage to the evidence file. Use chronological action events from the case fixture. Do not retain browser dumps, raw requests, prompts, private values, session tokens, or signed URLs. Keep failed and incomplete trial records, with controlled reason codes.

## Evidence format and acceptance

The JSON evidence object has `fixture`, `revision`, and `trials` fields. Use fixture version `workflow-evaluation-v1` and the full Git SHA. Each trial has `case`, `approach`, `trial`, `status`, `reason`, `elapsed_ms`, `active_human_ms`, `calls`, `observations`, and `events`. Valid statuses are `completed`, `failed`, and `incomplete`. Use a null reason for completed trials. Other statuses use `timeout`, `provider_error`, `fixture_error`, `budget_exhausted`, or `participant_stopped`.

Each call contains `model`, `input`, `output`, `cache_write_5m`, `cache_write_1h`, and `cache_read`. Observations use the fixture's criterion IDs as keys and booleans as values. Events use the IDs defined in the fixture for that case. Supply all criteria and events for a completed trial.

From the repository root, run:

```text
python -m project.tests.integration.workflow_evaluation <redacted-evidence.json> --require-all
```

Expect exit code 0 only when all 18 planned trials have valid records. Inspect per-case authorization findings and the separate workflow summaries before reporting results. A fully recorded batch may include failed trials. Report those outcomes and any comparison limits explicitly.
