"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import type { ChatMessage, ChatReplyActions, ChatTurn } from "@/server/buyer-chat";

type PendingTurn = {
  clientActionId: string;
  message: string;
};

type Props = {
  accountId: string;
  listingId: string;
  conversationId: string;
  initialMessages: ChatMessage[];
  latestTurn: ChatTurn | null;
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

function ActionSummary({ actions }: { actions: ChatReplyActions | null }) {
  if (!actions) return null;
  if (actions.action_kind === "grounded_answer") {
    return (
      <p className="chat-action-meta">
        Grounded in listing evidence: {actions.cited_fact_keys.join(", ")}
      </p>
    );
  }
  if (actions.action_kind === "offer_inquiry") {
    return (
      <div className="chat-action-card" data-testid="chat-offer-card" data-fact-key={actions.fact_key}>
        <strong>Offer to ask the seller</strong>
        <p>
          Fact key: <code>{actions.fact_key}</code> ({actions.key_status === "existing" ? "existing key" : "proposed new key"})
        </p>
        <p>{actions.question_summary}</p>
        <p className="chat-action-note">
          Seller inquiry confirmation and grouped answers become available in Phase 13.
        </p>
      </div>
    );
  }
  if (actions.action_kind === "request_phone" || actions.action_kind === "request_exact_location") {
    return (
      <div className="chat-action-card" data-testid="chat-private-intent-card" data-action-kind={actions.action_kind}>
        <strong>{actions.label}</strong>
        <p className="chat-action-note">
          Private {actions.request_kind === "phone" ? "phone number" : "exact location"} requests use the dedicated disclosure flow opening in Phase 14.
        </p>
      </div>
    );
  }
  return null;
}

function mergeMessages(existing: ChatMessage[], userMsg: ChatMessage, replyMsg: ChatMessage): ChatMessage[] {
  const byId = new Map<string, ChatMessage>();
  for (const item of existing) byId.set(item.id, item);
  byId.set(userMsg.id, userMsg);
  byId.set(replyMsg.id, replyMsg);
  return Array.from(byId.values()).sort((a, b) => a.sequence_no - b.sequence_no);
}

export function PropertyChat({ accountId, listingId, conversationId, initialMessages, latestTurn }: Props) {
  const key = storageKey(accountId, conversationId);
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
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
          messages.map((msg) => (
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
              {msg.message_kind === "agent_reply" && <ActionSummary actions={msg.reply_actions} />}
            </article>
          ))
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
