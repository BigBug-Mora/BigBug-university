"use client";

import Link from "next/link";
import { label } from "@/components/listing-format";
import { Feedback, useSubmission } from "../../submission";
import { useSpecialistJob } from "../specialist-job";
import { latestInspection, startInspection } from "./actions";

const inspectionOptions = {
  storage: "inspection",
  latest: latestInspection,
  start: startInspection,
  statusError: "Inspection status could not be checked.",
  uncertain: "The inspection request could not be confirmed. Retry the request.",
  requestFailed: (message: string) => message,
};

export function Inspection({ listing, account, revision, revisionNumber, photos }: {
  listing: string; account: string; revision: string; revisionNumber: number; photos: string[];
}) {
  const inspection = useSpecialistJob(listing, account, inspectionOptions);
  const submit = useSubmission();
  const { job, intent } = inspection;
  const older = job && job.input_revision_id !== revision;
  let status = "";
  if (!inspection.statusKnown) status = "Checking inspection status…";
  else if (intent) status = "An inspection request still needs confirmation.";
  else if (job?.status === "queued") status = "Inspection pending.";
  else if (job?.status === "running") status = "Inspecting the saved draft.";
  else if (job?.status === "retry_wait") status = "Inspection will retry automatically.";
  else if (job?.status === "failed" || job?.status === "superseded")
    status = job.error_message ?? "Inspection could not finish. You can retry from the saved draft.";
  else if (job?.status === "succeeded") {
    status = job.report === undefined ? "Loading inspection checklist…"
      : job.report ? "Inspection ready." : "No checklist is available for this inspection.";
  }

  const editor = `/seller/workspace/${listing}`;
  return <section aria-labelledby="seller-inspection">
    <h2 id="seller-inspection">Property inspection</h2>
    <p>Review optional photo and listing suggestions for your saved draft.</p>
    <Feedback message={inspection.message || submit.message || status} />
    {inspection.statusError && <>
      <Feedback message={inspection.statusError} />
      <button type="button" className="button" onClick={inspection.refresh}>Check inspection status</button>
    </>}
    {job && older && <p>Inspection for an earlier revision <code>{job.input_revision_id.slice(0, 8)}</code>.
      The current draft is revision {revisionNumber}.</p>}
    <div className="seller-actions">
      {intent ? <button type="button" className="button" disabled={submit.busy}
        onClick={() => void submit.run(() => inspection.submit(revision))}>Retry inspection request</button>
        : <button type="button" className="button" disabled={submit.busy || !inspection.statusKnown
          || inspection.active || !!inspection.statusError}
          onClick={() => void submit.run(() => inspection.submit(revision))}>
          {job?.status === "failed" ? "Retry inspection" : older ? "Inspect latest revision"
            : job ? "Run inspection again" : "Inspect saved draft"}
        </button>}
      <Link href={`${editor}#showcase-generation`} prefetch={false}>Continue to showcase</Link>
    </div>
    {job?.report && (job.report.findings.length ? <ul className="inspection-findings" aria-label="Inspection checklist">
      {job.report.findings.map((finding, index) => {
        const matching = older ? [] : finding.photo_ids.map((id) => photos.indexOf(id) + 1).filter((value) => value > 0);
        return <li key={index}>
          {finding.field_key && <strong>{label(finding.field_key)}</strong>}
          <p>{finding.observation}</p>
          {matching.length > 0 && <p>{matching.length === 1 ? "Photo" : "Photos"} {matching.join(", ")}</p>}
          <p>{finding.suggested_action}</p>
          <small>{finding.uncertainty}</small>
        </li>;
      })}
    </ul> : <p>The inspection returned no suggestions for this revision.</p>)}
  </section>;
}
