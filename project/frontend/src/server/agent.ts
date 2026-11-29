import "server-only";

import { agentSettings } from "./config";
import { sessionToken } from "./session";
import type { Result } from "./property";

export type ShowcaseJob = {
  id: string;
  input_revision_id: string;
  status: "queued" | "running" | "retry_wait" | "succeeded" | "failed" | "superseded";
  saved_property_showcase_id: string | null;
  error_message: string | null;
};

const errors: Record<number, string> = {
  401: "Your session expired. Sign in again to continue.",
  403: "Access denied.",
  404: "The draft or generation job is unavailable.",
  409: "This generation request conflicts with an earlier request.",
  422: "Check the saved draft and try again.",
};
const unavailable = { ok: false as const, status: 503, message: "Showcase generation is temporarily unavailable." };

export async function agentRequest<T>(path: string, body?: unknown): Promise<Result<T>> {
  const session = await sessionToken();
  if (
    typeof session?.accessToken !== "string" ||
    typeof session.expiresAt !== "number" ||
    session.expiresAt * 1000 <= Date.now()
  ) return { ok: false, status: 401, message: errors[401] };
  try {
    const { origin, serviceToken } = agentSettings();
    const response = await fetch(origin + path, {
      method: body === undefined ? "GET" : "POST",
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
      headers: {
        Authorization: `Bearer ${session.accessToken}`,
        "X-EstateFlow-Service-Token": serviceToken,
        "Content-Type": "application/json",
      },
    });
    if (response.ok) return { ok: true, data: await response.json() };
    return { ok: false, status: response.status, message: errors[response.status] ?? unavailable.message };
  } catch {
    return unavailable;
  }
}
