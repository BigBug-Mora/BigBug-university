import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { SignOutButton } from "@/components/chat/sign-out-button";
import { ReopenRequestButton } from "@/components/disclosures/reopen-request-button";
import { formatDisclosureStatusLabel } from "@/lib/disclosure-format";
import { label, scalar } from "@/components/listing-format";
import type { ListingView } from "@/components/listing-types";
import {
  listingChatHref,
  listingDisclosureHref,
  listingSearchHref,
  searchHref,
  validatedSearchQuery,
} from "@/lib/search-navigation";
import { getBuyerDisclosureResult } from "@/server/disclosures";
import { publishedPropertyRequest } from "@/server/property";
import { protectedAccount } from "@/server/session";

export const dynamic = "force-dynamic";

const UUID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;

function itemTitle(kind: "phone" | "written_address" | "map_pin", slotNo: number): string {
  if (kind === "phone") return `Phone ${slotNo}`;
  if (kind === "written_address") return "Written address";
  return "Map pin";
}

export default async function BuyerDisclosureResultPage({
  params,
  searchParams,
}: {
  params: Promise<{ listingId: string; requestId: string }>;
  searchParams: Promise<{ search?: string | string[] }>;
}) {
  const { listingId, requestId } = await params;
  const query = validatedSearchQuery((await searchParams).search) ?? "";
  const destination = listingDisclosureHref(listingId, requestId, query);
  const actor = await protectedAccount(destination);
  if (actor.status !== "active") {
    return <h1>{actor.status === "forbidden" ? "Access denied" : "Service temporarily unavailable"}</h1>;
  }
  if (!UUID.test(listingId) || !UUID.test(requestId)) {
    notFound();
  }

  const [listingResult, disclosureResult] = await Promise.all([
    publishedPropertyRequest<ListingView>(listingId),
    getBuyerDisclosureResult(requestId),
  ]);
  if (!listingResult.ok) {
    if (listingResult.status === 401) redirect(`/sign-in?returnTo=${encodeURIComponent(destination)}&status=expired`);
    if (listingResult.status === 404) notFound();
    return <div><h1>Service temporarily unavailable</h1><p role="alert">{listingResult.message}</p></div>;
  }
  if (!disclosureResult.ok) {
    if (disclosureResult.status === 401) redirect(`/sign-in?returnTo=${encodeURIComponent(destination)}&status=expired`);
    if (disclosureResult.status === 404) notFound();
    return <div><h1>Service temporarily unavailable</h1><p role="alert">{disclosureResult.message}</p></div>;
  }
  if (disclosureResult.data.request.listing_id !== listingId) {
    notFound();
  }

  const listing = listingResult.data;
  const { request, items } = disclosureResult.data;
  const kindTitle = request.request_kind === "phone" ? "Phone number request" : "Exact location request";
  const hasUnavailable = items.some((item) => item.status === "unavailable");

  return (
    <div className="showcase">
      <nav className="showcase-actions">
        <Link href={listingSearchHref(listingId, query)}>Back to listing</Link>
        <Link href={listingChatHref(listingId, query)}>Property Chat</Link>
        <Link href={searchHref(query)}>Back to Search</Link>
        <SignOutButton />
      </nav>

      <header className="chat-listing-header">
        <p className="showcase-eyebrow">
          Protected disclosure · {label(listing.property_type)} · {scalar(listing.town)} · {scalar(listing.district)}
        </p>
        <h1>{listing.headline}</h1>
        <h2>{kindTitle}</h2>
      </header>

      <section className="disclosure-result" data-testid="disclosure-result" data-status={request.status}>
        <p>
          Status: <strong>{formatDisclosureStatusLabel(request.status)}</strong>
        </p>
        {request.status === "pending" && (
          <p>
            Waiting for seller review. Protected values will appear here only after the seller selects and shares them.
          </p>
        )}
        {request.status === "declined" && (
          <>
            <p>The seller declined this request. No private details were shared.</p>
            <ReopenRequestButton
              accountId={actor.accountId}
              listingId={listingId}
              requestKind={request.request_kind}
              searchQuery={query}
            />
          </>
        )}
        {request.status === "granted" && (
          <>
            {items.length === 0 ? (
              <p>No private details are attached to this grant.</p>
            ) : (
              <ul className="disclosure-items">
                {items.map((item) => (
                  <li
                    key={item.private_detail_id}
                    className="disclosure-item"
                    data-testid={item.status === "active" ? "disclosure-item-active" : "disclosure-item-unavailable"}
                    data-detail-kind={item.detail_kind}
                  >
                    <strong>{itemTitle(item.detail_kind, item.slot_no)}</strong>
                    {item.status === "unavailable" ? (
                      <p>Unavailable — removed by the seller. Request again if the seller adds a replacement.</p>
                    ) : typeof item.value === "string" ? (
                      <p>{item.value}</p>
                    ) : item.value ? (
                      <p>
                        Latitude {item.value.latitude}, Longitude {item.value.longitude}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            {hasUnavailable && (
              <ReopenRequestButton
                accountId={actor.accountId}
                listingId={listingId}
                requestKind={request.request_kind}
                searchQuery={query}
              />
            )}
          </>
        )}
      </section>
    </div>
  );
}
