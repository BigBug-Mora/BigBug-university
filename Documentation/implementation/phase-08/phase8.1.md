# Phase 8.1 · Authorized revision evidence

[Phase 8](phase8.md) · [Property workflow operations](../../mvp/containers/property-service/property-service.md#operations) · [Worker job lifecycle](../../mvp/containers/agent-worker/agent-worker.md#job-lifecycle)

## Work

- [ ] Keep the existing actor-authenticated Property revision check at job submission. For asynchronous reads, use a dedicated worker-to-Property service credential restricted to a read-only inspection context operation. Property trusts the worker to supply the account, listing, and revision from the fenced database claim, then independently checks listing ownership and revision membership. Broker payloads and caller-supplied `input_snapshot` fields carry no authority over evidence selection. Configure the new credential only on the worker and Property. Keep seller bearer tokens and signed URLs out of durable job input and logs.
- [ ] Add a Property-owned projection of the requested revision with property type, an allowlist of applicable structured fields, evidence qualifiers, and verified photo references in attachment order. Represent unknown values explicitly and preserve zero and false. Exclude private detail values, exact location, and unapproved free-form notes from model inputs.
- [ ] Reuse Property's S3 signer for short-lived read access at execution time. Use the internal S3 endpoint for the worker and pin the recorded object version where available. Preserve the existing browser-facing signer. Restrict downloads to the configured storage origin, with redirects disabled and per-file size and time bounds. Preserve every expected attachment ID and its order in the context, including attachments that cannot be read.

## Acceptance

Run the Property and Agent service suites with disposable PostgreSQL and the local S3 fixture through `python project/tests/integration/identity_acceptance.py`. Exercise a valid claimed job for an older revision after the draft changes. Verify its facts and ordered photo IDs match that older revision. Check denial of other service callers, a mismatched owner or listing/revision pair, and access to a photo outside the attachment set. Confirm context contains only the allowlisted fields and that media reads work from the worker container.
