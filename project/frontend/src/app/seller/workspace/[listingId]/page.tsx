import Link from "next/link";
import { protectedAccount } from "@/server/session";
import { getSellerListingDisclosures } from "@/server/disclosures";
import { getSellerInquiryProposal, listSellerInquiryInbox, type AnswerProposal } from "@/server/inquiries";
import { propertyRequest, listingPhotos } from "@/server/property";
import { Editor, type Revision, type Width } from "./editor";
import { Details, type Detail } from "./details";
import { SellerDisclosures } from "./disclosures";
import { SellerInquiries } from "./inquiries";
import type { PreviewState } from "@/components/listing-types";
import { ShowcaseEditor } from "./showcase-editor";

export const dynamic = "force-dynamic";

export default async function ListingPage({
  params,
}: {
  params: Promise<{ listingId: string }>;
}) {
  const { listingId } = await params;
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(listingId))
    return <h1>Listing unavailable</h1>;
  const actor = await protectedAccount("/seller/workspace/" + listingId);
  if (actor.status !== "active")
    return (
      <h1>
        {actor.status === "forbidden"
          ? "Access denied"
          : "Service temporarily unavailable"}
      </h1>
    );
  const [draft, details, preview, photos, disclosures, inquiryInbox] = await Promise.all([
    propertyRequest<{
      revision: Revision;
      facts: (Width & { fact_key: string })[];
      photos: { photo_id: string; url?: string }[];
    }>("/" + listingId),
    propertyRequest<Detail[]>("/" + listingId + "/private-details"),
    propertyRequest<PreviewState>("/" + listingId + "/showcase"),
    listingPhotos(listingId),
    getSellerListingDisclosures(listingId),
    listSellerInquiryInbox(listingId),
  ]);
  const proposalsById: Record<string, AnswerProposal> = {};
  if (inquiryInbox.ok) {
    const proposalIds = inquiryInbox.data
      .map((item) => item.latest_proposal_id)
      .filter((pid): pid is string => Boolean(pid));
    const loaded = await Promise.all(
      proposalIds.map((pid) => getSellerInquiryProposal(listingId, pid)),
    );
    for (const item of loaded) {
      if (item.ok) proposalsById[item.data.id] = item.data;
    }
  }
  return (
    <div className="workspace">
      <Link href="/seller/workspace">Back to seller workspace</Link>
      {!draft.ok ? (
        <h1>{draft.message}</h1>
      ) : (
        <>
          <h1>{draft.data.revision.property_type} draft</h1>
          <Link href={`/seller/workspace/${listingId}/assist`} prefetch={false}>Open Seller Assistant</Link>
          <Editor
            key={listingId + ":" + actor.accountId}
            listing={listingId}
            account={actor.accountId}
            showcase={preview.ok ? preview.data.showcase?.id ?? null : null}
            revision={draft.data.revision}
            photos={photos.ok ? photos.data : []}
            attached={draft.data.photos?.map((photo) => photo.photo_id) ?? []}
            width={draft.data.facts.find(
              (f) => f.fact_key === "access_road_width",
            )}
          />
          {inquiryInbox.ok ? (
            <SellerInquiries
              listingId={listingId}
              items={inquiryInbox.data}
              proposalsById={proposalsById}
              currentRevisionId={draft.data.revision.id}
            />
          ) : (
            <p role="alert">{inquiryInbox.message}</p>
          )}
          {details.ok ? (
            <Details listing={listingId} details={details.data} />
          ) : (
            <p role="alert">{details.message}</p>
          )}
          {details.ok && disclosures.ok ? (
            <SellerDisclosures
              listingId={listingId}
              requests={disclosures.data.requests}
              details={details.data}
            />
          ) : !disclosures.ok ? (
            <p role="alert">{disclosures.message}</p>
          ) : null}
          {preview.ok ? <ShowcaseEditor state={preview.data} /> : <p role="alert">{preview.message}</p>}
        </>
      )}
    </div>
  );
}
