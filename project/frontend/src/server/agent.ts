import "server-only";

import { agentSettings } from "./config";
import { sessionToken } from "./session";
import type { Result } from "./property";

export type SpecialistJob = {
  id: string;
  input_revision_id: string;
  status: "queued" | "running" | "retry_wait" | "succeeded" | "failed" | "superseded";
  error_message: string | null;
};

export type ShowcaseJob = SpecialistJob & { saved_property_showcase_id: string | null };
export type InspectionJob = SpecialistJob & {
  report?: {
    findings: {
      category: string;
      photo_ids: string[];
      field_key: string | null;
      observation: string;
      uncertainty: string;
      suggested_action: string;
    }[];
  } | null;
};

const errors: Record<number, string> = {
  401: "Your session expired. Sign in again to continue.",
  403: "Access denied.",
  404: "The draft or requested item is unavailable.",
  409: "This request conflicts with an earlier action. Check the current status.",
  422: "Check the saved draft and try again.",
};
const unavailable = { ok: false as const, status: 503, message: "The assistant is temporarily unavailable." };

export async function agentRequest<T>(path: string, body?: unknown, options?: {
  timeoutMs?: number;
  staleProposalId?: string;
}): Promise<Result<T>> {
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
      signal: AbortSignal.timeout(options?.timeoutMs ?? 10000),
      headers: {
        Authorization: `Bearer ${session.accessToken}`,
        "X-EstateFlow-Service-Token": serviceToken,
        "Content-Type": "application/json",
      },
    });
    if (response.ok) return { ok: true, data: await response.json() };
    if (response.status === 409 && options?.staleProposalId) {
      const data = await response.json().catch(() => null);
      if (data?.status === "stale" && data.id === options.staleProposalId) return { ok: true, data };
    }
    if (response.status === 422 && path.includes("/seller-chat/")) {
      const data = await response.json().catch(() => null);
      if (data?.detail === "Enter phone and exact location details in the protected listing editor")
        return { ok: false, status: 422, message: "Enter phone and exact location details in the protected listing editor." };
    }
    return { ok: false, status: response.status, message: errors[response.status] ?? unavailable.message };
  } catch {
    return unavailable;
  }
}
