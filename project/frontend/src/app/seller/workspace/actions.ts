"use server";

import { decideDisclosureRequest } from "@/server/disclosures";
import { propertyRequest, listingPhotos, initiatePhoto, verifyPhoto } from "@/server/property";
import { revalidatePath } from "next/cache";
import { agentRequest, type ShowcaseJob } from "@/server/agent";

const id = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const invalid = {
  ok: false as const,
  status: 422,
  message: "Invalid listing or detail identifier.",
};

export async function getListingPhotos(listing: string) {
  if (!id.test(listing)) return invalid;
  return listingPhotos(listing);
}

export async function startPhotoUpload(listing: string, command: {
  upload_action_id: string; filename: string; content_type: string; size_bytes: number;
}) {
  if (!id.test(listing) || !id.test(command.upload_action_id)) return invalid;
  return initiatePhoto(listing, command);
}

export async function verifyPhotoUpload(listing: string, photo: string) {
  if (!id.test(listing) || !id.test(photo)) return invalid;
  return verifyPhoto(listing, photo);
}

export async function createDraft(action: string, type: string) {
  const result = await propertyRequest<{ listing_id: string }>("", "POST", {
    create_action_id: action,
    draft: { property_type: type },
  });
  if (result.ok) revalidatePath("/seller/workspace");
  return result;
}

export async function saveDraft(
  listing: string,
  parent: string,
  action: string,
  draft: Record<string, unknown>,
) {
  if (!id.test(listing)) return invalid;
  return propertyRequest<{ revision: { id: string; revision_no: number } }>(
    `/${listing}/revisions`,
    "POST",
    { parent_revision_id: parent, edit_action_id: action, draft },
  );
}

export async function generateShowcase(listing: string, revision: string, action: string) {
  if (!id.test(listing) || !id.test(revision) || !id.test(action)) return invalid;
  return agentRequest<ShowcaseJob>("/jobs", {
    job_kind: "generate_showcase",
    listing_id: listing,
    listing_revision_id: revision,
    request_action_id: action,
  });
}

export async function latestShowcaseJob(listing: string) {
  if (!id.test(listing)) return invalid;
  return agentRequest<ShowcaseJob | null>(`/listings/${listing}/showcase-job`);
}

export async function updateDetail(
  listing: string,
  kind: string,
  slot: number,
  value: unknown,
) {
  if (
    !id.test(listing) ||
    !["phone", "written_address", "map_pin"].includes(kind) ||
    !Number.isInteger(slot)
  )
    return invalid;
  return propertyRequest<{ id: string }>(
    `/${listing}/private-details/${kind}/${slot}`,
    "PUT",
    { value },
  );
}

export async function removeDetail(listing: string, detail: string) {
  if (!id.test(listing) || !id.test(detail)) return invalid;
  return propertyRequest<null>(
    `/${listing}/private-details/${detail}`,
    "DELETE",
    undefined,
    true,
  );
}

export async function saveShowcase(
  listing: string,
  payload: {
    action_id: string;
    source_revision_id: string;
    parent_showcase_id?: string | null;
    headline: string;
    description: string;
    highlights: string[];
    gallery_photos?: { photo_id: string; caption?: string | null }[];
    featured_photos?: { photo_id: string; title: string; body: string }[];
  },
) {
  if (!id.test(listing) || !id.test(payload.source_revision_id)) return invalid;
  const result = await propertyRequest<{ id: string }>(
    `/${listing}/showcases`,
    "POST",
    payload,
    true,
  );
  if (result.ok) {
    revalidatePath(`/seller/workspace/${listing}`);
    revalidatePath(`/seller/workspace/${listing}/preview`);
  }
  return result;
}

export async function publishListing(
  listing: string,
  payload: {
    action_id: string;
    listing_revision_id: string;
    showcase_id: string;
  },
) {
  if (
    !id.test(listing) ||
    !id.test(payload.listing_revision_id) ||
    !id.test(payload.showcase_id)
  )
    return invalid;
  const result = await propertyRequest<{
    publication_id: string;
    listing_id: string;
    listing_revision_id: string;
    revision_no: number;
    showcase_id: string;
    published_at: string;
  }>(`/${listing}/publish`, "POST", payload, true);
  if (result.ok) {
    revalidatePath("/seller/workspace");
    revalidatePath(`/seller/workspace/${listing}`);
    revalidatePath(`/seller/workspace/${listing}/preview`);
    revalidatePath(`/buyer/listings/${listing}`);
  }
  return result;
}

export async function decideDisclosure(
  listing: string,
  requestId: string,
  payload: {
    action_id: string;
    outcome: "granted" | "declined";
    private_detail_ids?: string[];
  },
) {
  if (!id.test(listing) || !id.test(requestId) || !id.test(payload.action_id)) {
    return invalid;
  }
  if (payload.private_detail_ids?.some((detailId) => !id.test(detailId))) {
    return invalid;
  }
  const result = await decideDisclosureRequest(requestId, payload);
  if (result.ok) {
    revalidatePath("/seller/workspace");
    revalidatePath(`/seller/workspace/${listing}`);
  }
  return result;
}
