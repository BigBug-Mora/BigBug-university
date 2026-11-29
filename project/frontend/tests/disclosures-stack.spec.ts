import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { propertyCredentials, signInAs } from "./stack-identity";

const property = "http://127.0.0.1:8000";

test("Private disclosures keep phone and location requests separate, honor selective grants, reflect edits, and isolate retired details", async ({ browser, page, request }) => {
  test.setTimeout(150000);
  const seller = await propertyCredentials(request, "seller");
  const tag = randomUUID().slice(0, 8);
  const town = `DisclosureTown ${tag}`;
  const phone1 = "+94771110001";
  const phone2 = "+94771110002";
  const addr1 = `Secret Villa 10, ${tag}`;
  const pin = { latitude: "7.290572", longitude: "80.633726" };

  // Create and publish a house with two phone numbers, written address, and map pin.
  const created = await request.post(property + "/listings", {
    headers: seller,
    data: {
      create_action_id: randomUUID(),
      draft: {
        property_type: "house",
        district: "Kandy",
        town,
        price_basis: "total",
        entered_price: "15000000",
        currency: "LKR",
        land_area: "14",
        land_area_unit: "perch",
        bedroom_count: 3,
        bathroom_count: 2,
        vehicle_access: true,
      },
    },
  });
  expect(created.status()).toBe(200);
  const draft = await created.json();
  const listingId = draft.listing_id as string;
  const listingPath = `${property}/listings/${listingId}`;

  expect((await request.put(listingPath + "/private-details/phone/1", { headers: seller, data: { value: phone1 } })).status()).toBe(200);
  expect((await request.put(listingPath + "/private-details/phone/2", { headers: seller, data: { value: phone2 } })).status()).toBe(200);
  const addrPut = await request.put(listingPath + "/private-details/written_address/1", { headers: seller, data: { value: addr1 } });
  expect(addrPut.status()).toBe(200);
  const addr1Id = (await addrPut.json()).id as string;
  expect((await request.put(listingPath + "/private-details/map_pin/1", { headers: seller, data: { value: pin } })).status()).toBe(200);

  const headline = `Disclosure House ${tag}`;
  const authored = await request.post(listingPath + "/showcases", {
    headers: seller,
    data: {
      action_id: randomUUID(),
      source_revision_id: draft.revision.id,
      headline,
      description: "Seller-authored listing for private disclosure acceptance.",
      highlights: ["Quiet neighbourhood"],
    },
  });
  expect(authored.status()).toBe(200);
  const published = await request.post(listingPath + "/publish", {
    headers: seller,
    data: { action_id: randomUUID(), listing_revision_id: draft.revision.id, showcase_id: (await authored.json()).id },
  });
  expect(published.status()).toBe(200);

  // 1. Buyer finds the listing via search, opens Property Chat, and requests phone number from chat.
  await signInAs(page, "/buyer/search", "buyer");
  await page.getByRole("textbox", { name: "Town", exact: true }).fill(town);
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByTestId("search-card")).toHaveCount(1);
  await page.getByRole("link", { name: headline }).click();

  await page.getByRole("link", { name: "Property Chat", exact: true }).click();
  await page.getByRole("textbox", { name: /ask about this property/i }).fill("What is the seller's phone number?");
  await page.getByRole("button", { name: "Send message" }).click();
  const phoneIntent = page.getByTestId("chat-private-intent-card").last();
  await expect(phoneIntent).toHaveAttribute("data-action-kind", "request_phone");
  await phoneIntent.getByRole("button", { name: "Request seller phone number" }).click();

  const phoneNotice1 = page.getByTestId("chat-disclosure-notice").first();
  await expect(phoneNotice1).toHaveAttribute("data-request-kind", "phone");
  await expect(phoneNotice1).toHaveAttribute("data-notice-status", "pending");
  const phoneReq1Id = await phoneNotice1.getAttribute("data-request-id");
  expect(phoneReq1Id).toBeTruthy();

  // 2. Navigate back to the listing page: phone shows Pending (same request flow), and request exact location from the page.
  await page.getByRole("link", { name: "Back to listing", exact: true }).click();
  await expect(page.getByTestId("disclosure-card-phone")).toContainText("Pending seller review");
  await expect(page.getByTestId("disclosure-card-phone").getByRole("button", { name: /request/i })).toHaveCount(0);

  await page.getByTestId("disclosure-card-exact_location").getByRole("button", { name: "Request exact location" }).click();
  await expect(page.getByTestId("disclosure-card-exact_location")).toContainText("Pending seller review");

  // Pending result shows status only and no private values.
  await page.getByTestId("disclosure-result-link-exact_location").click();
  await expect(page).toHaveURL(new RegExp(`/buyer/listings/${listingId}/disclosures/([a-f0-9-]+)`));
  const locReq1Id = /\/disclosures\/([a-f0-9-]+)/.exec(page.url())?.[1];
  expect(locReq1Id).toBeTruthy();
  await expect(page.getByTestId("disclosure-result")).toHaveAttribute("data-status", "pending");
  await expect(page.locator("body")).not.toContainText(addr1);
  await expect(page.locator("body")).not.toContainText("80.633726");

  // Chat reflects both notices across refresh without exposing any private values.
  await page.getByRole("link", { name: "Property Chat", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/buyer/listings/${listingId}/chat`));
  await page.reload();
  await expect(page.getByTestId("chat-disclosure-notice")).toHaveCount(2);
  await expect(page.locator("body")).not.toContainText(phone1);
  await expect(page.locator("body")).not.toContainText(addr1);

  // 3. Seller signs in, sees inbox entries on /seller/workspace, declines phoneReq1, and leaves location pending.
  const sellerContext = await browser.newContext();
  const sellerPage = await sellerContext.newPage();
  await signInAs(sellerPage, "/seller/workspace", "seller");
  await expect(sellerPage.getByTestId("seller-inbox-disclosure-item").filter({ hasText: headline })).toHaveCount(2);
  await sellerPage.getByRole("link", { name: new RegExp(`${headline}.*Phone number`) }).first().click();

  const sellerPhone1Card = sellerPage.locator(`[data-testid="seller-disclosure-card"][data-request-id="${phoneReq1Id}"]`);
  await expect(sellerPhone1Card).toBeVisible();
  await sellerPhone1Card.getByRole("button", { name: "Decline request" }).click();
  await expect(sellerPhone1Card).toHaveAttribute("data-status", "declined");

  // 4. Buyer views declined phoneReq1 and submits a new phone request (phoneReq2).
  await page.goto(`/buyer/listings/${listingId}/disclosures/${phoneReq1Id}`);
  await expect(page.getByTestId("disclosure-result")).toHaveAttribute("data-status", "declined");
  await expect(page.locator("body")).not.toContainText(phone1);
  await page.getByRole("button", { name: "Request phone number again" }).click();
  await expect(page).not.toHaveURL(new RegExp(phoneReq1Id!));
  const phoneReq2Id = /\/disclosures\/([a-f0-9-]+)/.exec(page.url())?.[1];
  expect(phoneReq2Id).toBeTruthy();
  expect(phoneReq2Id).not.toBe(phoneReq1Id);

  // 5. Seller refreshes and selectively grants Phone 1 only (not Phone 2) and Written address only (not Map pin).
  await sellerPage.reload();
  const sellerPhone2Card = sellerPage.locator(`[data-testid="seller-disclosure-card"][data-request-id="${phoneReq2Id}"]`);
  await sellerPhone2Card.getByLabel(new RegExp(`Phone 1:.*${phone1.replace("+", "\\+")}`)).check();
  await sellerPhone2Card.getByRole("button", { name: "Grant selected" }).click();
  await expect(sellerPhone2Card).toHaveAttribute("data-status", "granted");

  const sellerLoc1Card = sellerPage.locator(`[data-testid="seller-disclosure-card"][data-request-id="${locReq1Id}"]`);
  await sellerLoc1Card.getByLabel(new RegExp(`Written address:.*${addr1}`)).check();
  await sellerLoc1Card.getByRole("button", { name: "Grant selected" }).click();
  await expect(sellerLoc1Card).toHaveAttribute("data-status", "granted");

  // 6. Buyer verifies persisted chat links: declined phoneReq1 notice still points to phoneReq1, phoneReq2 points to phoneReq2.
  await page.goto(`/buyer/listings/${listingId}/chat`);
  const declinedNotice = page.locator(`[data-testid="chat-disclosure-notice"][data-request-id="${phoneReq1Id}"][data-notice-status="declined"]`);
  await expect(declinedNotice).toBeVisible();
  await declinedNotice.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/buyer/listings/${listingId}/disclosures/${phoneReq1Id}`));
  await expect(page.getByTestId("disclosure-result")).toHaveAttribute("data-status", "declined");

  await page.goto(`/buyer/listings/${listingId}/chat`);
  const grantedPhoneNotice = page.locator(`[data-testid="chat-disclosure-notice"][data-request-id="${phoneReq2Id}"][data-notice-status="granted"]`);
  await expect(grantedPhoneNotice).toBeVisible();
  await grantedPhoneNotice.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/buyer/listings/${listingId}/disclosures/${phoneReq2Id}`));
  await expect(page.getByTestId("disclosure-item-active")).toContainText(phone1);
  await expect(page.locator("body")).not.toContainText(phone2);

  await page.goto(`/buyer/listings/${listingId}/disclosures/${locReq1Id}`);
  await expect(page.getByTestId("disclosure-item-active")).toContainText(addr1);
  await expect(page.locator("body")).not.toContainText("80.633726");

  // 7. Another signed-in account (both seller and another buyer) cannot open Buyer 1's protected disclosure result.
  const unauthorizedSeller = await sellerPage.goto(`/buyer/listings/${listingId}/disclosures/${phoneReq2Id}`);
  expect(unauthorizedSeller?.status()).toBe(404);
  await expect(sellerPage.locator("body")).not.toContainText(phone1);

  const buyerBContext = await browser.newContext();
  try {
    const buyerBPage = await buyerBContext.newPage();
    await signInAs(buyerBPage, `/buyer/listings/${listingId}`, "buyer-b");
    const unauthorizedBuyer = await buyerBPage.goto(`/buyer/listings/${listingId}/disclosures/${phoneReq2Id}`);
    expect(unauthorizedBuyer?.status()).toBe(404);
    await expect(buyerBPage.locator("body")).not.toContainText(phone1);
  } finally {
    await buyerBContext.close();
  }

  // 8. Editing shared phone1 and written_address in place updates Buyer 1's existing results immediately without republishing.
  const phone1Updated = "+94771119999";
  const addr1Updated = `Updated Villa 22, ${tag}`;
  expect((await request.put(listingPath + "/private-details/phone/1", { headers: seller, data: { value: phone1Updated } })).status()).toBe(200);
  expect((await request.put(listingPath + "/private-details/written_address/1", { headers: seller, data: { value: addr1Updated } })).status()).toBe(200);

  await page.goto(`/buyer/listings/${listingId}/disclosures/${phoneReq2Id}`);
  await expect(page.getByTestId("disclosure-item-active")).toContainText(phone1Updated);
  await page.goto(`/buyer/listings/${listingId}/disclosures/${locReq1Id}`);
  await expect(page.getByTestId("disclosure-item-active")).toContainText(addr1Updated);

  // 9. Retiring written_address and adding a replacement in the same slot keeps old grant unavailable and requires a new grant.
  expect((await request.delete(`${listingPath}/private-details/${addr1Id}`, { headers: seller })).status()).toBe(204);
  const addrReplacement = `Brand New Address 99, ${tag}`;
  expect((await request.put(listingPath + "/private-details/written_address/1", { headers: seller, data: { value: addrReplacement } })).status()).toBe(200);

  await page.reload();
  await expect(page.getByTestId("disclosure-item-unavailable")).toBeVisible();
  await expect(page.locator("body")).not.toContainText(addrReplacement);

  await page.getByRole("button", { name: "Request exact location again" }).click();
  await expect(page).not.toHaveURL(new RegExp(locReq1Id!));
  const locReq2Id = /\/disclosures\/([a-f0-9-]+)/.exec(page.url())?.[1];
  expect(locReq2Id).toBeTruthy();

  await sellerPage.goto(`/seller/workspace/${listingId}#disclosures`);
  const sellerLoc2Card = sellerPage.locator(`[data-testid="seller-disclosure-card"][data-request-id="${locReq2Id}"]`);
  await sellerLoc2Card.getByLabel(new RegExp(`Written address:.*${addrReplacement}`)).check();
  await sellerLoc2Card.getByRole("button", { name: "Grant selected" }).click();
  await expect(sellerLoc2Card).toHaveAttribute("data-status", "granted");

  await page.reload();
  await expect(page.getByTestId("disclosure-item-active")).toContainText(addrReplacement);

  await sellerContext.close();
});
