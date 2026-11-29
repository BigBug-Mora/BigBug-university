"use client";

import type { ChatMessage } from "@/server/buyer-chat";
import type { DisclosureRequestKind, DisclosureRequestSummary } from "@/server/disclosures";

export type DisclosureSubmissionResult =
  | {
      ok: true;
      request: DisclosureRequestSummary;
      conversationId: string;
      noticeMessage: ChatMessage;
    }
  | { ok: false; status: number; message: string };

function actionStorageKey(accountId: string, listingId: string, kind: DisclosureRequestKind) {
  return `estateflow:pending-disclosure:${accountId}:${listingId}:${kind}`;
}

export function getOrCreateDisclosureActionId(
  accountId: string,
  listingId: string,
  kind: DisclosureRequestKind,
): string {
  const key = actionStorageKey(accountId, listingId, kind);
  try {
    const existing = sessionStorage.getItem(key);
    if (existing && /^[a-f0-9-]{36}$/i.test(existing)) return existing;
    const created = crypto.randomUUID();
    sessionStorage.setItem(key, created);
    return created;
  } catch {
    return crypto.randomUUID();
  }
}

export function clearDisclosureActionId(
  accountId: string,
  listingId: string,
  kind: DisclosureRequestKind,
) {
  try {
    sessionStorage.removeItem(actionStorageKey(accountId, listingId, kind));
  } catch {
    // Ignore storage unavailability.
  }
}

export async function submitDisclosureRequest(
  accountId: string,
  listingId: string,
  kind: DisclosureRequestKind,
): Promise<DisclosureSubmissionResult> {
  const actionId = getOrCreateDisclosureActionId(accountId, listingId, kind);
  try {
    const response = await fetch(`/api/buyer/listings/${listingId}/disclosures`, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ request_kind: kind, action_id: actionId }),
    });
    const payload = await response.json().catch(() => null);
    if (response.ok && payload?.request && payload?.notice_message) {
      clearDisclosureActionId(accountId, listingId, kind);
      return {
        ok: true,
        request: payload.request as DisclosureRequestSummary,
        conversationId: String(payload.conversation_id),
        noticeMessage: payload.notice_message as ChatMessage,
      };
    }
    if (response.status === 409) {
      clearDisclosureActionId(accountId, listingId, kind);
    }
    return {
      ok: false,
      status: response.status,
      message:
        typeof payload?.detail === "string"
          ? payload.detail
          : "Could not submit your request. Try again.",
    };
  } catch {
    return {
      ok: false,
      status: 503,
      message: "Connection interrupted. Retry to submit the same request.",
    };
  }
}

