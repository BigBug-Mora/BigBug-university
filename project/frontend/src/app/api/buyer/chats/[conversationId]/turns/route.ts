import { NextResponse } from "next/server";
import { submitBuyerChatTurn } from "@/server/buyer-chat";

const UUID_PATTERN = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
const NO_STORE = { "Cache-Control": "no-store" };

export async function POST(
  request: Request,
  context: { params: Promise<{ conversationId: string }> },
) {
  const { conversationId } = await context.params;
  if (!UUID_PATTERN.test(conversationId)) {
    return NextResponse.json({ detail: "Conversation unavailable." }, { status: 404, headers: NO_STORE });
  }
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "Check your message and try again." }, { status: 422, headers: NO_STORE });
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return NextResponse.json({ detail: "Check your message and try again." }, { status: 422, headers: NO_STORE });
  }
  const { listing_id, client_action_id, message } = body as Record<string, unknown>;
  const trimmed = typeof message === "string" ? message.trim() : "";
  if (
    typeof listing_id !== "string" || !UUID_PATTERN.test(listing_id) ||
    typeof client_action_id !== "string" || !UUID_PATTERN.test(client_action_id) ||
    !trimmed || trimmed.length > 1000
  ) {
    return NextResponse.json({ detail: "Check your message and try again." }, { status: 422, headers: NO_STORE });
  }

  const result = await submitBuyerChatTurn(conversationId, listing_id, client_action_id, trimmed);
  if (!result.ok) {
    return NextResponse.json({ detail: result.message }, { status: result.status, headers: NO_STORE });
  }
  return NextResponse.json(result.data, { status: 200, headers: NO_STORE });
}
