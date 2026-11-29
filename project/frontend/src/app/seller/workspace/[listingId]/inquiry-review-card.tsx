"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { AnswerProposal, SharedAnswerOut } from "@/server/inquiries";
import { shareSellerAnswer } from "../actions";

function shareStorageKey(listingId: string, proposalId: string) {
  return `estateflow:share-answer:${listingId}:${proposalId}`;
}

function readPendingShare(key: string): string | null {
  try {
    const val = sessionStorage.getItem(key);
    return val && val.trim() ? val : null;
  } catch {
    return null;
  }
}

function savePendingShare(key: string, actionId: string | null) {
  try {
    if (actionId) sessionStorage.setItem(key, actionId);
    else sessionStorage.removeItem(key);
  } catch {
    // Ignore storage unavailability.
  }
}

function formatEvidence(proposal: AnswerProposal): string {
  const ev = proposal.evidence;
  const rawVal = typeof ev.value === "boolean" ? (ev.value ? "Yes" : "No") : String(ev.value);
  const parts = [
    `${ev.approximate ? "Approx. " : ""}${rawVal}${ev.unit ? ` ${ev.unit}` : ""}`,
  ];
  if (ev.approximate === false) parts.push("measured");
  if (ev.qualifier) parts.push(ev.qualifier);
  if (ev.certainty) parts.push(ev.certainty);
  parts.push("Seller-provided");
  return parts.join(" · ");
}

export function InquiryReviewCard({
  listingId,
  proposal,
  currentRevisionId,
  onShared,
}: {
  listingId: string;
  proposal: AnswerProposal;
  currentRevisionId?: string;
  onShared?: (result: SharedAnswerOut) => void;
}) {
  const router = useRouter();
  const sKey = shareStorageKey(listingId, proposal.id);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [staleConflict, setStaleConflict] = useState(false);
  const [hasRetry, setHasRetry] = useState(() => readPendingShare(sKey) !== null);
  const [sharedResult, setSharedResult] = useState<SharedAnswerOut | null>(null);

  const isShared = Boolean(proposal.shared_answer_id || sharedResult);
  const appliedRevisionId = sharedResult?.applied_revision_id ?? proposal.applied_revision_id;
  const draftAdvancedSinceReview = Boolean(
    !isShared && currentRevisionId && proposal.reviewed_revision_id !== currentRevisionId,
  );

  async function handleShare() {
    if (busy || isShared) return;
    const actionId = readPendingShare(sKey) ?? crypto.randomUUID();
    savePendingShare(sKey, actionId);
    setHasRetry(true);
    setBusy(true);
    setError("");

    try {
      const result = await shareSellerAnswer(listingId, proposal.id, actionId);
      if (result.ok) {
        savePendingShare(sKey, null);
        setHasRetry(false);
        setStaleConflict(false);
        setSharedResult(result.data);
        onShared?.(result.data);
        router.refresh();
        return;
      }

      if (result.status === 409) {
        savePendingShare(sKey, null);
        setHasRetry(false);
        setStaleConflict(true);
        setError(result.message);
        return;
      }

      if (result.status === 404 || result.status === 422) {
        savePendingShare(sKey, null);
        setHasRetry(false);
      }
      setError(result.message);
    } catch {
      setError("Connection interrupted while sharing. Retry to keep the same submission.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="seller-proposal"
      role="group"
      aria-label="Answer review"
      data-testid="inquiry-review-card"
      data-proposal-id={proposal.id}
      data-fact-key={proposal.fact_key}
      data-shared={isShared ? "true" : "false"}
      data-stale={staleConflict ? "true" : "false"}
    >
      <p>
        <strong>Answer review</strong> · <code>{proposal.fact_key}</code>
      </p>
      <p data-testid="inquiry-review-wording">“{proposal.wording}”</p>
      <p className="chat-action-note" data-testid="inquiry-review-evidence">
        {formatEvidence(proposal)}
      </p>

      {isShared ? (
        <div className="inquiry-shared-outcome" data-testid="inquiry-shared-outcome">
          <p>
            <strong>Shared to Property Chat.</strong>{" "}
            {sharedResult && sharedResult.delivered_count > 0
              ? `Delivered to ${sharedResult.delivered_count} buyer inquiry conversation(s).`
              : "Live for future Property Chat questions on this listing."}
            {appliedRevisionId ? ` Applied revision: ${appliedRevisionId.slice(0, 8)}.` : ""}
          </p>
          <p className="chat-action-note">
            Only explicit publication updates the public listing page. Regenerate the showcase and publish when ready.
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
      ) : staleConflict ? (
        <p role="alert" className="chat-error">
          {error || "The draft changed for this fact. Prepare and review a new answer against the latest draft."}
        </p>
      ) : (
        <>
          <p className="chat-action-note">
            <strong>Share answer</strong> updates your saved draft and makes this answer available to all buyers in this listing’s Property Chat. Only explicit publication changes the public listing page.
          </p>
          {draftAdvancedSinceReview && (
            <p className="chat-action-note">
              Your draft has newer edits since this review was staged. Unrelated edits are preserved unless this fact changed.
            </p>
          )}
          <div className="seller-actions">
            <button
              type="button"
              className="button button-primary"
              disabled={busy}
              onClick={() => void handleShare()}
            >
              {busy ? "Sharing…" : hasRetry ? "Retry share" : "Share answer"}
            </button>
          </div>
          {error && (
            <p role="alert" className="chat-error">
              {error}
            </p>
          )}
        </>
      )}
    </div>
  );
}
