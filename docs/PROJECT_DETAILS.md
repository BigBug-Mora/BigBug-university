# EstateFlow project details

BigBug · Innodata AI Catalyst ’26 University Track

[Submission repository](https://github.com/BigBug-Mora/BigBug-university)

## Problem and objectives

Sellers often prepare property information and photos across several steps. Buyers have to follow up when listings omit details such as access road width, vehicle access, or the conditions for receiving an exact address. EstateFlow aims to reduce this repeated work by helping sellers prepare consistent listings and keeping approved answers tied to the correct property.

An analysis of more than 7,000 apartment listings in Poznań found gaps in how sellers described property condition and discrepancies between some rental descriptions and their photos. Across 13 EU countries, Eurostat collected about 30 million usable offers from 6.7 million distinct properties and identified missing data and uneven coverage as challenges. These studies show where listing quality matters at market scale. EstateFlow focuses on the narrower step of recording which facts a seller has confirmed and carrying them through to buyers. [Poznań listing study](https://doi.org/10.1007/s10901-023-10043-z) · [Eurostat residential listing data study](https://cros.ec.europa.eu/book-page/residential-real-estate-indices-based-web-data)

The MVP lets sellers publish houses, apartments, and land after review. Buyers can find published listings, ask questions, and open private details that a seller specifically grants to them. The project tests whether specialist agent handoffs improve these workflows when compared with a single general-purpose agent and a human doing the same tasks.

## Features

| Area | Working MVP |
| --- | --- |
| Seller workspace | Signed-in sellers create and edit versioned drafts, verify photo uploads, review inspection suggestions, edit a showcase, preview it, and explicitly publish it. |
| Buyer search and chat | Signed-in buyers use structured or natural-language search, open a published listing, and ask questions grounded in that listing's approved evidence. Unknown values can require confirmation. |
| Seller inquiries | Buyer-confirmed inquiries are grouped by listing and fact. A seller can share an attributed answer with the original conversations or decline the inquiry. Approved facts can be reused in later conversations. |
| Protected details | Buyers request a phone number or exact location. The seller selects what to share, and an authorized result remains bound to the intended buyer and detail. |
| Recovery | Versioned writes, explicit approvals, durable jobs, and idempotent actions support retries. The acceptance suite covers broker downtime and worker recovery. |

## Technical design

| Layer | Components and purpose |
| --- | --- |
| Web | Node.js 24, Next.js, React, TypeScript, Tailwind CSS, and Auth.js support the browser interface and authenticated sessions. DM Sans and Instrument Serif are distributed through Fontsource packages. |
| APIs and data | Python 3.14, FastAPI, Uvicorn, Pydantic, psycopg, SQLAlchemy, PostgreSQL 17, and Alembic support the service APIs, durable state, and versioned migrations. PyJWT and cryptography support token verification and private-detail protection. |
| Agent execution | LangGraph coordinates workflow steps. Celery, Kombu, and RabbitMQ run background inspection and showcase jobs. Pillow supports image preparation and fixture generation. HTTPX2 supports service and model API calls. |
| Cloud services | Amazon Cognito supplies shared sign-in, Amazon RDS provides shared PostgreSQL, and a private Amazon S3 bucket holds listing photos. The Property service uses boto3 for S3 access. Local application containers use Docker Compose. |
| Verification | GitHub Actions, Python unittest, Playwright, ESLint, and TypeScript verify the implementation. The disposable stack includes a local OIDC provider and an S3-compatible fixture server. |

The system uses four agents. The **Seller Agent** collects draft facts and supports seller review. The **Property Inspector Agent** reviews saved facts and photos for gaps. The **Property Showcase Creator Agent** turns the saved revision and compatible findings into editable listing copy. The **Buyer Agent** interprets searches, answers from published or approved evidence, and offers a confirmed request when a fact is missing. [Process flow and architecture](Workflow.md)

### Permissions and scale

- Verify the acting identity and enforce resource ownership and permissions at the receiving service.
- Store private details encrypted and release them through buyer-specific results. Keep those values out of model prompts and reviewable traces.
- Scope file access through short-lived authorized links. Validate uploads before attaching them to a draft.
- Run the frontend, APIs, dispatcher, and workers separately so they can be scaled by role. Persist job state in PostgreSQL and use RabbitMQ for delivery. Hosted capacity and operating limits still need measurement. [Service design](../Documentation/mvp/containers/containers.md) · [Hosting plan](../Documentation/implementation/phase-17/phase17.md)

## AI tools and third-party components

| Tool or model | How it was used |
| --- | --- |
| Anthropic Claude Haiku 5.5 (`claude-haiku-5-5`) via the direct Anthropic API | Application model for live agent decisions and generation, including text and property-photo analysis. Live shared-AWS rehearsal used the provider. |
| OpenAI Codex | Development assistant for repository work, tests, verification, and documentation. |
| Google Antigravity | Development assistant used during development and the shared AWS rehearsal. |

Routine automated and manual fixture checks use deterministic agent responses with fictional data. The third-party components above and transitive dependencies are governed by their respective terms and licenses. Pinned versions are available in the [Python dependency manifest](../project/requirements.txt), [Agent dependencies](../project/services/agent/requirements.txt), and [frontend lockfile](../project/frontend/package-lock.json). The service-specific [Property](../project/services/property/requirements.txt) and [Engagement](../project/services/engagement/requirements.txt) manifests list their direct dependencies.

## Verification and benchmark status

| Evidence | Observed result |
| --- | --- |
| Clean local acceptance on `e93b1ef` | 14 standalone and 18 Compose browser tests passed, along with the Python service and job suites. |
| GitHub Actions | The matching `e93b1ef` run and the PR #18 acceptance check both passed. |
| Shared AWS rehearsal | House, apartment, and land workflows passed with separate Cognito test accounts using shared AWS dependencies. |
| Comparative evaluation | Six fictional cases, a trial protocol, and a scoring tool are available. Scored trials for all three approaches remain pending. The baseline adapter needed to exercise equivalent app operations is still open. |
| Hosted deployment | The application has been verified locally with shared AWS dependencies. Hosted rollout and verification remain pending. |

The evaluation plans 18 trials across house, apartment, and land cases. Each case uses the same evidence and scripted approvals for the four-agent workflow, a single generalist using the same Claude model, and a human participant. The rubric scores factual accuracy, provenance, workflow outcome, authorization, elapsed and hands-on time, token use, and model cost. The acceptance tests establish workflow behavior under their stated conditions. Comparative effectiveness, operating capacity, and performance on representative real-world listings remain unmeasured. [Phase 15 results](../Documentation/implementation/phase-15/phase15.md) · [Phase 15 CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46283331809) · [PR #18 CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46291165939) · [Evaluation protocol](../Documentation/implementation/phase-16/phase16.1.md)

## Sample input and output

The [sample walkthroughs](samples/README.md) include a generated house photo, an inspection-to-showcase handoff, a recorded plot search result, and a recorded Property Chat reply. The [fictional case inputs](../project/tests/fixtures/workflow-evaluation-v1.json) define the wider evaluation set.

## Scope and limitations

The MVP focuses on listing preparation, discovery, ordinary inquiries, and protected disclosures. Generated copy and inspection findings may be incomplete, so users review them before publishing or sharing. The fictional scenarios do not measure performance across languages, markets, or lighting conditions beyond the supplied examples. Verified AWS integration used fictional cases and a shared development environment. Market comparisons, pricing advice, and viewing appointments belong to the wider product scope. [MVP scope](../Documentation/mvp/agent-details/agent-details.md)
