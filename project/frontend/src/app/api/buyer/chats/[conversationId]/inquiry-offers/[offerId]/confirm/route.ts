import { NextResponse } from "next/server";
import { confirmBuyerInquiry } from "@/server/buyer-chat";

const UUID_PATTERN = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
const NO_STORE = { "Cache-Control": "no-store" };

export async function POST(
  request: Request,
  context: { params: Promise<{ conversationId: string; offerId: string }> },
) {
  const { conversationId, offerId } = await context.params;
  if (!UUID_PATTERN.test(conversationId) || !UUID_PATTERN.test(offerId)) {
    return NextResponse.json({ detail: "Inquiry offer unavailable." }, { status: 404, headers: NO_STORE });
  }
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "Check your confirmation request and try again." }, { status: 422, headers: NO_STORE });
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return NextResponse.json({ detail: "Check your confirmation request and try again." }, { status: 422, headers: NO_STORE });
  }
  const { action_id } = body as Record<string, unknown>;
  if (typeof action_id !== "string" || !UUID_PATTERN.test(action_id)) {
    return NextResponse.json({ detail: "Check your confirmation request and try again." }, { status: 422, headers: NO_STORE });
  }

  const result = await confirmBuyerInquiry(conversationId, offerId, action_id);
  if (!result.ok) {
    return NextResponse.json({ detail: result.message }, { status: result.status, headers: NO_STORE });
  }
  return NextResponse.json(result.data, { status: 200, headers: NO_STORE });
}
