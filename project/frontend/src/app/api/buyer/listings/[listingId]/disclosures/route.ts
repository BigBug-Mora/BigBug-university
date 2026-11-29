import { NextResponse } from "next/server";
import { createDisclosureRequest, listBuyerListingDisclosures } from "@/server/disclosures";

const UUID_PATTERN = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;
const NO_STORE = { "Cache-Control": "no-store" };

export async function GET(
  _request: Request,
  context: { params: Promise<{ listingId: string }> },
) {
  const { listingId } = await context.params;
  if (!UUID_PATTERN.test(listingId)) {
    return NextResponse.json({ detail: "Listing unavailable." }, { status: 404, headers: NO_STORE });
  }
  const result = await listBuyerListingDisclosures(listingId);
  if (!result.ok) {
    return NextResponse.json({ detail: result.message }, { status: result.status, headers: NO_STORE });
  }
  return NextResponse.json(result.data, { status: 200, headers: NO_STORE });
}

export async function POST(
  request: Request,
  context: { params: Promise<{ listingId: string }> },
) {
  const { listingId } = await context.params;
  if (!UUID_PATTERN.test(listingId)) {
    return NextResponse.json({ detail: "Listing unavailable." }, { status: 404, headers: NO_STORE });
  }
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "Check your disclosure request." }, { status: 422, headers: NO_STORE });
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return NextResponse.json({ detail: "Check your disclosure request." }, { status: 422, headers: NO_STORE });
  }
  const { request_kind, action_id } = body as Record<string, unknown>;
  if (
    (request_kind !== "phone" && request_kind !== "exact_location") ||
    typeof action_id !== "string" ||
    !UUID_PATTERN.test(action_id)
  ) {
    return NextResponse.json({ detail: "Check your disclosure request." }, { status: 422, headers: NO_STORE });
  }

  const result = await createDisclosureRequest(listingId, request_kind, action_id);
  if (!result.ok) {
    return NextResponse.json({ detail: result.message }, { status: result.status, headers: NO_STORE });
  }
  return NextResponse.json(result.data, { status: 200, headers: NO_STORE });
}
