# Phase 8 · Property Inspector Agent

Run a read-only inspection for an authorized saved listing revision and return an optional checklist through the existing durable job API. [Roadmap](../roadmap.md) · [Inspector design](../../mvp/containers/agent-worker/property-inspector-agent.md) · [MVP Inspector behavior](../../mvp/agent-details/agent-details.md#4-property-inspector-agent)

## Dependencies and progress

Phase 06 supplies verified, ordered photo attachments and scoped S3 reads. Phase 07 supplies authenticated job submission, durable dispatch, fenced completion, and owner-scoped status. The Phase 07 closeout records the local acceptance pass on implementation commit `15d080f`. GitHub Actions passed on that commit and the documentation closeout `671feac` on `main`. [Phase 6 handoff](../phase-06/phase6.md#downstream-handoff) · [Phase 7 evidence](../phase-07/phase7.md#completion-evidence) · [Closeout CI](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46190821770)

- [x] [8.1 · Authorized revision evidence](phase8.1.md). Expose the minimum Property-owned context and verified media for a claimed inspection job.
- [x] [8.2 · Inspector workflow and provider adapter](phase8.2.md). Implement bounded photo review, deterministic completeness checks, and typed, evidence-linked findings.
- [x] [8.3 · Durable acceptance and live model verification](phase8.3.md). Exercise inspection through the running stack with a mocked provider, then verify the configured live model with fictional inputs before enabling it.

## Ownership and handoff

| Owner | Responsibility |
| --- | --- |
| Property | Authorize the listing/revision pair, project safe revision facts, and scope reads to verified attached photos. |
| Agent API and worker | Accept through `POST /jobs`, execute `inspect_listing` via the existing registry, and store one result through fenced completion in `agent.job_results`. Return it through `GET /jobs/{job_id}` with the inspected revision. |
| Phase 09 | Consume compatible findings for the exact source revision when creating a showcase draft. |
| Phase 10 | Present the optional checklist in the seller workflow and label results from an older revision. |

## Decisions

- Use the direct Anthropic API with configurable model ID, initially `claude-haiku-5-5`. The Phase 07 handoff still mentions Bedrock. The current stack and Agent API designs specify the direct API. Anthropic documents text and image inputs. Live access with the project's configuration still needs verification. [Technology stack](../../mvp/teach-stack/tech-stack.md#1-technology-stack) · [Agent API](../../mvp/containers/agent-api/agent-api.md#runtime-and-responsibilities) · [Anthropic model specification](https://platform.claude.com/docs/en/models/haiku-5-5/overview)
- Use the existing actor-verified submission path and authorize worker reads separately against the durable claim. Keep the original listing/revision IDs and account as the source of authority throughout execution. [Authorization plan](phase8.1.md)
- Reuse the existing job, result, and run tables. Keep `POST /jobs` and `GET /jobs/{job_id}` as the public service contract. Add a versioned Inspector result inside `validated_output` so Phase 09 can identify compatible findings without interpreting Phase 07 fixture results. [Result contract](phase8.2.md#result-contract)
- Keep findings advisory and tied to their original revision. Phase 10 owns the seller UI presentation. Publication and listing edits remain Property operations. [Job contracts](../../mvp/database/contracts.md#background-jobs-and-hosted-cutover)

## Verification

Phase 8.3 passed local Compose acceptance, the live text and image checks, and GitHub Actions `EstateFlow CI` on [pull request #9](https://github.com/BigBug-Mora/BigBug-university/pull/9) and `main` ([run 46234025877](https://github.com/BigBug-Mora/BigBug-university/actions/runs/46234025877)). Live inspection remains gated until its runtime configuration is deliberately enabled. Before deployment, verify the Agent runtime grants against the target database. [Phase 8.3 verification](phase8.3.md#local-and-ci-verification)

## Phase acceptance

Run the disposable identity acceptance stack with a mocked model through the actual HTTP, RabbitMQ, worker, and PostgreSQL path. Verify that a dark entrance and unknown road width produce separate grounded suggestions, a draft with zero attachments gets a useful checklist, and an unavailable attachment is reported as a processing issue. Confirm that a newer revision, photo set, and any current publication are preserved, including on retries. Record the local and CI results and the separate live text and image smoke results before closing the phase. [Acceptance procedure](phase8.3.md)
