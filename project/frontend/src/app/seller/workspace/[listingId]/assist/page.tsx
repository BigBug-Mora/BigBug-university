import Link from "next/link";
import { listSellerInquiryInbox } from "@/server/inquiries";
import { propertyRequest } from "@/server/property";
import { protectedAccount } from "@/server/session";
import { Conversation } from "./conversation";
import { Inspection } from "./inspection";

export default async function SellerAssistPage({ params }: { params: Promise<{ listingId: string }> }) {
  const { listingId } = await params;
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(listingId)) return <h1>Listing unavailable</h1>;
  const editor = `/seller/workspace/${listingId}`;
  const actor = await protectedAccount(`${editor}/assist`);
  if (actor.status !== "active")
    return <h1>{actor.status === "forbidden" ? "Access denied" : "Service temporarily unavailable"}</h1>;
  const [draft, inquiryInbox] = await Promise.all([
    propertyRequest<{
      revision: { id: string; revision_no: number; property_type: string };
      photos: { photo_id: string }[];
    }>(`/${listingId}`),
    listSellerInquiryInbox(listingId),
  ]);
  if (!draft.ok) return <h1>{draft.message}</h1>;
  const { revision, photos } = draft.data;
  const scope = `${actor.accountId}:${listingId}`;
  return <div className="workspace">
    <div className="seller-actions">
      <Link href="/seller/workspace">Seller workspace</Link>
      <Link href={editor} prefetch={false}>Back to listing editor</Link>
    </div>
    <header>
      <h1>Seller Assistant</h1>
      <p>{revision.property_type[0].toUpperCase() + revision.property_type.slice(1)} draft · Revision {revision.revision_no}</p>
    </header>
    <Conversation
      key={scope}
      listing={listingId}
      account={actor.accountId}
      revision={revision.id}
      propertyType={revision.property_type}
      inquiries={inquiryInbox.ok ? inquiryInbox.data : []}
    />
    <Inspection key={scope} listing={listingId} account={actor.accountId} revision={revision.id}
      revisionNumber={revision.revision_no} photos={photos.map((photo) => photo.photo_id)} />
  </div>;
}
