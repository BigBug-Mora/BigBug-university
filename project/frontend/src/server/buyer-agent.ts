import "server-only";
import { agentSettings } from "./config";
import { sessionToken } from "./session";

type SearchDecision =
  | { status: "clarification"; reason: "unsupported_criteria" | "ambiguous_request" }
  | { status: "results"; criteria: Record<string, string | number> };

export async function interpretBuyerSearch(query: string): Promise<SearchDecision | { status: "unauthorized" | "forbidden" | "unavailable" }> {
  const session = await sessionToken();
  if (typeof session?.accessToken !== "string" || typeof session.expiresAt !== "number"
      || session.expiresAt * 1000 <= Date.now()) return { status: "unauthorized" };
  try {
    const { origin, serviceToken } = agentSettings();
    const response = await fetch(origin + "/buyer/search", {
      method: "POST",
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(20000),
      headers: {
        Authorization: `Bearer ${session.accessToken}`,
        "X-EstateFlow-Service-Token": serviceToken,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ query }),
    });
    if (response.status === 401) return { status: "unauthorized" };
    if (response.status === 403) return { status: "forbidden" };
    if (response.ok) {
      const payload = await response.json();
      if (payload?.status === "clarification" && ["unsupported_criteria", "ambiguous_request"].includes(payload.reason))
        return payload;
      if (payload?.status === "results" && payload.criteria && typeof payload.criteria === "object"
          && !Array.isArray(payload.criteria) && Object.values(payload.criteria).every(
            (value) => typeof value === "string" || typeof value === "number")) return payload;
    }
  } catch {
    return { status: "unavailable" };
  }
  return { status: "unavailable" };
}
