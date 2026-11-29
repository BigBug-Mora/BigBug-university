"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { AnswerProposal, InboxItem, SharedAnswerOut } from "@/server/inquiries";
import { declineSellerInquiry, prepareInquiryAnswer } from "../actions";
import { InquiryReviewCard } from "./inquiry-review-card";

function actionStorageKey(kind: "propose" | "decline", listingId: string, groupId: string) {
  return `estateflow:inquiry-${kind}:${listingId}:${groupId}`;
}

function readStoredAction(key: string): { actionId: string; text?: string } | null {
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { actionId?: unknown; text?: unknown };
    if (typeof parsed.actionId === "string" && parsed.actionId.trim()) {
      return {
        actionId: parsed.actionId,
        text: typeof parsed.text === "string" ? parsed.text : undefined,
      };
    }
  } catch {
    // Ignore storage errors.
  }
  return null;
}

function writeStoredAction(key: string, value: { actionId: string; text?: string } | null) {
  try {
    if (value) sessionStorage.setItem(key, JSON.stringify(value));
    else sessionStorage.removeItem(key);
  } catch {
    // Ignore storage errors.
  }
}

function InquiryGroupCard({
  listingId,
  item,
  initialProposal,
  currentRevisionId,
  onShared,
  onDeclined,
}: {
  listingId: string;
  item: InboxItem;
  initialProposal: AnswerProposal | null;
  currentRevisionId: string;
  onShared: (shared: SharedAnswerOut) => void;
  onDeclined: (group: InboxItem) => void;
}) {
  const router = useRouter();
  const proposeKey = actionStorageKey("propose", listingId, item.id);
  const declineKey = actionStorageKey("decline", listingId, item.id);

  const [wording, setWording] = useState(initialProposal?.wording ?? "");
  const [proposal, setProposal] = useState<AnswerProposal | null>(initialProposal);
  const [clarification, setClarification] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"propose" | "decline" | null>(null);
  const [hasProposeRetry, setHasProposeRetry] = useState(() => readStoredAction(proposeKey) !== null);
  const [hasDeclineRetry, setHasDeclineRetry] = useState(() => readStoredAction(declineKey) !== null);

  async function handlePrepare(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const trimmed = wording.trim();
    if (!trimmed) {
      setError("Enter your answer wording before preparing a review.");
      return;
    }
    const existing = readStoredAction(proposeKey);
    const actionId = existing && existing.text === trimmed ? existing.actionId : crypto.randomUUID();
    writeStoredAction(proposeKey, { actionId, text: trimmed });
    setHasProposeRetry(true);
    setBusy("propose");
    setError("");
    setClarification("");

    try {
      const result = await prepareInquiryAnswer(listingId, {
        action_id: actionId,
        group_id: item.id,
        text: trimmed,
      });
      if (!result.ok) {
        if ([404, 409, 422].includes(result.status)) {
          writeStoredAction(proposeKey, null);
          setHasProposeRetry(false);
        }
        setError(result.message);
        return;
      }

      writeStoredAction(proposeKey, null);
      setHasProposeRetry(false);
      if ("clarification" in result.data) {
        setClarification(result.data.clarification);
        return;
      }
      setProposal(result.data);
      router.refresh();
    } catch {
      setError("Connection interrupted while preparing answer. Retry to keep the same submission.");
    } finally {
      setBusy(null);
    }
  }

  async function handleDecline() {
    if (busy) return;
    const existing = readStoredAction(declineKey);
    const actionId = existing?.actionId ?? crypto.randomUUID();
    writeStoredAction(declineKey, { actionId });
    setHasDeclineRetry(true);
    setBusy("decline");
    setError("");

    try {
      const result = await declineSellerInquiry(listingId, item.id, actionId);
      if (!result.ok) {
        if ([404, 409, 422].includes(result.status)) {
          writeStoredAction(declineKey, null);
          setHasDeclineRetry(false);
        }
        setError(result.message);
        return;
      }

      writeStoredAction(declineKey, null);
      setHasDeclineRetry(false);
      onDeclined(item);
      router.refresh();
    } catch {
      setError("Connection interrupted while declining inquiry. Retry to keep the same submission.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <article
      className="disclosure-card"
      data-testid="seller-inquiry-group"
      data-group-id={item.id}
      data-fact-key={item.fact_key}
    >
      <h3>{item.display_name}</h3>
      <p>
        Question: <strong>{item.question}</strong> · {item.request_count}{" "}
        {item.request_count === 1 ? "buyer request" : "buyer requests"} · Pending
      </p>

      <form onSubmit={(event) => void handlePrepare(event)} className="chat-form">
        <label>
          Answer wording for {item.display_name}
          <input
            type="text"
            name="wording"
            maxLength={500}
            value={wording}
            disabled={busy !== null}
            onChange={(event) => {
              setWording(event.target.value);
              setClarification("");
            }}
            placeholder="Enter exact wording to review before sharing"
          />
        </label>
        <div className="search-actions">
          <button type="submit" className="button" disabled={busy !== null}>
            {busy === "propose"
              ? "Preparing review…"
              : hasProposeRetry
                ? "Retry answer review"
                : "Prepare answer review"}
          </button>
          <button
            type="button"
            className="button"
            disabled={busy !== null}
            onClick={() => void handleDecline()}
          >
            {busy === "decline" ? "Declining…" : hasDeclineRetry ? "Retry decline" : "Decline inquiry"}
          </button>
        </div>
      </form>

      {clarification && (
        <p role="status" className="chat-action-note" data-testid="inquiry-clarification">
          {clarification}
        </p>
      )}
      {error && (
        <p role="alert" className="chat-error">
          {error}
        </p>
      )}

      {proposal && (
        <InquiryReviewCard
          listingId={listingId}
          proposal={proposal}
          currentRevisionId={currentRevisionId}
          onShared={onShared}
        />
      )}
    </article>
  );
}

export function SellerInquiries({
  listingId,
  items,
  proposalsById,
  currentRevisionId,
}: {
  listingId: string;
  items: InboxItem[];
  proposalsById: Record<string, AnswerProposal>;
  currentRevisionId: string;
}) {
  const [lastShared, setLastShared] = useState<SharedAnswerOut | null>(null);
  const [lastDeclined, setLastDeclined] = useState<InboxItem | null>(null);

  return (
    <section id="inquiries" className="seller-disclosures" aria-label="Ordinary buyer inquiries">
      <h2>Ordinary buyer inquiries</h2>
      <p>
        Review grouped buyer questions, leave an item pending, decline it, or share an approved answer to this listing’s Property Chat.
      </p>

      {lastShared && (
        <div className="chat-pending-banner" role="status" data-testid="seller-inquiry-shared-banner">
          <p>
            <strong>Shared {lastShared.fact_key} to Property Chat</strong> (applied revision{" "}
            {lastShared.applied_revision_id.slice(0, 8)}). Only explicit publication updates the public listing page.
          </p>
          <div className="search-actions">
            <Link className="button" href={`/seller/workspace/${listingId}#showcase-generation`}>
              Regenerate showcase
            </Link>
            <Link className="button" href={`/seller/workspace/${listingId}/preview`}>
              Preview &amp; publish
            </Link>
          </div>
        </div>
      )}

      {lastDeclined && (
        <p role="status" className="chat-action-note" data-testid="seller-inquiry-declined-banner">
          Declined inquiry for {lastDeclined.display_name}. No listing fact was changed.
        </p>
      )}

      {items.length === 0 ? (
        <p>No pending ordinary buyer inquiries for this listing.</p>
      ) : (
        <div className="disclosure-grid">
          {items.map((item) => (
            <InquiryGroupCard
              key={item.id}
              listingId={listingId}
              item={item}
              initialProposal={item.latest_proposal_id ? (proposalsById[item.latest_proposal_id] ?? null) : null}
              currentRevisionId={currentRevisionId}
              onShared={(shared) => {
                setLastDeclined(null);
                setLastShared(shared);
              }}
              onDeclined={(declined) => {
                setLastShared(null);
                setLastDeclined(declined);
              }}
            />
          ))}
        </div>
      )}
    </section>
  );
}
