import { label, measurement, money } from "@/components/listing-format";
import type { Proposal } from "./types";

function changeValue(change: Proposal["changes"][number]) {
  if (change.field === "entered_price") {
    const amount = money(change.value, change.unit);
    const basis = change.per_area_unit ? ` per ${change.per_area_unit.replaceAll("_", " ")}` : "";
    return `${change.approximate ? "Approx. " : ""}${amount}${basis}`;
  }
  return measurement(change.value, change.unit, change.approximate);
}

const statusText = {
  pending: "Review these changes before saving them to your draft.",
  applying: "Confirmation may still be in progress. Retry to check the result.",
  confirmed: "Changes saved to the draft.",
  rejected: "Proposal declined.",
  stale: "This proposal is based on an earlier draft. Describe the changes again using the latest revision.",
};

export function ProposalReview({ proposal, revision, busy, decide }: {
  proposal: Proposal;
  revision: string;
  busy: boolean;
  decide: (decision: "confirm" | "reject") => void;
}) {
  const older = proposal.status === "pending" && proposal.base_revision_id !== revision;
  return <div className="seller-proposal" role="group" aria-label="Draft proposal">
    <p><strong>Draft proposal</strong></p>
    <dl>
      {proposal.changes.map((change) => <div key={change.field}>
        <dt>{change.field === "entered_price" ? "Asking price" : label(change.field)}</dt>
        <dd>{changeValue(change)} <small>· Seller-provided</small></dd>
      </div>)}
    </dl>
    <p>{older ? statusText.stale : statusText[proposal.status]}</p>
    {proposal.status === "pending" && <div className="seller-actions">
      {!older && <button type="button" className="button button-primary" disabled={busy} onClick={() => decide("confirm")}>
        Confirm changes
      </button>}
      <button type="button" className="button" disabled={busy} onClick={() => decide("reject")}>Reject proposal</button>
    </div>}
    {proposal.status === "applying" && <button type="button" className="button" disabled={busy} onClick={() => decide("confirm")}>
      Retry confirmation
    </button>}
  </div>;
}
