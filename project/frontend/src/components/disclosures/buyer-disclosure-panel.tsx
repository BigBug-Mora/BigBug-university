"use client";

import Link from "next/link";
import { useState } from "react";
import { formatDisclosureStatusLabel } from "@/lib/disclosure-format";
import { listingDisclosureHref } from "@/lib/search-navigation";
import type { DisclosureRequestKind, DisclosureRequestSummary } from "@/server/disclosures";
import { submitDisclosureRequest } from "./request-action";

type Props = {
  accountId: string;
  listingId: string;
  searchQuery: string;
  initialRequests: DisclosureRequestSummary[];
};

const KINDS: { kind: DisclosureRequestKind; title: string; buttonLabel: string; description: string }[] = [
  {
    kind: "phone",
    title: "Seller phone number",
    buttonLabel: "Request phone number",
    description: "Ask the seller to share one or more contact numbers with your account.",
  },
  {
    kind: "exact_location",
    title: "Exact location",
    buttonLabel: "Request exact location",
    description: "Ask the seller to share the written street address, map pin, or both.",
  },
];

export function BuyerDisclosurePanel({ accountId, listingId, searchQuery, initialRequests }: Props) {
  const [requests, setRequests] = useState<DisclosureRequestSummary[]>(initialRequests);
  const [busyKind, setBusyKind] = useState<DisclosureRequestKind | null>(null);
  const [error, setError] = useState("");

  async function refreshList() {
    try {
      const response = await fetch(`/api/buyer/listings/${listingId}/disclosures`, { cache: "no-store" });
      if (response.ok) {
        const data = (await response.json()) as DisclosureRequestSummary[];
        setRequests(data);
      }
    } catch {
      // Ignore refresh failure; current state remains visible.
    }
  }

  async function handleRequest(kind: DisclosureRequestKind) {
    if (busyKind) return;
    setBusyKind(kind);
    setError("");
    const result = await submitDisclosureRequest(accountId, listingId, kind);
    setBusyKind(null);
    if (result.ok) {
      setRequests((prev) => [result.request, ...prev.filter((item) => item.id !== result.request.id)]);
      return;
    }
    setError(result.message);
    if (result.status === 409) {
      await refreshList();
    }
  }

  return (
    <section className="disclosure-panel" aria-label="Private details">
      <h2>Private details</h2>
      <p>
        Phone numbers and exact locations stay hidden until the seller grants access to your account.
      </p>
      <div className="disclosure-grid">
        {KINDS.map(({ kind, title, buttonLabel, description }) => {
          const latest = requests.find((item) => item.request_kind === kind) ?? null;
          const isPending = latest?.status === "pending";
          const actionLabel = latest?.status === "granted"
            ? (kind === "phone" ? "Request phone update" : "Request location update")
            : buttonLabel;
          return (
            <div key={kind} className="disclosure-card" data-testid={`disclosure-card-${kind}`}>
              <h3>{title}</h3>
              <p>{description}</p>
              <p className="disclosure-status">
                Status: <strong>{latest ? formatDisclosureStatusLabel(latest.status) : "Not requested"}</strong>
              </p>
              <div className="search-actions">
                {!isPending && (
                  <button
                    type="button"
                    className="button button-primary"
                    disabled={busyKind !== null}
                    onClick={() => handleRequest(kind)}
                  >
                    {busyKind === kind ? "Requesting…" : actionLabel}
                  </button>
                )}
                {latest && (
                  <Link
                    className="button"
                    href={listingDisclosureHref(listingId, latest.id, searchQuery)}
                    data-testid={`disclosure-result-link-${kind}`}
                  >
                    {latest.status === "granted" ? "Open protected result" : "View request status"}
                  </Link>
                )}
              </div>
            </div>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="chat-error">
          {error}
        </p>
      )}
    </section>
  );
}
