"use client";

import { useActionState, useState } from "react";
import { runBuyerSearch } from "@/app/buyer/search/actions";

export function BuyerSearchForm({ returnQuery }: { returnQuery: string }) {
  const [message, action, pending] = useActionState(runBuyerSearch, "");
  const [query, setQuery] = useState("");
  return <form action={action} className="search-filters">
    <label>Describe the property you’re looking for
      <textarea name="query" rows={3} maxLength={600} required value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Land in Kandy under LKR 6 million with vehicle access" />
    </label>
    <input type="hidden" name="returnQuery" value={returnQuery} />
    <div className="search-actions">
      <button className="button button-primary" disabled={pending}>{pending ? "Searching…" : "Search listings"}</button>
    </div>
    {message && <p role="alert">{message}</p>}
  </form>;
}
