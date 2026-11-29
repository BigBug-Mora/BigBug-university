import "server-only";

import type { ChatMessage } from "./buyer-chat";
import { engagementSettings } from "./config";
import { sessionToken } from "./session";

export type DisclosureRequestKind = "phone" | "exact_location";
export type DisclosureStatus = "pending" | "granted" | "declined";

export type DisclosureRequestSummary = {
  id: string;
  listing_id: string;
  buyer_account_id: string;
  request_kind: DisclosureRequestKind;
  status: DisclosureStatus;
  requested_at: string;
  decision_id: string | null;
  outcome: "granted" | "declined" | null;
  decided_at: string | null;
  granted_detail_ids: string[];
};

export type CreateDisclosureResponse = {
  request: DisclosureRequestSummary;
  conversation_id: string;
  notice_message: ChatMessage;
};

export type ResolvedDisclosureItem = {
  private_detail_id: string;
  detail_kind: "phone" | "written_address" | "map_pin";
  slot_no: number;
  status: "active" | "unavailable";
  updated_at: string;
  retired_at: string | null;
  value: string | { latitude: string; longitude: string } | null;
};

export type BuyerDisclosureResult = {
  request: DisclosureRequestSummary;
  items: ResolvedDisclosureItem[];
};

export type SellerListingSummary = {
  listing_id: string;
  property_type: string;
  district: string | null;
  town: string | null;
  headline: string | null;
  published: boolean;
};

export type SellerDetailMeta = {
  id: string;
  detail_kind: "phone" | "written_address" | "map_pin";
  slot_no: number;
  updated_at: string;
  retired_at: string | null;
};

export type SellerInboxResponse = {
  listings: SellerListingSummary[];
  requests: DisclosureRequestSummary[];
};

export type SellerListingDisclosuresResponse = {
  listing: SellerListingSummary;
  details: SellerDetailMeta[];
  requests: DisclosureRequestSummary[];
};

export type DecideDisclosureResponse = {
  request: DisclosureRequestSummary;
  conversation_id: string;
  notice_message: ChatMessage;
};

export type DisclosureResult<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; message: string };

async function callEngagement<T>(
  path: string,
  method: "GET" | "POST" = "GET",
  body?: unknown,
): Promise<DisclosureResult<T>> {
  const session = await sessionToken();
  if (
    typeof session?.accessToken !== "string" ||
    typeof session.expiresAt !== "number" ||
    session.expiresAt * 1000 <= Date.now()
  ) {
    return { ok: false, status: 401, message: "Your session expired. Sign in again to continue." };
  }
  try {
    const { origin, serviceToken } = engagementSettings();
    const response = await fetch(origin + path, {
      method,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10000),
      headers: {
        Authorization: `Bearer ${session.accessToken}`,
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
    const fallbacks: Record<number, string> = {
      401: "Your session expired. Sign in again to continue.",
      403: "Access denied.",
      404: "This disclosure request is unavailable.",
      409: "A matching disclosure request already exists or conflicted. Refresh to review.",
      422: "Check your disclosure request selection and try again.",
    };
    return {
      ok: false,
      status: response.status,
      message: detail ?? fallbacks[response.status] ?? "Disclosure service temporarily unavailable. Try again.",
    };
  } catch {
    return {
      ok: false,
      status: 503,
      message: "Disclosure service could not be reached. Try again.",
    };
  }
}

export function createDisclosureRequest(
  listingId: string,
  requestKind: DisclosureRequestKind,
  actionId: string,
) {
  return callEngagement<CreateDisclosureResponse>("/disclosures/requests", "POST", {
    listing_id: listingId,
    request_kind: requestKind,
    action_id: actionId,
  });
}

export function listBuyerListingDisclosures(listingId: string) {
  return callEngagement<DisclosureRequestSummary[]>(`/disclosures/listings/${listingId}`);
}

export function getBuyerDisclosureResult(requestId: string) {
  return callEngagement<BuyerDisclosureResult>(`/disclosures/requests/${requestId}`);
}

export function listSellerDisclosures() {
  return callEngagement<SellerInboxResponse>("/seller/disclosures");
}

export function getSellerListingDisclosures(listingId: string) {
  return callEngagement<SellerListingDisclosuresResponse>(`/seller/disclosures/listings/${listingId}`);
}

export function decideDisclosureRequest(
  requestId: string,
  payload: {
    action_id: string;
    outcome: "granted" | "declined";
    private_detail_ids?: string[];
  },
) {
  return callEngagement<DecideDisclosureResponse>(
    `/seller/disclosures/requests/${requestId}/decide`,
    "POST",
    payload,
  );
}
