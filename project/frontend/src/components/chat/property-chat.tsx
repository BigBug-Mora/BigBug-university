"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";
import { submitDisclosureRequest } from "@/components/disclosures/request-action";
import { formatDisclosureStatusLabel } from "@/lib/disclosure-format";
import { listingDisclosureHref } from "@/lib/search-navigation";
import type {
  ChatMessage, ChatReplyActions, ChatTurn, ConversationHistory, DisclosureNotice,
  InquiryDelivery, InquiryProgress,
} from "@/server/buyer-chat";
import type { DisclosureRequestKind, DisclosureRequestSummary } from "@/server/disclosures";

type PendingTurn = {
  clientActionId: string;
  message: string;
};

type Props = {
  accountId: string;
  listingId: string;
  conversationId: string;
  searchQuery: string;
  initialMessages: ChatMessage[];
  latestTurn: ChatTurn | null;
  initialDisclosures: DisclosureRequestSummary[];
};

const PENDING_EVENT = "estateflow:pending-turn-change";

function storageKey(accountId: string, conversationId: string) {
  return `estateflow:pending-turn:${accountId}:${conversationId}`;
}

function readPendingRaw(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

function parsePending(raw: string | null): PendingTurn | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<PendingTurn>;
    if (typeof parsed.clientActionId === "string" && typeof parsed.message === "string" && parsed.message.trim()) {
      return { clientActionId: parsed.clientActionId, message: parsed.message };
    }
  } catch {
    // Ignore malformed storage entries.
  }
  return null;
}

function savePending(key: string, pending: PendingTurn | null) {
  try {
    if (pending) {
      sessionStorage.setItem(key, JSON.stringify(pending));
    } else {
      sessionStorage.removeItem(key);
    }
    window.dispatchEvent(new Event(PENDING_EVENT));
  } catch {
    // Ignore storage unavailability.
  }
}

function subscribePending(onStoreChange: () => void) {
  window.addEventListener("storage", onStoreChange);
  window.addEventListener(PENDING_EVENT, onStoreChange);
  return () => {
    window.removeEventListener("storage", onStoreChange);
    window.removeEventListener(PENDING_EVENT, onStoreChange);
  };
}

function confirmStorageKey(accountId: string, conversationId: string, offerId: string) {
  return `estateflow:inquiry-confirm:${accountId}:${conversationId}:${offerId}`;
}

function readConfirmAction(key: string): string | null {
  try {
    const val = sessionStorage.getItem(key);
    return val && val.trim() ? val : null;
  } catch {
    return null;
  }
}

function saveConfirmAction(key: string, actionId: string | null) {
  try {
    if (actionId) sessionStorage.setItem(key, actionId);
    else sessionStorage.removeItem(key);
  } catch {
    // Ignore storage unavailability.
  }
}

function inquiryStatusText(status: InquiryProgress["status"]): string {
  if (status === "pending") return "Waiting for seller response.";
  if (status === "answered") return "Answered by seller.";
  return "Declined by seller.";
}

function ActionSummary({
  messageId,
  actions,
  inquiry,
  availableAlready,
  confirmingOfferId,
  hasRetryConfirm,
  listingId,
  searchQuery,
  disclosures,
  busyKind,
  onConfirmInquiry,
  onRequestDisclosure,
}: {
  messageId: string;
  actions: ChatReplyActions | null;
  inquiry: InquiryProgress | null | undefined;
  availableAlready: boolean;
  confirmingOfferId: string | null;
  hasRetryConfirm: boolean;
  listingId: string;
  searchQuery: string;
  disclosures: DisclosureRequestSummary[];
  busyKind: DisclosureRequestKind | null;
  onConfirmInquiry: (offerId: string) => void;
  onRequestDisclosure: (kind: DisclosureRequestKind) => void;
}) {
  if (!actions) return null;
  if (actions.action_kind === "grounded_answer") {
    return (
      <p className="chat-action-meta">
        Grounded in listing evidence: {actions.cited_fact_keys.join(", ")}
      </p>
    );
  }
  if (actions.action_kind === "offer_inquiry") {
    const confirmingThis = confirmingOfferId === messageId;
    return (
      <div
        className="chat-action-card"
        data-testid="chat-offer-card"
        data-fact-key={actions.fact_key}
        data-offer-id={messageId}
        data-inquiry-status={inquiry?.status ?? (availableAlready ? "available" : "unconfirmed")}
      >
        <strong>Offer to ask the seller</strong>
        <p>
          Fact key: <code>{actions.fact_key}</code> ({actions.key_status === "existing" ? "existing key" : "proposed new key"})
        </p>
        <p>{actions.question_summary}</p>
        {inquiry ? (
          <p className="chat-action-note" data-testid="chat-offer-status">
            {inquiryStatusText(inquiry.status)}
          </p>
        ) : availableAlready ? (
          <p className="chat-action-note" data-testid="chat-offer-status">
            This detail is already available — ask about it in chat to view the current answer.
          </p>
        ) : (
          <div className="search-actions">
            <button
              type="button"
              className="button button-primary"
              disabled={confirmingOfferId !== null}
              onClick={() => onConfirmInquiry(messageId)}
            >
              {confirmingThis ? "Confirming…" : hasRetryConfirm ? "Retry confirmation" : "Ask the seller"}
            </button>
          </div>
        )}
      </div>
    );
  }
  if (actions.action_kind === "request_phone" || actions.action_kind === "request_exact_location") {
    const kind = actions.request_kind;
    const latest = disclosures.find((item) => item.request_kind === kind) ?? null;
    const isPending = latest?.status === "pending";
    return (
      <div className="chat-action-card" data-testid="chat-private-intent-card" data-action-kind={actions.action_kind}>
        <strong>{actions.label}</strong>
        <p className="chat-action-note">
          Uses the same protected permission request flow as the listing page.
        </p>
        <div className="search-actions">
          {!isPending && (
            <button
              type="button"
              className="button button-primary"
              disabled={busyKind !== null}
              onClick={() => onRequestDisclosure(kind)}
            >
              {busyKind === kind ? "Requesting…" : actions.label}
            </button>
          )}
          {latest && (
            <Link className="button" href={listingDisclosureHref(listingId, latest.id, searchQuery)}>
              {latest.status === "granted" ? "Open protected result" : "View request status"}
            </Link>
          )}
        </div>
      </div>
    );
  }
  return null;
}

function DisclosureNoticeCard({
  notice,
  listingId,
  searchQuery,
}: {
  notice: DisclosureNotice;
  listingId: string;
  searchQuery: string;
}) {
  const kindLabel = notice.request_kind === "phone" ? "Phone number request" : "Exact location request";
  const statusLabel = formatDisclosureStatusLabel(notice.notice_status);
  return (
    <div
      className="chat-action-card"
      data-testid="chat-disclosure-notice"
      data-request-id={notice.request_id}
      data-request-kind={notice.request_kind}
      data-notice-status={notice.notice_status}
    >
      <strong>{kindLabel} · {statusLabel}</strong>
      {notice.current_status !== notice.notice_status && (
        <p className="chat-action-note">
          Current request status: {formatDisclosureStatusLabel(notice.current_status)}
        </p>
      )}
      <p>
        <Link href={listingDisclosureHref(listingId, notice.request_id, searchQuery)}>
          {notice.current_status === "granted" ? "Open protected result" : "View request status"}
        </Link>
      </p>
    </div>
  );
}

function InquiryDeliveryCard({ delivery, sequenceNo }: { delivery: InquiryDelivery; sequenceNo: number }) {
  if (delivery.outcome === "answered") {
    return (
      <article
        className="chat-message chat-message-agent"
        data-testid="chat-shared-answer"
        data-fact-key={delivery.fact_key}
        data-resolution-id={delivery.resolution_id}
        data-sequence-no={sequenceNo}
      >
        <header className="chat-message-author">Seller answer · {delivery.display_name}</header>
        <p className="chat-action-note">Question: {delivery.original_question}</p>
        <p>{delivery.wording}</p>
      </article>
    );
  }
  return (
    <article
      className="chat-message chat-message-agent"
      data-testid="chat-inquiry-status"
      data-fact-key={delivery.fact_key}
      data-outcome={delivery.outcome}
      data-resolution-id={delivery.resolution_id}
      data-sequence-no={sequenceNo}
    >
      <header className="chat-message-author">Inquiry declined · {delivery.display_name}</header>
      <p className="chat-action-note">Question: {delivery.original_question}</p>
      <p>The seller declined this inquiry without sharing a fact.</p>
    </article>
  );
}

function mergeSingleMessage(existing: ChatMessage[], item: ChatMessage): ChatMessage[] {
  const byId = new Map<string, ChatMessage>();
  for (const current of existing) byId.set(current.id, current);
  byId.set(item.id, item);
  return Array.from(byId.values()).sort((a, b) => a.sequence_no - b.sequence_no);
}

function mergeMessages(existing: ChatMessage[], userMsg: ChatMessage, replyMsg: ChatMessage): ChatMessage[] {
  return mergeSingleMessage(mergeSingleMessage(existing, userMsg), replyMsg);
}

export function PropertyChat({
  accountId,
  listingId,
  conversationId,
  searchQuery,
  initialMessages,
  latestTurn,
  initialDisclosures,
}: Props) {
  const router = useRouter();
  const key = storageKey(accountId, conversationId);
  const [prevInitialMessages, setPrevInitialMessages] = useState(initialMessages);
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  if (initialMessages !== prevInitialMessages) {
    setPrevInitialMessages(initialMessages);
    setMessages(initialMessages);
  }
  const [disclosures, setDisclosures] = useState<DisclosureRequestSummary[]>(initialDisclosures);
  const [busyDisclosureKind, setBusyDisclosureKind] = useState<DisclosureRequestKind | null>(null);
  const [confirmingOfferId, setConfirmingOfferId] = useState<string | null>(null);
  const [availableOfferIds, setAvailableOfferIds] = useState<string[]>([]);
  const [retryOfferIds, setRetryOfferIds] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const pendingRaw = useSyncExternalStore(subscribePending, () => readPendingRaw(key), () => null);
  const pending = parsePending(pendingRaw);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const stored = parsePending(readPendingRaw(key));
    if (!stored) return;
    const completed = initialMessages.some(
      (msg) => msg.message_kind === "agent_reply" && msg.client_action_id === stored.clientActionId,
    );
    if (completed || (latestTurn?.client_action_id === stored.clientActionId && latestTurn.status === "completed")) {
      savePending(key, null);
    }
  }, [key, initialMessages, latestTurn]);

  async function reloadAuthoritativeHistory() {
    const response = await fetch(`/api/buyer/chats/${conversationId}?listing_id=${listingId}`, {
      cache: "no-store",
    });
    if (response.ok) {
      const history = (await response.json()) as ConversationHistory;
      setMessages(history.messages);
    }
    router.refresh();
  }

  async function handleConfirmInquiry(offerId: string) {
    if (confirmingOfferId) return;
    const cKey = confirmStorageKey(accountId, conversationId, offerId);
    const actionId = readConfirmAction(cKey) ?? crypto.randomUUID();
    saveConfirmAction(cKey, actionId);
    setConfirmingOfferId(offerId);
    setError("");
    try {
      const response = await fetch(`/api/buyer/chats/${conversationId}/inquiry-offers/${offerId}/confirm`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action_id: actionId }),
      });
      const payload = await response.json().catch(() => null);
      if (response.ok && payload && (payload.outcome === "confirmed" || payload.outcome === "available")) {
        saveConfirmAction(cKey, null);
        setRetryOfferIds((prev) => prev.filter((id) => id !== offerId));
        if (payload.outcome === "available") {
          setAvailableOfferIds((prev) => (prev.includes(offerId) ? prev : [...prev, offerId]));
        }
        await reloadAuthoritativeHistory();
        return;
      }
      if (response.status === 401) {
        setError("Your session expired. Sign in again to continue.");
        return;
      }
      setRetryOfferIds((prev) => (prev.includes(offerId) ? prev : [...prev, offerId]));
      setError(typeof payload?.detail === "string" ? payload.detail : "Could not confirm inquiry. Retry to continue.");
    } catch {
      setRetryOfferIds((prev) => (prev.includes(offerId) ? prev : [...prev, offerId]));
      setError("Connection interrupted while confirming inquiry. Retry to keep the same submission.");
    } finally {
      setConfirmingOfferId(null);
    }
  }

  async function sendTurn(turn: PendingTurn) {
    if (submitting) return;
    setSubmitting(true);
    setError("");
    savePending(key, turn);

    try {
      const response = await fetch(`/api/buyer/chats/${conversationId}/turns`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          listing_id: listingId,
          client_action_id: turn.clientActionId,
          message: turn.message,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (response.ok && payload?.user_message && payload?.reply_message) {
        setMessages((prev) => mergeMessages(prev, payload.user_message, payload.reply_message));
        savePending(key, null);
        setDraft("");
        return;
      }
      if (response.status === 401) {
        setError("Your session expired. Sign in again to continue.");
        return;
      }
      setError(typeof payload?.detail === "string" ? payload.detail : "Could not send message. Retry to continue.");
    } catch {
      setError("Connection interrupted before the reply arrived. Retry to keep the same submission.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDisclosureRequest(kind: DisclosureRequestKind) {
    if (busyDisclosureKind) return;
    setBusyDisclosureKind(kind);
    setError("");
    const result = await submitDisclosureRequest(accountId, listingId, kind);
    setBusyDisclosureKind(null);
    if (result.ok) {
      setDisclosures((prev) => [result.request, ...prev.filter((item) => item.id !== result.request.id)]);
      setMessages((prev) => mergeSingleMessage(prev, result.noticeMessage));
      return;
    }
    setError(result.message);
    if (result.status === 409) {
      const refreshed = await fetch(`/api/buyer/listings/${listingId}/disclosures`, { cache: "no-store" })
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null);
      if (Array.isArray(refreshed)) {
        setDisclosures(refreshed as DisclosureRequestSummary[]);
      }
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || pending) return;
    const trimmed = draft.trim();
    if (!trimmed || trimmed.length > 1000) {
      setError("Enter a question in 1,000 characters or fewer.");
      return;
    }
    await sendTurn({ clientActionId: crypto.randomUUID(), message: trimmed });
  }

  return (
    <section className="chat-shell" aria-label="Property Chat">
      <div className="chat-messages" data-testid="chat-messages">
        {messages.length === 0 ? (
          <p className="chat-empty">
            Ask about published facts, missing details, or whether you can request private contact or location details.
          </p>
        ) : (
          messages.map((msg) => {
            if (msg.message_kind === "disclosure_status" && msg.disclosure_notice) {
              return (
                <article
                  key={msg.id}
                  className="chat-message chat-message-agent"
                  data-sequence-no={msg.sequence_no}
                >
                  <header className="chat-message-author">Private disclosure status</header>
                  <DisclosureNoticeCard
                    notice={msg.disclosure_notice}
                    listingId={listingId}
                    searchQuery={searchQuery}
                  />
                </article>
              );
            }
            if ((msg.message_kind === "shared_answer" || msg.message_kind === "inquiry_status") && msg.inquiry_delivery) {
              return <InquiryDeliveryCard key={msg.id} delivery={msg.inquiry_delivery} sequenceNo={msg.sequence_no} />;
            }
            return (
              <article
                key={msg.id}
                className={`chat-message ${msg.message_kind === "user_text" ? "chat-message-user" : "chat-message-agent"}`}
                data-testid={msg.message_kind === "user_text" ? "chat-user-message" : "chat-agent-message"}
                data-sequence-no={msg.sequence_no}
              >
                <header className="chat-message-author">
                  {msg.message_kind === "user_text" ? "You" : "Buyer Agent"}
                </header>
                {msg.body && <p>{msg.body}</p>}
                {msg.message_kind === "agent_reply" && (
                  <ActionSummary
                    messageId={msg.id}
                    actions={msg.reply_actions}
                    inquiry={msg.inquiry}
                    availableAlready={availableOfferIds.includes(msg.id)}
                    confirmingOfferId={confirmingOfferId}
                    hasRetryConfirm={retryOfferIds.includes(msg.id) || readConfirmAction(confirmStorageKey(accountId, conversationId, msg.id)) !== null}
                    listingId={listingId}
                    searchQuery={searchQuery}
                    disclosures={disclosures}
                    busyKind={busyDisclosureKind}
                    onConfirmInquiry={handleConfirmInquiry}
                    onRequestDisclosure={handleDisclosureRequest}
                  />
                )}
              </article>
            );
          })
        )}
      </div>

      {pending && (
        <div className="chat-pending-banner" role="status" data-testid="pending-turn-banner">
          <p>Pending question: “{pending.message}”</p>
          <div className="search-actions">
            <button
              type="button"
              className="button button-primary"
              disabled={submitting}
              onClick={() => sendTurn(pending)}
            >
              {submitting ? "Retrying…" : "Retry pending submission"}
            </button>
            <button
              type="button"
              className="button"
              disabled={submitting}
              onClick={() => {
                savePending(key, null);
                setError("");
              }}
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="chat-error">
          {error}
        </p>
      )}

      <form onSubmit={handleSubmit} className="chat-form">
        <label>
          Ask about this property
          <textarea
            name="message"
            rows={3}
            maxLength={1000}
            required
            value={draft}
            disabled={submitting || pending !== null}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Does it have parking? Is it covered?"
          />
        </label>
        <div className="search-actions">
          <button type="submit" className="button button-primary" disabled={submitting || pending !== null}>
            {submitting ? "Sending…" : "Send message"}
          </button>
        </div>
      </form>
    </section>
  );
}
