# Phase 8.1 · Authorized revision evidence

[Phase 8](phase8.md) · [Property workflow operations](../../mvp/containers/property-service/property-service.md#operations) · [Worker job lifecycle](../../mvp/containers/agent-worker/agent-worker.md#job-lifecycle)

## Work

- [x] Keep the existing actor-authenticated Property revision check at job submission. For asynchronous reads, use a dedicated worker-to-Property service credential restricted to a read-only inspection context operation. Property trusts the worker to supply the account, listing, and revision from the fenced database claim, then independently checks listing ownership and revision membership. Broker payloads and caller-supplied `input_snapshot` fields carry no authority over evidence selection. Configure the new credential only on the worker and Property. Keep seller bearer tokens and signed URLs out of durable job input and logs.
- [x] Add a Property-owned projection of the requested revision with property type, an allowlist of applicable structured fields, evidence qualifiers, and verified photo references in attachment order. Represent unknown values explicitly and preserve zero and false. Exclude private detail values, exact location, and unapproved free-form notes from model inputs.
- [x] Reuse Property's S3 signer for short-lived read access at execution time. Use the internal S3 endpoint for the worker and pin the recorded object version where available. Preserve the existing browser-facing signer. Restrict downloads to the configured storage origin, with redirects disabled and per-file size and time bounds. Preserve every expected attachment ID and its order in the context, including attachments that cannot be read.

## Acceptance

Run the Property and Agent service suites with disposable PostgreSQL and the local S3 fixture through `python project/tests/integration/identity_acceptance.py`. Exercise a valid claimed job for an older revision after the draft changes. Verify its facts and ordered photo IDs match that older revision. Check denial of other service callers, a mismatched owner or listing/revision pair, and access to a photo outside the attachment set. Confirm context contains only the allowlisted fields and that media reads work from the worker container.

## Implementation decisions

- Property serves `/internal/listings/{listing_id}/revisions/{revision_id}/inspection-context` to the `inspection-worker` caller. The account header comes from the persisted job claim. The existing actor-based submission check also remains mandatory. The Property and Agent images share the typed evidence contract. Existing tables and grants cover the reads.
- The projection includes applicable structured fields, seller provenance, units, and approximation flags. Exact decimals use strings. Property excludes raw qualifier strings because the existing field accepts unrestricted seller text. The worker returns photo bytes and IDs to the workflow and discards signed URLs after the transfer.
- Configure `ESTATEFLOW_WORKER_TO_PROPERTY_TOKEN` on Property and the worker, and `ESTATEFLOW_INSPECTION_STORAGE_ORIGIN` on the worker. Use the origin that matches Property's internal S3 signer. Compose acceptance uses `http://s3-fixture:47122`. Each photo has a 10-second transfer deadline and the existing 10 MiB limit. The reader treats origin or context mismatches as permanent, storage timeouts and temporary errors as retryable, and a missing or unreadable attachment as unavailable under its original photo ID.
- The disposable stack submits a real job, saves a newer draft, and runs a test executor through the worker entry point. It stores fixture hashes to prove the original photo bytes were available and that an absent S3 version retains its ID. Phase 8.2 will consume the evidence reader through the Inspector executor.

## Verification

- Local acceptance passed on 2026-11-29. `python project/tests/integration/identity_acceptance.py` ran frontend lint, build, and type checks, PostgreSQL 17 migrations and role assertions, 54 Property tests, 9 Engagement tests, 29 Agent tests, 2 Compose job checks, 14 standalone browser checks, and 8 Compose browser checks.
- On this Windows host, the acceptance runner used the Linux Agent image for the POSIX Celery tests and built the shared Agent image once to avoid Docker Desktop's duplicate-tag export error. The standard harness ran the remaining checks and removed the disposable containers, volumes, and network.
- The inspection job returned the older revision's facts and ordered photo IDs after a draft edit. The readable photo matched the original bytes, the missing S3 version retained its ID, and the newer photo stayed out of the result. Property tests verified authorization and the exact evidence projection. Compose configuration exposed the worker credential only to Property and the worker.
- GitHub Actions verification is pending for the uncommitted changes.
