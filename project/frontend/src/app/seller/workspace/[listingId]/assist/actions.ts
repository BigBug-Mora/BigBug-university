"use server";

import { revalidatePath } from "next/cache";
import { agentRequest, type InspectionJob } from "@/server/agent";
import type { History, Proposal } from "./types";

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const invalid = { ok: false as const, status: 422, message: "Check the selected draft or message." };
const chatPath = (listing: string) => `/listings/${listing}/seller-chat`;

export async function loadConversation(listing: string, conversation?: string, before?: number) {
  if (!uuid.test(listing) || (conversation !== undefined && !uuid.test(conversation))
    || (before !== undefined && (!conversation || !Number.isSafeInteger(before) || before < 1))) return invalid;
  const path = chatPath(listing);
  if (conversation === undefined) {
    const opened = await agentRequest<{ conversation_id: string }>(path, {});
    if (!opened.ok) return opened;
    conversation = opened.data.conversation_id;
  }
  return agentRequest<History>(`${path}/${conversation}${before === undefined ? "" : `?before=${before}`}`);
}

export async function submitSellerTurn(listing: string, conversation: string, action: string, text: string) {
  if (![listing, conversation, action].every((value) => uuid.test(value))
    || typeof text !== "string" || !text.trim() || [...text].length > 1000) return invalid;
  return agentRequest<{ status: "running" | "completed" }>(`${chatPath(listing)}/${conversation}/turns`,
    { client_action_id: action, text }, { timeoutMs: 25000 });
}

export async function decideSellerProposal(listing: string, conversation: string, proposal: string, decision: "confirm" | "reject") {
  if (![listing, conversation, proposal].every((value) => uuid.test(value)) || !["confirm", "reject"].includes(decision)) return invalid;
  const result = await agentRequest<Proposal>(`${chatPath(listing)}/${conversation}/proposals/${proposal}/decision`,
    { decision }, { staleProposalId: proposal, timeoutMs: 18000 });
  if (result.ok && (result.data.status === "confirmed" || result.data.status === "stale"))
    revalidatePath(`/seller/workspace/${listing}`);
  return result;
}

export async function startInspection(listing: string, revision: string, action: string) {
  if (![listing, revision, action].every((value) => uuid.test(value))) return invalid;
  return agentRequest<InspectionJob>("/jobs", { job_kind: "inspect_listing", listing_id: listing,
    listing_revision_id: revision, request_action_id: action });
}

export async function latestInspection(listing: string) {
  if (!uuid.test(listing)) return invalid;
  return agentRequest<InspectionJob | null>(`/listings/${listing}/inspection-job`);
}
