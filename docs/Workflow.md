# EstateFlow workflow

EstateFlow helps sellers prepare and publish property listings and helps buyers resolve questions about those listings. The MVP covers houses, apartments, and land. A seller approves publication, shares answers to ordinary inquiries, and grants access to selected private details. The application records those decisions and enforces them when buyers return later.

## System flow

```mermaid
flowchart LR
    Users["Seller and buyer browsers"] <-->|"Sign in"| Cognito["Amazon Cognito"]
    Users --> Web["Next.js frontend"]
    Web --> Property["Property service"]
    Web --> Engagement["Engagement service"]
    Web --> Agent["Agent API<br/>Seller Agent and Buyer Agent"]
    Agent --> Property
    Agent --> Engagement
    Property --> S3["Private Amazon S3"]
    Property --> DB[("PostgreSQL")]
    Engagement --> DB
    Agent -->|"Save job and dispatch record"| DB
    DB --> Dispatcher["Agent dispatcher"]
    Dispatcher --> Queue["RabbitMQ"]
    Queue --> Worker["Celery Agent worker<br/>Inspector and Showcase Creator"]
    Worker --> Property
    Worker -->|"Save result and status"| DB
    Agent --> Claude["Anthropic Claude API"]
    Worker --> Claude
```

The frontend carries verified user context to the receiving service. Property owns listing revisions, uploads, search, and publication. Engagement owns conversations, inquiries, answer deliveries, and grants. The Agent API coordinates interactive work, and the worker handles inspection and showcase jobs. [Container responsibilities](../Documentation/mvp/containers/containers.md)

## Agent handoffs and decisions

| Agent | Reads | Produces and hands off |
| --- | --- | --- |
| Seller Agent | Seller conversation and facts from the active draft revision | Proposed fact changes for seller confirmation. A confirmed draft provides the input for inspection and showcase generation. |
| Property Inspector Agent | Saved revision and its attached photos | Revision-specific findings and suggestions. The showcase workflow can use compatible findings as context. |
| Property Showcase Creator Agent | Saved revision, photo references, and compatible inspection findings | Editable listing copy and photo selections for seller review, preview, and publication. |
| Buyer Agent | Search requirements, published listing facts, and approved answers for the active listing | Structured search or a grounded reply. Missing facts can become an inquiry after buyer confirmation and a reusable answer after seller approval. |

Typed facts and revision identifiers travel between services. A stale job result cannot replace a newer draft. An inspection suggestion can flag a missing measurement, and confirmation is required before a proposed fact is saved. A private phone or exact location uses a buyer-specific grant through Engagement. [Agent design](../Documentation/mvp/agent-details/agent-details.md#7-workflow-coordinator-and-shared-records) · [Recorded handoff example](samples/README.md#house-preparation)

## Seller prepares and publishes a listing

1. The seller creates a draft, enters known property facts, saves a private contact number, and attaches photos. The Property service verifies photo uploads before allowing them in a saved revision. Unknown facts stay unset.
2. The Seller Agent helps collect facts and presents proposed changes for confirmation. The seller can also edit the draft directly.
3. The seller requests inspection of the saved revision. The Property Inspector Agent uses that revision and its attached photos to produce optional findings. A dark entrance photo can lead to a lighting suggestion, and an unknown road width stays unknown.
4. The Property Showcase Creator Agent prepares editable copy and a photo story from the same revision and compatible inspection findings. The seller can adjust the copy and preview it.
5. The seller explicitly publishes the matching revision and showcase. Buyer search and the listing page read the published version. Later draft edits appear to buyers after another approved publication. [Agent roles and handoffs](../Documentation/mvp/agent-details/agent-details.md#7-workflow-coordinator-and-shared-records)

## Buyer searches and resolves a missing fact

1. A signed-in buyer uses structured filters or asks the Buyer Agent to interpret a search. Property returns published records. The result distinguishes known matches from details requiring confirmation.
2. The buyer opens a listing and asks a question in Property Chat. The Buyer Agent uses evidence for that listing. If the answer is missing, the agent can offer a request for the buyer to confirm.
3. Engagement groups equivalent pending inquiries for the same listing and fact while retaining each buyer's original chat. The seller reviews the group and supplies an answer or declines the request.
4. On **Share answer**, the system saves the approved answer with provenance and delivers it to the original conversations in one transaction. A later buyer can ask for the approved fact. The public listing changes when the seller approves public display and republishes.
5. Phone numbers and exact locations use a separate disclosure request. The seller selects which detail to grant. The matching buyer alone can open the protected result. An in-place edit is visible under the existing grant. Retiring and replacing the detail requires a new grant. [Database and transaction contracts](../Documentation/mvp/database/contracts.md)

## Queued work and recovery

Agent API records each accepted background job and its dispatch instruction in PostgreSQL. The dispatcher publishes to RabbitMQ. A worker claims the job under a lease, loads the saved revision, and records its outcome. Retries preserve one logical result. Execution scopes keep workers from taking jobs that belong to another stack. The seller can continue using the last valid draft when a job fails. [Job contracts](../Documentation/mvp/database/contracts.md#background-jobs-and-hosted-cutover)

## Reproduce and inspect outputs

Run the automated checks or launch the disposable website using the [repository setup instructions](../README.md#run-the-full-mvp-locally). The repository includes fictional [database inputs](../project/tests/fixtures/listings.sql), generated [photo inputs](../project/tests/fixtures/inspection_scene.py), and [browser scenarios](../project/frontend/tests/release-workflow-stack.spec.ts). CI uses deterministic model responses and local identity and object-storage fixtures. The shared AWS rehearsal used Cognito, S3, RDS, and live Claude calls. [Release verification](../Documentation/implementation/phase-15/phase15.md)

The [sample walkthroughs](samples/README.md) include the fictional inputs and redacted excerpts captured from the disposable application. The [project details](PROJECT_DETAILS.md#verification-and-benchmark-status) summarize the acceptance evidence and comparative evaluation status.
