import Link from "next/link";
import { endSession } from "@/app/actions";
import { protectedAccount } from "@/server/session";
import { sellerWorkspace } from "@/server/destinations";
import { listSellerDisclosures } from "@/server/disclosures";
import { propertyRequest } from "@/server/property";
import { Create } from "./create";

export const dynamic = "force-dynamic";

type Listing = {
  id: string;
  property_type: string;
  town: string | null;
  district: string | null;
  revision_no: number;
  published_revision_no: number | null;
};

export default async function SellerPage() {
  const actor = await protectedAccount(sellerWorkspace);
  if (actor.status !== "active")
    return (
      <h1>
        {actor.status === "forbidden"
          ? "Access denied"
          : "Service temporarily unavailable"}
      </h1>
    );
  const [result, inbox] = await Promise.all([
    propertyRequest<Listing[]>(""),
    listSellerDisclosures(),
  ]);
  const listingById = new Map(
    (inbox.ok ? inbox.data.listings : []).map((item) => [item.listing_id, item]),
  );
  return (
    <div className="workspace">
      <h1>Seller workspace</h1>
      <p>
        Account <span>{actor.accountId}</span>
      </p>
      <section>
        <h2>Create a listing</h2>
        <Create account={actor.accountId} />
      </section>
      <section>
        <h2>Your drafts</h2>
        {!result.ok ? (
          <p role="alert">{result.message}</p>
        ) : result.data.length ? (
          <ul>
            {result.data.map((row) => (
              <li key={row.id}>
                <Link href={sellerWorkspace + "/" + row.id}>
                  {row.property_type} ·{" "}
                  {row.town ?? row.district ?? "Location unknown"} · Revision{" "}
                  {row.revision_no}
                  {row.published_revision_no ? ` · Published revision ${row.published_revision_no}` : " · Not published"}
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p>You have no saved drafts.</p>
        )}
      </section>
      <section aria-label="Private disclosure requests">
        <h2>Private disclosure requests</h2>
        {!inbox.ok ? (
          <p role="alert">{inbox.message}</p>
        ) : inbox.data.requests.length ? (
          <ul>
            {inbox.data.requests.map((req) => {
              const info = listingById.get(req.listing_id);
              const labelText = info?.headline ?? `${info?.property_type ?? "Listing"} · ${info?.town ?? info?.district ?? req.listing_id}`;
              const kindText = req.request_kind === "phone" ? "Phone number" : "Exact location";
              return (
                <li key={req.id} data-testid="seller-inbox-disclosure-item">
                  <Link href={`${sellerWorkspace}/${req.listing_id}#disclosures`}>
                    {labelText} · {kindText} · Buyer {req.buyer_account_id.slice(0, 8)} · {req.status}
                  </Link>
                </li>
              );
            })}
          </ul>
        ) : (
          <p>No private disclosure requests yet.</p>
        )}
      </section>
      <form action={endSession}>
        <button className="button">Sign out</button>
      </form>
    </div>
  );
}
