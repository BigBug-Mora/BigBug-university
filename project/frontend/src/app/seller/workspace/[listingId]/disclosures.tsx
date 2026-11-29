"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { DisclosureRequestSummary } from "@/server/disclosures";
import { decideDisclosure } from "../actions";
import type { Detail } from "./details";

function detailLabel(detail: Detail): string {
  if (detail.detail_kind === "phone") {
    const val = typeof detail.value === "string" ? detail.value : "";
    return `Phone ${detail.slot_no}${val ? `: ${val}` : ""}`;
  }
  if (detail.detail_kind === "written_address") {
    const val = typeof detail.value === "string" ? detail.value : "";
    return `Written address${val ? `: ${val}` : ""}`;
  }
  const pin = typeof detail.value === "object" && detail.value ? detail.value : null;
  return pin ? `Map pin: ${pin.latitude}, ${pin.longitude}` : "Map pin";
}

function RequestDecisionCard({
  listingId,
  request,
  details,
}: {
  listingId: string;
  request: DisclosureRequestSummary;
  details: Detail[];
}) {
  const router = useRouter();
  const allowedKinds = request.request_kind === "phone" ? ["phone"] : ["written_address", "map_pin"];
  const activeMatching = details.filter(
    (d) => !d.retired_at && allowedKinds.includes(d.detail_kind),
  );
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pendingAction, setPendingAction] = useState<{
    actionId: string;
    outcome: "granted" | "declined";
    detailIds: string[];
  } | null>(null);

  const kindLabel = request.request_kind === "phone" ? "Phone number request" : "Exact location request";

  function toggle(detailId: string) {
    setSelected((prev) =>
      prev.includes(detailId) ? prev.filter((item) => item !== detailId) : [...prev, detailId],
    );
  }

  async function submitDecision(outcome: "granted" | "declined") {
    if (busy) return;
    if (outcome === "granted" && selected.length === 0) {
      setError("Select at least one active detail to grant.");
      return;
    }
    const detailIds = outcome === "granted" ? [...selected].sort() : [];
    const samePending =
      pendingAction &&
      pendingAction.outcome === outcome &&
      pendingAction.detailIds.length === detailIds.length &&
      pendingAction.detailIds.every((id, index) => id === detailIds[index]);
    const actionId = samePending ? pendingAction.actionId : crypto.randomUUID();
    setPendingAction({ actionId, outcome, detailIds });
    setBusy(true);
    setError("");

    const result = await decideDisclosure(listingId, request.id, {
      action_id: actionId,
      outcome,
      ...(outcome === "granted" ? { private_detail_ids: detailIds } : {}),
    });
    setBusy(false);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    setPendingAction(null);
    router.refresh();
  }

  return (
    <article
      className="disclosure-card"
      data-testid="seller-disclosure-card"
      data-request-id={request.id}
      data-request-kind={request.request_kind}
      data-status={request.status}
    >
      <h3>{kindLabel}</h3>
      <p>
        Buyer account <code>{request.buyer_account_id}</code> · Status: <strong>{request.status}</strong>
      </p>

      {request.status === "pending" ? (
        <>
          <p className="chat-action-note">
            Choose which active details to share with this buyer, decline the request, or leave it pending.
            Later edits to a shared detail update it for this buyer; removing a detail ends access.
          </p>
          {activeMatching.length === 0 ? (
            <p className="chat-action-note">
              No active {request.request_kind === "phone" ? "phone numbers" : "address or map pin"} saved yet.
              Save one above before granting.
            </p>
          ) : (
            <fieldset className="disclosure-checklist">
              <legend>Select details to share</legend>
              {activeMatching.map((detail) => (
                <label key={detail.id} className="disclosure-checkbox">
                  <input
                    type="checkbox"
                    checked={selected.includes(detail.id)}
                    onChange={() => toggle(detail.id)}
                    disabled={busy}
                  />
                  <span>{detailLabel(detail)}</span>
                </label>
              ))}
            </fieldset>
          )}
          <div className="search-actions">
            <button
              type="button"
              className="button button-primary"
              disabled={busy || activeMatching.length === 0}
              onClick={() => submitDecision("granted")}
            >
              {busy ? "Saving…" : "Grant selected"}
            </button>
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => submitDecision("declined")}
            >
              Decline request
            </button>
          </div>
        </>
      ) : request.status === "granted" ? (
        <div className="disclosure-granted-summary">
          <p>Shared details:</p>
          <ul>
            {request.granted_detail_ids.map((detailId) => {
              const detail = details.find((d) => d.id === detailId);
              if (!detail) return <li key={detailId}>Detail {detailId}</li>;
              return (
                <li key={detailId}>
                  {detail.retired_at
                    ? `${detail.detail_kind === "phone" ? `Phone ${detail.slot_no}` : detail.detail_kind} (removed — unavailable to buyer)`
                    : detailLabel(detail)}
                </li>
              );
            })}
          </ul>
        </div>
      ) : (
        <p>Declined. No private details were shared for this request.</p>
      )}

      {error && (
        <p role="alert" className="chat-error">
          {error}
        </p>
      )}
    </article>
  );
}

export function SellerDisclosures({
  listingId,
  requests,
  details,
}: {
  listingId: string;
  requests: DisclosureRequestSummary[];
  details: Detail[];
}) {
  return (
    <section id="disclosures" className="seller-disclosures" aria-label="Private disclosure requests">
      <h2>Private disclosure requests</h2>
      <p>
        Phone number and exact location requests are reviewed independently per buyer.
      </p>
      {requests.length === 0 ? (
        <p>No private disclosure requests for this listing yet.</p>
      ) : (
        <div className="disclosure-grid">
          {requests.map((req) => (
            <RequestDecisionCard key={req.id} listingId={listingId} request={req} details={details} />
          ))}
        </div>
      )}
    </section>
  );
}
