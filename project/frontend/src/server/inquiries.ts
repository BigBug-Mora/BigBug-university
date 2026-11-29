import "server-only";

import { agentSettings, engagementSettings } from "./config";
import { sessionToken } from "./session";

export type InboxItem = {
  id: string;
  listing_id: string;
  fact_key: string;
  display_name: string;
  question: string;
  request_count: number;
  latest_proposal_id: string | null;
};

export type AnswerEvidence = {
  value: string | number | boolean;
  unit: string | null;
  approximate: boolean | null;
  qualifier: string | null;
  certainty: string | null;
  source_kind: "seller";
};

export type AnswerProposal = {
  id: string;
  listing_id: string;
  action_id: string;
  group_id: string | null;
  conversation_id: string | null;
  reviewed_revision_id: string;
  fact_key: string;
  wording: string;
  evidence: AnswerEvidence;
  fact_version_id: string | null;
  shared_answer_id: string | null;
  applied_revision_id: string | null;
  visibility: "listing_property_chat";
};

export type ClarifyAnswer = {
  clarification: string;
};

export type SharedAnswerOut = {
  id: string;
  listing_id: string;
  fact_key: string;
  proposal_id: string;
  applied_revision_id: string;
  supersedes_answer_id: string | null;
  shared_at: string;
  group_id: string | null;
  resolution_id: string | null;
  delivered_count: number;
  visibility: "listing_property_chat";
};

export type DeclinedInquiryOut = {
  resolution_id: string;
  listing_id: string;
  group_id: string;
  fact_key: string;
  outcome: "declined";
  resolved_at: string;
  delivered_count: number;
};

export type InquiryResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; message: string };

async function callBackend<T>(
  settings: { origin: string; serviceToken: string },
  path: string,
  method: "GET" | "POST" = "GET",
  body?: unknown,
): Promise<InquiryResult<T>> {
  const session = await sessionToken();
  if (
    typeof session?.accessToken !== "string" ||
    typeof session.expiresAt !== "number" ||
    session.expiresAt * 1000 <= Date.now()
  ) {
    return { ok: false, status: 401, message: "Your session expired. Sign in again to continue." };
  }
  try {
    const response = await fetch(settings.origin + path, {
      method,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
      headers: {
        Authorization: `Bearer ${session.accessToken}`,
        "X-EstateFlow-Service-Token": settings.serviceToken,
        "Content-Type": "application/json",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.ok) {
      return { ok: true, data: (await response.json()) as T };
    }
    const payload = await response.json().catch(() => null);
    const detail = typeof payload?.detail === "string" && payload.detail.trim() ? payload.detail : null;
    const fallbacks: Record<number, string> = {
      401: "Your session expired. Sign in again to continue.",
      403: "Access denied.",
      404: "This inquiry or answer proposal is unavailable.",
      409: "This inquiry conflicts with a newer edit or decision. Refresh to review.",
      422: "Check the answer wording, value, and units, then try again.",
    };
    return {
      ok: false,
      status: response.status,
      message: detail ?? fallbacks[response.status] ?? "Inquiry service temporarily unavailable. Try again.",
    };
  } catch {
    return {
      ok: false,
      status: 503,
      message: "Inquiry service could not be reached. Retry to continue.",
    };
  }
}

export function listSellerInquiryInbox(listingId?: string) {
  const query = listingId ? `?listing_id=${listingId}` : "";
  return callBackend<InboxItem[]>(engagementSettings(), `/internal/seller-inquiries${query}`);
}

export function getSellerInquiryProposal(listingId: string, proposalId: string) {
  return callBackend<AnswerProposal>(
    engagementSettings(),
    `/internal/seller-inquiries/${listingId}/proposals/${proposalId}`,
  );
}

export function proposeGroupAnswer(listingId: string, groupId: string, actionId: string, text: string) {
  return callBackend<AnswerProposal | ClarifyAnswer>(
    agentSettings(),
    `/listings/${listingId}/inquiry-groups/${groupId}/answer-proposals`,
    "POST",
    { action_id: actionId, text },
  );
}

export function proposeChatAnswer(
  listingId: string,
  conversationId: string,
  actionId: string,
  text: string,
  target: { groupId?: string; factKey?: string },
) {
  return callBackend<AnswerProposal | ClarifyAnswer>(
    agentSettings(),
    `/listings/${listingId}/seller-chat/${conversationId}/answer-proposals`,
    "POST",
    {
      action_id: actionId,
      text,
      ...(target.groupId ? { group_id: target.groupId } : {}),
      ...(target.factKey ? { fact_key: target.factKey } : {}),
    },
  );
}

export function shareInquiryProposal(listingId: string, proposalId: string, actionId: string) {
  return callBackend<SharedAnswerOut>(
    engagementSettings(),
    `/internal/seller-inquiries/${listingId}/proposals/${proposalId}/share`,
    "POST",
    { action_id: actionId },
  );
}

export function declineInquiryGroup(listingId: string, groupId: string, actionId: string) {
  return callBackend<DeclinedInquiryOut>(
    engagementSettings(),
    `/internal/seller-inquiries/${listingId}/groups/${groupId}/decline`,
    "POST",
    { action_id: actionId },
  );
}
