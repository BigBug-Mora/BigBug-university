"use client";

import { generateShowcase, latestShowcaseJob } from "../actions";
import { Feedback } from "../submission";
import { useSpecialistJob } from "./specialist-job";

const showcaseOptions = {
  storage: "showcase",
  latest: latestShowcaseJob,
  start: generateShowcase,
  statusError: "Generation status could not be checked.",
  uncertain: "Draft saved. Generation could not be confirmed. Retry the request.",
  requestFailed: (message: string) => `Draft saved. ${message}`,
};

export function useShowcaseGeneration(listing: string, account: string) {
  return useSpecialistJob(listing, account, showcaseOptions);
}

export function GenerationStatus({ generation, listing, revision, showcase, retry, busy }: {
  generation: ReturnType<typeof useShowcaseGeneration>;
  listing: string;
  revision: string;
  showcase: string | null;
  retry: () => void;
  busy: boolean;
}) {
  const { job, intent, message, statusError } = generation;
  let status = "";
  if (intent) status = "Generation request needs confirmation.";
  else if (job?.status === "queued") status = "Showcase generation pending.";
  else if (job?.status === "running") status = "Generating showcase.";
  else if (job?.status === "retry_wait") status = job.error_message ?? "Showcase generation will retry.";
  else if (job?.status === "failed") status = job.error_message ?? "Showcase generation failed.";
  else if (job?.status === "superseded") status = "The draft or showcase changed during generation. Your newer edits were preserved.";
  else if (job?.status === "succeeded")
    status = job.input_revision_id !== revision
      ? "The generated showcase belongs to an earlier revision."
      : "Generated showcase ready for review.";

  const review = job?.status === "succeeded" && job.input_revision_id === revision
    && job.saved_property_showcase_id && showcase !== job.saved_property_showcase_id;
  return <>
    <Feedback message={message || status} />
    {intent && <button type="button" className="button" disabled={busy} onClick={retry}>Retry generation request</button>}
    {review && <a href={`/seller/workspace/${listing}?review=${job.saved_property_showcase_id}#showcase-editor`}>Review generated showcase</a>}
    {statusError && <><Feedback message={statusError} /><button type="button" className="button" onClick={generation.refresh}>Check generation status</button></>}
  </>;
}
