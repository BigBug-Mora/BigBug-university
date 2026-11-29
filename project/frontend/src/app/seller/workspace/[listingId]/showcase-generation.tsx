"use client";

import { useEffect, useState } from "react";
import type { ShowcaseJob } from "@/server/agent";
import { generateShowcase, latestShowcaseJob } from "../actions";
import { Feedback } from "../submission";

type Intent = { revision: string; action: string };

function isActive(job: ShowcaseJob | null) {
  return job?.status === "queued" || job?.status === "running" || job?.status === "retry_wait";
}

export function useShowcaseGeneration(listing: string, account: string) {
  const key = `estateflow-showcase:${account}:${listing}`;
  const [job, setJob] = useState<ShowcaseJob | null>(null);
  const [intent, setIntent] = useState<Intent | null>(null);
  const [message, setMessage] = useState("");
  const [statusError, setStatusError] = useState("");
  const [check, setCheck] = useState(0);
  const [statusKnown, setStatusKnown] = useState(false);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    async function poll(continueIfUnavailable: boolean, restoreIntent = false) {
      try {
        const result = await latestShowcaseJob(listing);
        if (!alive) return;
        if (result.ok) {
          setJob(result.data);
          setStatusError("");
          if (isActive(result.data)) timer = setTimeout(() => void poll(true), 1500);
        } else {
          setStatusError(result.message);
          if (continueIfUnavailable && result.status >= 500)
            timer = setTimeout(() => void poll(true), 3000);
        }
      } catch {
        if (!alive) return;
        setStatusError("Generation status could not be checked.");
        if (continueIfUnavailable) timer = setTimeout(() => void poll(true), 3000);
      } finally {
        if (alive) {
          if (restoreIntent) {
            const stored = sessionStorage.getItem(key);
            if (stored) {
              try {
                setIntent(JSON.parse(stored) as Intent);
              } catch {
                sessionStorage.removeItem(key);
              }
            }
          }
          setStatusKnown(true);
        }
      }
    }
    void poll(check > 0, check === 0);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [listing, key, check]);

  async function submit(revision: string) {
    const request = intent ?? { revision, action: crypto.randomUUID() };
    setIntent(request);
    sessionStorage.setItem(key, JSON.stringify(request));
    setMessage("");
    try {
      const result = await generateShowcase(listing, request.revision, request.action);
      if (!result.ok) {
        setMessage(`Draft saved. ${result.message}`);
        if (result.status >= 402 && result.status < 500 && result.status !== 429) {
          sessionStorage.removeItem(key);
          setIntent(null);
        }
        return;
      }
      sessionStorage.removeItem(key);
      setIntent(null);
      setJob(result.data);
      setCheck((previous) => previous + 1);
    } catch {
      setMessage("Draft saved. Generation could not be confirmed. Retry the request.");
    }
  }

  return { job, intent, message, statusError, active: isActive(job), statusKnown,
    submit, refresh: () => setCheck((previous) => previous + 1) };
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
