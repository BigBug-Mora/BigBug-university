import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import type { ListingView } from "@/components/listing-types";
import { label, money, scalar } from "@/components/listing-format";
import { PropertyChat } from "@/components/chat/property-chat";
import { SignOutButton } from "@/components/chat/sign-out-button";
import { listingChatHref, listingSearchHref, searchHref, validatedSearchQuery } from "@/lib/search-navigation";
import { openBuyerChat, readBuyerChatHistory } from "@/server/buyer-chat";
import { listBuyerListingDisclosures } from "@/server/disclosures";
import { publishedPropertyRequest } from "@/server/property";
import { protectedAccount } from "@/server/session";

export const dynamic = "force-dynamic";

export default async function PropertyChatPage({
  params,
  searchParams,
}: {
  params: Promise<{ listingId: string }>;
  searchParams: Promise<{ search?: string | string[] }>;
}) {
  const { listingId } = await params;
  const query = validatedSearchQuery((await searchParams).search) ?? "";
  const destination = listingChatHref(listingId, query);
  const actor = await protectedAccount(destination);
  if (actor.status !== "active") {
    return <h1>{actor.status === "forbidden" ? "Access denied" : "Service temporarily unavailable"}</h1>;
  }
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(listingId)) {
    notFound();
  }

  const listingResult = await publishedPropertyRequest<ListingView>(listingId);
  if (!listingResult.ok) {
    if (listingResult.status === 401) redirect(`/sign-in?returnTo=${encodeURIComponent(destination)}&status=expired`);
    if (listingResult.status === 404) notFound();
    return (
      <div>
        <h1>Service temporarily unavailable</h1>
        <p role="alert">{listingResult.message}</p>
      </div>
    );
  }

  const opened = await openBuyerChat(listingId);
  if (!opened.ok) {
    if (opened.status === 401) redirect(`/sign-in?returnTo=${encodeURIComponent(destination)}&status=expired`);
    if (opened.status === 404) notFound();
    return (
      <div className="showcase">
        <nav className="showcase-actions">
          <Link href={listingSearchHref(listingId, query)}>Back to listing</Link>
          <Link href={searchHref(query)}>Back to Search</Link>
          <SignOutButton />
        </nav>
        <h1>Property Chat temporarily unavailable</h1>
        <p role="alert">{opened.message}</p>
      </div>
    );
  }

  const [history, disclosures] = await Promise.all([
    readBuyerChatHistory(opened.data.conversation_id, listingId),
    listBuyerListingDisclosures(listingId),
  ]);
  if (!history.ok) {
    if (history.status === 401) redirect(`/sign-in?returnTo=${encodeURIComponent(destination)}&status=expired`);
    if (history.status === 404) notFound();
    return (
      <div className="showcase">
        <nav className="showcase-actions">
          <Link href={listingSearchHref(listingId, query)}>Back to listing</Link>
          <Link href={searchHref(query)}>Back to Search</Link>
          <SignOutButton />
        </nav>
        <h1>Property Chat temporarily unavailable</h1>
        <p role="alert">{history.message}</p>
      </div>
    );
  }

  const listing = listingResult.data;
  const total = listing.total_asking_price ?? listing.entered_price;

  return (
    <div className="showcase">
      <nav className="showcase-actions">
        <Link href={listingSearchHref(listingId, query)}>Back to listing</Link>
        <Link href={searchHref(query)}>Back to Search</Link>
        <SignOutButton />
      </nav>
      <header className="chat-listing-header">
        <p className="showcase-eyebrow">
          Property Chat · {label(listing.property_type)} · {scalar(listing.town)} · {scalar(listing.district)}
        </p>
        <h1>{listing.headline}</h1>
        <p className="chat-listing-price">{money(total, listing.currency)}</p>
      </header>
      <PropertyChat
        accountId={actor.accountId}
        listingId={listingId}
        conversationId={opened.data.conversation_id}
        searchQuery={query}
        initialMessages={history.data.messages}
        latestTurn={history.data.latest_turn}
        initialDisclosures={disclosures.ok ? disclosures.data : []}
      />
    </div>
  );
}
