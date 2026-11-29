"use client";

import { useEffect, useState } from "react";
import type { SpecialistJob } from "@/server/agent";
import type { Result } from "@/server/property";

type Intent = { revision: string; action: string };
type Options<Job> = {
  storage: string;
  latest: (listing: string) => Promise<Result<Job | null>>;
  start: (listing: string, revision: string, action: string) => Promise<Result<Job>>;
  statusError: string;
  uncertain: string;
  requestFailed: (message: string) => string;
};

function isActive(job: SpecialistJob | null) {
  return job?.status === "queued" || job?.status === "running" || job?.status === "retry_wait";
}

export function useSpecialistJob<Job extends SpecialistJob>(listing: string, account: string, options: Options<Job>) {
  const key = `estateflow-${options.storage}:${account}:${listing}`;
  const [job, setJob] = useState<Job | null>(null);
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
        const result = await options.latest(listing);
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
        setStatusError(options.statusError);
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
  }, [listing, key, check, options]);

  async function submit(revision: string) {
    const request = intent ?? { revision, action: crypto.randomUUID() };
    setIntent(request);
    sessionStorage.setItem(key, JSON.stringify(request));
    setMessage("");
    try {
      const result = await options.start(listing, request.revision, request.action);
      if (!result.ok) {
        setMessage(options.requestFailed(result.message));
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
      setMessage(options.uncertain);
    }
  }

  return { job, intent, message, statusError, active: isActive(job), statusKnown,
    submit, refresh: () => setCheck((previous) => previous + 1) };
}
