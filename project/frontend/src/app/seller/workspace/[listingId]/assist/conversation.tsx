"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import type { AnswerProposal, InboxItem } from "@/server/inquiries";
import { loadInquiryProposal, prepareInquiryAnswer } from "../../actions";
import { Feedback, submissionFingerprint, useSubmission } from "../../submission";
import { InquiryReviewCard } from "../inquiry-review-card";
import { decideSellerProposal, loadConversation, submitSellerTurn } from "./actions";
import { ProposalReview } from "./proposal-review";
import type { History, Proposal } from "./types";

type Intent = { action: string; fingerprint: string };

function restoredIntent(key: string) {
  try {
    const value = JSON.parse(sessionStorage.getItem(key) ?? "null");
    if (typeof value?.action === "string" && typeof value?.fingerprint === "string") return value as Intent;
  } catch {
    sessionStorage.removeItem(key);
  }
  return null;
}

export function Conversation({
  listing,
  account,
  revision,
  propertyType,
  inquiries,
}: {
  listing: string;
  account: string;
  revision: string;
  propertyType: string;
  inquiries: InboxItem[];
}) {
  const key = `estateflow-seller-turn:${account}:${listing}`;
  const router = useRouter();
  const submit = useSubmission();
  const [history, setHistory] = useState<History | null>(null);
  const [loadError, setLoadError] = useState("");
  const [text, setText] = useState("");
  const [replyTarget, setReplyTarget] = useState("");
  const [clarification, setClarification] = useState("");
  const [answerProposals, setAnswerProposals] = useState<Record<string, AnswerProposal>>({});
  const [intent, setIntent] = useState<Intent | null>(null);

  function reconcile(value: History, pending: Intent | null) {
    const saved = value.messages.find((message) => message.client_action_id === pending?.action);
    if (saved?.turn_status === "completed") {
      sessionStorage.removeItem(key);
      setIntent(null);
      setText("");
    } else if (saved) {
      setText(saved.body);
    }
  }

  useEffect(() => {
    let active = true;
    void loadConversation(listing).then((opened) => {
      if (!active) return;
      if (opened.ok) {
        const saved = restoredIntent(key);
        const message = opened.data.messages.find((item) => item.client_action_id === saved?.action);
        if (message?.turn_status === "completed") sessionStorage.removeItem(key);
        else {
          setIntent(saved);
          if (message) setText(message.body);
        }
        setHistory(opened.data);
      } else setLoadError(opened.message);
    }).catch(() => {
      if (active) setLoadError("The conversation could not be loaded. Try again.");
    });
    return () => { active = false; };
  }, [key, listing]);

  useEffect(() => {
    if (!history) return;
    const ids = history.messages
      .map((m) => m.answer_proposal_id)
      .filter((pid): pid is string => typeof pid === "string")
      .filter((pid) => !answerProposals[pid]);
    if (ids.length === 0) return;
    let active = true;
    void Promise.all(ids.map((pid) => loadInquiryProposal(listing, pid))).then((results) => {
      if (!active) return;
      const loaded: Record<string, AnswerProposal> = {};
      for (const res of results) {
        if (res.ok) loaded[res.data.id] = res.data;
      }
      if (Object.keys(loaded).length > 0) {
        setAnswerProposals((prev) => ({ ...prev, ...loaded }));
      }
    });
    return () => { active = false; };
  }, [history, listing, answerProposals]);

  async function reload(conversation = history?.conversation_id, pending = intent) {
    const result = await loadConversation(listing, conversation);
    if (!result.ok) {
      setLoadError(result.message);
      return;
    }
    setLoadError("");
    setHistory(result.data);
    const recovered = conversation ? pending : restoredIntent(key);
    if (!conversation) setIntent(recovered);
    reconcile(result.data, recovered);
  }

  function clearIntent() {
    sessionStorage.removeItem(key);
    setIntent(null);
  }

  async function send() {
    if (!history || !text.trim()) return;
    setClarification("");
    const fingerprint = await submissionFingerprint(`${replyTarget}:${text}`);
    if (intent && intent.fingerprint !== fingerprint) {
      submit.setMessage("Enter the same message to retry it, or clear the pending request.");
      return;
    }
    const pending = intent ?? { action: crypto.randomUUID(), fingerprint };
    sessionStorage.setItem(key, JSON.stringify(pending));
    setIntent(pending);

    if (replyTarget.startsWith("group:") || replyTarget.startsWith("fact:")) {
      const target = replyTarget.startsWith("group:")
        ? { group_id: replyTarget.slice(6) }
        : { fact_key: replyTarget.slice(5) };
      const res = await prepareInquiryAnswer(listing, {
        action_id: pending.action,
        conversation_id: history.conversation_id,
        text: text.trim(),
        ...target,
      });
      if (!res.ok) {
        if ([403, 404, 409, 413, 422].includes(res.status)) clearIntent();
        submit.setMessage(res.message);
        return;
      }
      clearIntent();
      if ("clarification" in res.data) {
        setClarification(res.data.clarification);
        return;
      }
      const staged = res.data;
      setAnswerProposals((prev) => ({ ...prev, [staged.id]: staged }));
      setText("");
      await reload(history.conversation_id, null);
      return;
    }

    const result = await submitSellerTurn(listing, history.conversation_id, pending.action, text);
    if (!result.ok) {
      if ([403, 404, 413, 422].includes(result.status)) clearIntent();
      submit.setMessage(result.message);
      return;
    }
    if (result.data.status === "completed") {
      clearIntent();
      setText("");
    } else submit.setMessage("The reply is still in progress. Check conversation status or retry the same message.");
    await reload(history.conversation_id, result.data.status === "completed" ? null : pending);
  }

  async function olderMessages() {
    if (!history?.next_before) return;
    const result = await loadConversation(listing, history.conversation_id, history.next_before);
    if (!result.ok) return submit.setMessage(result.message);
    setHistory({
      conversation_id: history.conversation_id,
      messages: [...result.data.messages, ...history.messages],
      next_before: result.data.next_before,
    });
  }

  async function decide(proposal: Proposal, decision: "confirm" | "reject") {
    if (!history) return;
    const result = await decideSellerProposal(listing, history.conversation_id, proposal.id, decision);
    if (!result.ok) {
      submit.setMessage(result.message);
      await reload();
      return;
    }
    setHistory({
      ...history,
      messages: history.messages.map((message) => message.proposal?.id === proposal.id
        ? { ...message, proposal: result.data } : message),
    });
    if (result.data.status === "confirmed" || result.data.status === "stale") router.refresh();
  }

  return <section aria-labelledby="seller-chat">
    <h2 id="seller-chat">Seller conversation</h2>
    {!history && !loadError && <p role="status">Loading conversation…</p>}
    {loadError && <div>
      <Feedback message={loadError} />
      <button type="button" className="button" disabled={submit.busy}
        onClick={() => void submit.run(() => reload())}>Reload conversation</button>
    </div>}
    {history && <>
      {history.next_before !== null && <button type="button" className="button" disabled={submit.busy}
        onClick={() => void submit.run(olderMessages)}>Load earlier messages</button>}
      {history.messages.length > 0 && <ol className="seller-messages" aria-label="Conversation history">
        {history.messages.map((message) => <li key={message.sequence_no} data-speaker={message.kind}>
          <strong>{message.kind === "user_text" ? "You" : "Seller Assistant"}</strong>
          <p>{message.body}</p>
          {message.kind === "user_text" && message.turn_status === "failed" && <small>Reply interrupted</small>}
          {message.proposal && <ProposalReview proposal={message.proposal} revision={revision} busy={submit.busy}
            decide={(decision) => void submit.run(() => decide(message.proposal!, decision))} />}
          {message.answer_proposal_id && answerProposals[message.answer_proposal_id] && (
            <InquiryReviewCard
              listingId={listing}
              proposal={answerProposals[message.answer_proposal_id]}
              currentRevisionId={revision}
              onShared={(shared) => {
                setAnswerProposals((prev) => ({
                  ...prev,
                  [shared.proposal_id]: {
                    ...prev[shared.proposal_id],
                    shared_answer_id: shared.id,
                    applied_revision_id: shared.applied_revision_id,
                  },
                }));
                router.refresh();
              }}
            />
          )}
        </li>)}
      </ol>}
      <form onSubmit={(event) => { event.preventDefault(); void submit.run(send); }}>
        <label htmlFor="seller-reply-target">Reply context</label>
        <select
          id="seller-reply-target"
          value={replyTarget}
          disabled={submit.busy || intent !== null}
          onChange={(event) => {
            setReplyTarget(event.target.value);
            setClarification("");
          }}
        >
          <option value="">General listing preparation</option>
          {inquiries.map((item) => (
            <option key={item.id} value={`group:${item.id}`}>
              Inquiry: {item.display_name} ({item.request_count} {item.request_count === 1 ? "request" : "requests"})
            </option>
          ))}
          <option value="fact:access_road_width">Correction: Access road width</option>
          <option value="fact:covered_parking_spaces">Correction: Number of covered parking spaces</option>
          {propertyType !== "land" && <option value="fact:bedroom_count">Correction: Number of bedrooms</option>}
        </select>
        <label htmlFor="seller-message">Describe your property</label>
        <textarea id="seller-message" rows={3} maxLength={1000} value={text} onChange={(event) => setText(event.target.value)}
          disabled={submit.busy} aria-describedby="seller-message-help" />
        <small id="seller-message-help">Use the listing editor for phone numbers and exact locations.</small>
        {clarification && (
          <p role="status" className="chat-action-note" data-testid="seller-chat-inquiry-clarification">
            {clarification}
          </p>
        )}
        <div className="seller-actions">
          <button className="button button-primary" disabled={submit.busy || !text.trim()}>
            {intent ? "Retry message" : "Send message"}
          </button>
          {intent && <>
            <button type="button" className="button" disabled={submit.busy}
              onClick={() => void submit.run(() => reload())}>Check conversation status</button>
            <button type="button" className="button" disabled={submit.busy} onClick={clearIntent}>Clear pending request</button>
          </>}
        </div>
        {intent && <small>A message may still be in progress. If the text is missing, re-enter the same message to retry it.</small>}
      </form>
    </>}
    <Feedback message={submit.message} />
  </section>;
}
