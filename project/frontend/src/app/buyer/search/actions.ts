"use server";

import { redirect } from "next/navigation";
import { searchHref, validatedSearchQuery } from "@/lib/search-navigation";
import { interpretBuyerSearch } from "@/server/buyer-agent";

export async function runBuyerSearch(_previous: string, data: FormData): Promise<string> {
  const rawQuery = data.get("query");
  const query = typeof rawQuery === "string" ? rawQuery.trim() : "";
  if (!query || query.length > 600) return "Describe what you’re looking for in 600 characters or fewer.";

  const decision = await interpretBuyerSearch(query);
  switch (decision.status) {
    case "unauthorized":
      redirect(`/sign-in?returnTo=${encodeURIComponent(searchHref(data.get("returnQuery")))}&status=expired`);
    case "forbidden":
      return "Your account cannot search listings.";
    case "clarification":
      return decision.reason === "unsupported_criteria"
        ? "Some criteria aren’t available in search. Try the filters below to see which details you can search by."
        : "Can you be more specific about the location, budget, or features you need?";
    case "results": {
      const params = new URLSearchParams();
      for (const [key, value] of Object.entries(decision.criteria)) params.set(key, String(value));
      const checked = validatedSearchQuery(params.toString());
      if (checked) redirect(searchHref(checked));
      break;
    }
  }
  return "Natural-language search is temporarily unavailable. You can use the filters below.";
}
