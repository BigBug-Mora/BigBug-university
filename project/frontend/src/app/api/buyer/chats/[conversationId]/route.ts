import { NextResponse } from "next/server";
import { readBuyerChatHistory } from "@/server/buyer-chat";

const UUID_PATTERN = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(
  request: Request,
  context: { params: Promise<{ conversationId: string }> },
) {
  const { conversationId } = await context.params;
  const listingId = new URL(request.url).searchParams.get("listing_id") ?? "";
  if (!UUID_PATTERN.test(conversationId) || !UUID_PATTERN.test(listingId)) {
    return NextResponse.json({ detail: "Conversation unavailable." }, { status: 404, headers: NO_STORE });
  }
  const result = await readBuyerChatHistory(conversationId, listingId);
  if (!result.ok) {
    return NextResponse.json({ detail: result.message }, { status: result.status, headers: NO_STORE });
  }
  return NextResponse.json(result.data, { status: 200, headers: NO_STORE });
}
