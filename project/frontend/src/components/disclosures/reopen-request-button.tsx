"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { listingDisclosureHref } from "@/lib/search-navigation";
import type { DisclosureRequestKind } from "@/server/disclosures";
import { submitDisclosureRequest } from "./request-action";

export function ReopenRequestButton({
  accountId,
  listingId,
  requestKind,
  searchQuery,
}: {
  accountId: string;
  listingId: string;
  requestKind: DisclosureRequestKind;
  searchQuery: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleClick() {
    if (busy) return;
    setBusy(true);
    setError("");
    const result = await submitDisclosureRequest(accountId, listingId, requestKind);
    setBusy(false);
    if (result.ok) {
      router.push(listingDisclosureHref(listingId, result.request.id, searchQuery));
      router.refresh();
      return;
    }
    setError(result.message);
  }

  return (
    <div className="disclosure-reopen">
      <button type="button" className="button button-primary" disabled={busy} onClick={handleClick}>
        {busy
          ? "Requesting…"
          : requestKind === "phone"
            ? "Request phone number again"
            : "Request exact location again"}
      </button>
      {error && (
        <p role="alert" className="chat-error">
          {error}
        </p>
      )}
    </div>
  );
}
