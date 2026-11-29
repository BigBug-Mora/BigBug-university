import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { propertyCredentials, signInAs } from "./stack-identity";

const property = "http://127.0.0.1:8000";

test.use({ actionTimeout: 15000 });

async function askInChat(page: Page, message: string) {
  const input = page.getByRole("textbox", { name: /ask about this property/i });
  await input.fill(message);
  await page.getByRole("button", { name: "Send message" }).click();
}

test("Ordinary inquiries group across buyers, review and share with retry, deliver exact wording, survive later publish, and reopen after decline", async ({ browser, page, request }) => {
  test.setTimeout(180000);
  const seller = await propertyCredentials(request, "seller");
  const tag = randomUUID().slice(0, 8);
  const town = `InquiryTown ${tag}`;
  const headline = `Inquiry House ${tag}`;

  // 1. Publish a house without an approved access_road_width.
  const created = await request.post(property + "/listings", {
    headers: seller,
    data: {
      create_action_id: randomUUID(),
      draft: {
        property_type: "house",
        district: "Kandy",
        town,
        price_basis: "total",
        entered_price: "14500000",
        currency: "LKR",
        land_area: "14",
        land_area_unit: "perch",
        floor_area: "1900",
        floor_area_unit: "sq_ft",
        bedroom_count: 3,
        bathroom_count: 2,
        parking_spaces: 2,
        vehicle_access: true,
        access_road_width: null,
        access_road_width_approved_for_public: false,
      },
    },
  });
  expect(created.status()).toBe(200);
  const draft = await created.json();
  const listingId = draft.listing_id as string;
  const listingPath = `${property}/listings/${listingId}`;

  expect((await request.put(listingPath + "/private-details/phone/1", {
    headers: seller,
    data: { value: "+94771234567" },
  })).status()).toBe(200);

  const showcase1 = await request.post(listingPath + "/showcases", {
    headers: seller,
    data: {
      action_id: randomUUID(),
      source_revision_id: draft.revision.id,
      headline,
      description: "Listing for ordinary inquiry stack acceptance.",
      highlights: ["Three bedrooms", "Two parking spaces"],
    },
  });
  expect(showcase1.status()).toBe(200);
  const showcase1Id = (await showcase1.json()).id as string;

  const published1 = await request.post(listingPath + "/publish", {
    headers: seller,
    data: { action_id: randomUUID(), listing_revision_id: draft.revision.id, showcase_id: showcase1Id },
  });
  expect(published1.status()).toBe(200);

  // Buyer A asks about road width -> unconfirmed offer appears, no inbox item yet!
  await signInAs(page, `/buyer/listings/${listingId}/chat`, "buyer");
  await askInChat(page, "How wide is the access road?");
  const offerA = page.getByTestId("chat-offer-card").last();
  await expect(offerA).toHaveAttribute("data-fact-key", "access_road_width");
  await expect(offerA.getByRole("button", { name: "Ask the seller" })).toBeVisible();

  // Seller checks inbox before confirmation -> empty for this listing.
  const sellerContext = await browser.newContext();
  const sellerPage = await sellerContext.newPage();
  await signInAs(sellerPage, "/seller/workspace", "seller");
  await expect(sellerPage.getByTestId("seller-inbox-inquiry-item").filter({ hasText: headline })).toHaveCount(0);

  // Buyer A confirms road width offer, then asks and confirms a distinct truck-turning question.
  await offerA.getByRole("button", { name: "Ask the seller" }).click();
  await expect(offerA).toHaveAttribute("data-inquiry-status", "pending");
  await expect(offerA.getByTestId("chat-offer-status")).toContainText("Waiting for seller response.");

  await askInChat(page, "Can a large truck turn inside the gate?");
  const truckOfferA = page.getByTestId("chat-offer-card").last();
  await expect(truckOfferA).toHaveAttribute("data-fact-key", "truck_turning_space");
  await truckOfferA.getByRole("button", { name: "Ask the seller" }).click();
  await expect(truckOfferA).toHaveAttribute("data-inquiry-status", "pending");

  // Buyer B signs in with an isolated context, asks differently worded road width question, and confirms.
  const buyerBContext = await browser.newContext();
  const buyerBPage = await buyerBContext.newPage();
  await signInAs(buyerBPage, `/buyer/listings/${listingId}/chat`, "buyer-b");
  await askInChat(buyerBPage, "Can you confirm the width of the entrance road?");
  const offerB = buyerBPage.getByTestId("chat-offer-card").last();
  await expect(offerB).toHaveAttribute("data-fact-key", "access_road_width");
  await offerB.getByRole("button", { name: "Ask the seller" }).click();
  await expect(offerB).toHaveAttribute("data-inquiry-status", "pending");

  // 2. Seller sees one grouped road-width item (2 requests) and one distinct truck-turning item (1 request).
  await sellerPage.reload();
  const inboxItems = sellerPage.getByTestId("seller-inbox-inquiry-item").filter({ hasText: headline });
  await expect(inboxItems).toHaveCount(2);
  await expect(inboxItems.filter({ hasText: "Access road width" })).toContainText("2 requests");
  await expect(inboxItems.filter({ hasText: "Truck turning space" })).toContainText("1 request");

  // Open Seller Assistant for this listing and prepare "About 15 feet, near the gate" for the road-width group.
  await sellerPage.goto(`/seller/workspace/${listingId}/assist`);
  const groupOptionValue = await sellerPage
    .locator("#seller-reply-target option", { hasText: "Inquiry: Access road width" })
    .getAttribute("value");
  expect(groupOptionValue).toBeTruthy();
  await sellerPage.locator("#seller-reply-target").selectOption(groupOptionValue!);

  // Test clarification when seller enters an ambiguous road label first.
  await sellerPage.getByLabel("Describe your property", { exact: true }).fill("The main road is 15 feet wide.");
  await sellerPage.getByRole("button", { name: "Send message", exact: true }).click();
  await expect(sellerPage.getByTestId("seller-chat-inquiry-clarification")).toContainText("access road or the main road");

  const roadWording = "About 15 feet, near the gate";
  await sellerPage.getByLabel("Describe your property", { exact: true }).fill(roadWording);
  await sellerPage.getByRole("button", { name: "Send message", exact: true }).click();
  const reviewCard = sellerPage.getByTestId("inquiry-review-card").last();
  await expect(reviewCard).toContainText(roadWording);
  await expect(reviewCard).toContainText("Share answer updates your saved draft");

  // Refresh Seller Assistant and verify wording survives while both buyers still see pending.
  await sellerPage.reload();
  await expect(sellerPage.getByTestId("inquiry-review-card").last()).toContainText(roadWording);
  await expect(sellerPage.getByTestId("inquiry-review-card").last()).toHaveAttribute("data-shared", "false");
  await page.reload();
  await expect(page.getByTestId("chat-offer-card").first()).toHaveAttribute("data-inquiry-status", "pending");
  await buyerBPage.reload();
  await expect(buyerBPage.getByTestId("chat-offer-card").first()).toHaveAttribute("data-inquiry-status", "pending");

  // Share answer with a simulated lost response on first attempt, then click Retry share.
  let droppedShare = false;
  await sellerPage.route(`**/seller/workspace/${listingId}/assist`, async (route) => {
    const req = route.request();
    if (req.method() === "POST" && req.headers()["next-action"] && !droppedShare) {
      droppedShare = true;
      await route.fetch();
      await route.abort();
      return;
    }
    await route.continue();
  });
  await sellerPage.getByTestId("inquiry-review-card").last().getByRole("button", { name: "Share answer" }).click();
  await expect(sellerPage.getByTestId("inquiry-review-card").last().getByRole("button", { name: "Retry share" })).toBeVisible();
  expect(droppedShare).toBeTruthy();
  await sellerPage.unroute(`**/seller/workspace/${listingId}/assist`);

  await sellerPage.getByTestId("inquiry-review-card").last().getByRole("button", { name: "Retry share" }).click();
  await expect(sellerPage.getByTestId("inquiry-shared-outcome").last()).toContainText("Shared to Property Chat.");
  await expect(sellerPage.getByTestId("inquiry-shared-outcome").last().getByRole("link", { name: "Regenerate showcase" })).toBeVisible();

  // Refresh Buyer A and Buyer B chats -> exactly one delivery per inquiry with exact approved wording.
  await page.reload();
  await expect(page.getByTestId("chat-shared-answer")).toHaveCount(1);
  await expect(page.getByTestId("chat-shared-answer").first()).toContainText(roadWording);
  await expect(page.getByTestId("chat-offer-card").first()).toHaveAttribute("data-inquiry-status", "answered");

  await buyerBPage.reload();
  await expect(buyerBPage.getByTestId("chat-shared-answer")).toHaveCount(1);
  await expect(buyerBPage.getByTestId("chat-shared-answer").first()).toContainText(roadWording);
  await expect(buyerBPage.getByTestId("chat-offer-card").first()).toHaveAttribute("data-inquiry-status", "answered");

  // Buyer C signs in without submitting an inquiry and asks for the current width.
  const buyerCContext = await browser.newContext();
  const buyerCPage = await buyerCContext.newPage();
  await signInAs(buyerCPage, `/buyer/listings/${listingId}/chat`, "buyer-c");
  await askInChat(buyerCPage, "What is the access road width?");
  await expect(buyerCPage.getByTestId("chat-agent-message").last()).toContainText("15 ft");
  await expect(buyerCPage.getByTestId("chat-agent-message").last()).toContainText(roadWording);

  // 3. Public listing still omits access road width until seller approves and explicitly publishes.
  await buyerCPage.goto(`/buyer/listings/${listingId}`);
  await expect(buyerCPage.locator("body")).not.toContainText("15 ft");

  await sellerPage.goto(`/seller/workspace/${listingId}`);
  await sellerPage.getByLabel("Show access road width on the published page").check();
  await sellerPage.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(sellerPage.getByText("Draft saved.", { exact: true })).toBeVisible();
  await expect(sellerPage.getByText(/Author the copy for saved revision 3\./)).toBeVisible();
  await sellerPage.getByRole("button", { name: "Save showcase", exact: true }).click();
  await expect(sellerPage.getByText("Showcase saved.", { exact: true })).toBeVisible();
  await expect(sellerPage.getByText("Ready to publish this revision and showcase.")).toBeVisible();
  await sellerPage.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(sellerPage.getByText("Listing published.", { exact: true })).toBeVisible();

  await buyerCPage.reload();
  await expect(buyerCPage.locator("body")).toContainText("15 ft");

  // Seller edits road width to 13 ft, publishes it, and verifies Buyer A & B still keep original wording while Buyer C sees 13 ft.
  await sellerPage.getByLabel("Access road width", { exact: true }).fill("13");
  await sellerPage.getByRole("combobox", { name: "Road approximate", exact: true }).selectOption("false");
  await sellerPage.getByLabel("Road qualifier", { exact: true }).fill("");
  await sellerPage.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(sellerPage.getByText("Draft saved.", { exact: true })).toBeVisible();
  await expect(sellerPage.getByText(/Author the copy for saved revision 4\./)).toBeVisible();
  await sellerPage.getByRole("button", { name: "Save showcase", exact: true }).click();
  await expect(sellerPage.getByText("Showcase saved.", { exact: true })).toBeVisible();
  await expect(sellerPage.getByText("Ready to publish this revision and showcase.")).toBeVisible();
  await sellerPage.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(sellerPage.getByText("Listing published.", { exact: true })).toBeVisible();

  await buyerCPage.goto(`/buyer/listings/${listingId}/chat`);
  await askInChat(buyerCPage, "What is the access road width now?");
  await expect(buyerCPage.getByTestId("chat-agent-message").last()).toContainText("13 ft");
  await expect(buyerCPage.getByTestId("chat-agent-message").last()).not.toContainText(roadWording);

  await page.reload();
  await expect(page.getByTestId("chat-shared-answer").first()).toContainText(roadWording);
  await buyerBPage.reload();
  await expect(buyerBPage.getByTestId("chat-shared-answer").first()).toContainText(roadWording);

  // 4. Seller declines the distinct truck-turning inquiry; Buyer A sees status-only notice and reopens with a new offer.
  const truckGroup = sellerPage.getByTestId("seller-inquiry-group").filter({ hasText: "Truck turning space" });
  await expect(truckGroup).toBeVisible();
  await truckGroup.getByRole("button", { name: "Decline inquiry" }).click();
  await expect(sellerPage.getByTestId("seller-inquiry-declined-banner")).toContainText("Declined inquiry");

  await page.reload();
  await expect(page.getByTestId("chat-inquiry-status")).toHaveCount(1);
  await expect(page.getByTestId("chat-inquiry-status").first()).toHaveAttribute("data-outcome", "declined");
  await expect(page.getByTestId("chat-offer-card").nth(1)).toHaveAttribute("data-inquiry-status", "declined");

  await askInChat(page, "Can a big truck turn inside the gate?");
  const reopenOffer = page.getByTestId("chat-offer-card").last();
  await expect(reopenOffer).toHaveAttribute("data-fact-key", "truck_turning_space");
  await reopenOffer.getByRole("button", { name: "Ask the seller" }).click();
  await expect(reopenOffer).toHaveAttribute("data-inquiry-status", "pending");

  await sellerPage.reload();
  await expect(sellerPage.getByTestId("seller-inquiry-group").filter({ hasText: "Truck turning space" })).toBeVisible();

  await buyerBContext.close();
  await buyerCContext.close();
  await sellerContext.close();
});
