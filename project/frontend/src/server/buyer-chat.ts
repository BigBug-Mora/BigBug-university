import "server-only";

import { agentSettings, buyerSearchEnabled, engagementSettings } from "./config";
import { sessionToken } from "./session";

export type ChatReplyActions =
  | { action_kind: "grounded_answer"; cited_fact_keys: string[] }
  | {
      action_kind: "offer_inquiry";
      fact_key: string;
      key_status: "existing" | "proposed";
      proposed_definition?: {
        display_name: string;
        value_kind: "number" | "boolean" | "text";
        canonical_unit?: string | null;
        applicable_property_types: string[];
      } | null;
      question_summary: string;
      cited_fact_keys?: string[];
    }
  | { action_kind: "request_phone"; request_kind: "phone"; label: string }
  | { action_kind: "request_exact_location"; request_kind: "exact_location"; label: string }
  | { action_kind: "clarify" };

export type DisclosureNotice = {
  request_id: string;
  request_kind: "phone" | "exact_location";
  notice_status: "pending" | "granted" | "declined";
  current_status: "pending" | "granted" | "declined";
  decision_id: string | null;
};

export type InquiryProgress = {
  inquiry_id: string;
  status: "pending" | "answered" | "declined";
};

export type InquiryDelivery = {
  inquiry_id: string;
  group_id: string;
  resolution_id: string;
  fact_key: string;
  display_name: string;
  original_question: string;
  outcome: "answered" | "declined";
  answer_id: string | null;
  applied_revision_id: string | null;
  wording: string | null;
  resolved_at: string;
};

export type ConfirmInquiryResponse =
  | { outcome: "confirmed"; inquiry_id: string; status: "pending" | "answered" | "declined" }
  | { outcome: "available" };

export type ChatMessage = {
  id: string;
  conversation_id: string;
  turn_id: string | null;
  client_action_id?: string | null;
  sequence_no: number;
  message_kind: string;
  body: string | null;
  reply_actions: ChatReplyActions | null;
  disclosure_notice?: DisclosureNotice | null;
  inquiry?: InquiryProgress | null;
  inquiry_delivery?: InquiryDelivery | null;
  created_at: string;
};

export type ChatTurn = {
  id: string;
  conversation_id: string;
  client_action_id: string;
  status: "pending" | "running" | "completed" | "failed";
  attempt_no: number;
  failure_code: string | null;
  created_at: string;
  finished_at: string | null;
};

export type ConversationHistory = {
  conversation: {
    id: string;
    listing_id: string;
    participant_account_id: string;
    chat_kind: string;
    created_at: string;
  };
  messages: ChatMessage[];
  latest_turn: ChatTurn | null;
};

export type ChatResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; message: string };

async function validAccessToken(): Promise<string | null> {
  const session = await sessionToken();
  if (
    typeof session?.accessToken !== "string" ||
    typeof session.expiresAt !== "number" ||
    session.expiresAt * 1000 <= Date.now()
  ) {
    return null;
  }
  return session.accessToken;
}

async function callBackend<T>(
  origin: string,
  serviceToken: string,
  path: string,
  method: "GET" | "POST",
  body?: unknown,
  timeoutMs = 10000,
): Promise<ChatResult<T>> {
  const token = await validAccessToken();
  if (!token) {
    return { ok: false, status: 401, message: "Your session expired. Sign in again to continue." };
  }
  try {
    const response = await fetch(origin + path, {
      method,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(timeoutMs),
      headers: {
        Authorization: `Bearer ${token}`,
        "X-EstateFlow-Service-Token": serviceToken,
        "Content-Type": "application/json",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.ok) {
      return { ok: true, data: (await response.json()) as T };
    }
    const payload = await response.json().catch(() => null);
    const detail = typeof payload?.detail === "string" && payload.detail.trim() ? payload.detail : null;
    const messages: Record<number, string> = {
      401: "Your session expired. Sign in again to continue.",
      403: "Access denied.",
      404: "This chat is unavailable.",
      409: "Another request for this chat is in progress or conflicted. Retry in a moment.",
      422: "Check your message and try again.",
    };
    return {
      ok: false,
      status: response.status,
      message: detail ?? messages[response.status] ?? "Property Chat is temporarily unavailable. Retry to continue.",
    };
  } catch {
    return {
      ok: false,
      status: 503,
      message: "Property Chat could not reach the server. Retry with the same message.",
    };
  }
}

export async function openBuyerChat(listingId: string): Promise<ChatResult<{ conversation_id: string; listing_id: string }>> {
  if (!buyerSearchEnabled()) {
    return { ok: false, status: 503, message: "Property Chat is not configured in this environment." };
  }
  const { origin, serviceToken } = agentSettings();
  return callBackend(origin, serviceToken, "/buyer/chats", "POST", { listing_id: listingId });
}

export async function readBuyerChatHistory(conversationId: string, listingId: string): Promise<ChatResult<ConversationHistory>> {
  const { origin, serviceToken } = engagementSettings();
  return callBackend(origin, serviceToken, `/conversations/${conversationId}?listing_id=${listingId}`, "GET");
}

export async function submitBuyerChatTurn(
  conversationId: string,
  listingId: string,
  clientActionId: string,
  message: string,
): Promise<ChatResult<{
  status: "completed";
  conversation_id: string;
  turn: ChatTurn;
  user_message: ChatMessage;
  reply_message: ChatMessage;
}>> {
  if (!buyerSearchEnabled()) {
    return { ok: false, status: 503, message: "Property Chat is not configured in this environment." };
  }
  const { origin, serviceToken } = agentSettings();
  return callBackend(
    origin,
    serviceToken,
    `/buyer/chats/${conversationId}/turns`,
    "POST",
    { listing_id: listingId, client_action_id: clientActionId, message },
    25000,
  );
}

export async function confirmBuyerInquiry(
  conversationId: string,
  offerId: string,
  actionId: string,
): Promise<ChatResult<ConfirmInquiryResponse>> {
  if (!buyerSearchEnabled()) {
    return { ok: false, status: 503, message: "Property Chat is not configured in this environment." };
  }
  const { origin, serviceToken } = agentSettings();
  return callBackend(
    origin,
    serviceToken,
    `/buyer/chats/${conversationId}/inquiry-offers/${offerId}/confirm`,
    "POST",
    { action_id: actionId },
    25000,
  );
}
