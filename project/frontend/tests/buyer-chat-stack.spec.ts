import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { propertyCredentials, signInAs } from "./stack-identity";
import { publishedSearchFixtures } from "./search-fixtures";

const property = "http://127.0.0.1:8000";

test("Property Chat persists history, replays lost submissions, handles offers and private intents, and preserves Back to Search", async ({ browser, page, request }) => {
  test.setTimeout(120000);
  const seller = await propertyCredentials(request, "seller");
  const tag = randomUUID().slice(0, 8);
  const town = `ChatTown ${tag}`;
  const phone = "+15550108888";
  const address = `Secret Chat Address ${tag}`;
  const pin = { latitude: "7.290572", longitude: "80.633726" };

  // Create and publish a house with parking_spaces=2, covered_parking_spaces=null, access_road_width=null.
  const created = await request.post(property + "/listings", {
    headers: seller,
    data: {
      create_action_id: randomUUID(),
      draft: {
        property_type: "house",
        district: "Kandy",
        town,
        price_basis: "total",
        entered_price: "12000000",
        currency: "LKR",
        land_area: "12",
        land_area_unit: "perch",
        floor_area: "1800",
        floor_area_unit: "sq_ft",
        bedroom_count: 3,
        bathroom_count: 2,
        parking_spaces: 2,
        covered_parking_spaces: null,
        vehicle_access: true,
      },
    },
  });
  expect(created.status()).toBe(200);
  const draft = await created.json();
  const listingPath = `${property}/listings/${draft.listing_id}`;
  expect((await request.put(listingPath + "/private-details/phone/1", { headers: seller, data: { value: phone } })).status()).toBe(200);
  expect((await request.put(listingPath + "/private-details/written_address/1", { headers: seller, data: { value: address } })).status()).toBe(200);
  expect((await request.put(listingPath + "/private-details/map_pin/1", { headers: seller, data: { value: pin } })).status()).toBe(200);

  const headline = `Chat House ${tag}`;
  const authored = await request.post(listingPath + "/showcases", {
    headers: seller,
    data: {
      action_id: randomUUID(),
      source_revision_id: draft.revision.id,
      headline,
      description: "Seller-authored listing for Property Chat acceptance.",
      highlights: ["Two parking spaces"],
    },
  });
  expect(authored.status()).toBe(200);
  const published = await request.post(listingPath + "/publish", {
    headers: seller,
    data: { action_id: randomUUID(), listing_revision_id: draft.revision.id, showcase_id: (await authored.json()).id },
  });
  expect(published.status()).toBe(200);

  // Filter search on /buyer/search, open the listing, and enter Property Chat.
  await signInAs(page, "/buyer/search", "buyer");
  await page.getByRole("textbox", { name: "Town", exact: true }).fill(town);
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByTestId("search-card")).toHaveCount(1);
  const searchUrl = new URL(page.url());

  await page.getByRole("link", { name: headline }).click();
  await page.getByRole("link", { name: "Property Chat", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/buyer/listings/${draft.listing_id}/chat\\?search=`));
  await expect(page.getByRole("heading", { name: headline })).toBeVisible();

  const input = page.getByRole("textbox", { name: /ask about this property/i });
  const send = page.getByRole("button", { name: "Send message" });

  // Turn 1: Ask about parking.
  await input.fill("Does it have parking?");
  await send.click();
  await expect(page.getByTestId("chat-agent-message").last()).toContainText("Parking spaces: 2 (seller-stated).");

  // Refresh and ask follow-up "Is it covered?" -> produces offer for covered_parking_spaces.
  await page.reload();
  await expect(page.getByTestId("chat-user-message")).toHaveCount(1);
  await input.fill("Is it covered?");
  await send.click();
  await expect(page.getByTestId("chat-offer-card").last()).toContainText("covered_parking_spaces");

  // Simulate a lost submit response after the server commits, then retry the same pending action.
  let intercepted = false;
  await page.route("**/api/buyer/chats/*/turns", async (route) => {
    if (!intercepted) {
      intercepted = true;
      // Forward the request so Engagement & Agent complete it, then abort the browser response.
      await route.fetch();
      await route.abort("failed");
      return;
    }
    await route.continue();
  });

  await input.fill("What is the access road width?");
  await send.click();
  await expect(page.getByTestId("pending-turn-banner")).toBeVisible();
  await page.getByRole("button", { name: "Retry pending submission" }).click();
  await expect(page.getByTestId("pending-turn-banner")).toHaveCount(0);
  await expect(page.getByTestId("chat-user-message")).toHaveCount(3);
  await expect(page.getByTestId("chat-agent-message")).toHaveCount(3);
  await expect(page.getByTestId("chat-offer-card").last()).toContainText("access_road_width");
  await page.unroute("**/api/buyer/chats/*/turns");

  // Ask private phone & exact location questions, then refresh.
  await input.fill("What is the seller's phone number?");
  await send.click();
  await expect(page.getByTestId("chat-private-intent-card").last()).toHaveAttribute("data-action-kind", "request_phone");

  await input.fill("What is the exact street address and GPS pin?");
  await send.click();
  await expect(page.getByTestId("chat-private-intent-card").last()).toHaveAttribute("data-action-kind", "request_exact_location");

  await page.reload();
  await expect(page.getByTestId("chat-user-message")).toHaveCount(5);
  await expect(page.getByTestId("chat-agent-message")).toHaveCount(5);
  await expect(page.locator("body")).not.toContainText(phone);
  await expect(page.locator("body")).not.toContainText(address);

  // Back to Search restores the filtered search URL and results.
  const chatUrl = page.url();
  await page.getByRole("link", { name: "Back to Search", exact: true }).click();
  await expect(page).toHaveURL(searchUrl.toString());
  await expect(page.getByTestId("search-card")).toHaveCount(1);

  // An expired session returns to the same chat after re-authentication.
  await page.goto(chatUrl);
  await page.context().clearCookies();
  await page.reload();
  await expect(page).toHaveURL(/\/sign-in\?returnTo=/);
  await page.getByRole("button", { name: "Sign in with Cognito" }).click();
  await page.getByRole("link", { name: "Approve sign-in" }).click();
  await expect(page).toHaveURL(chatUrl);
  await expect(page.getByTestId("chat-user-message")).toHaveCount(5);

  // A second account opens its own isolated chat and cannot read the first buyer's Engagement conversation.
  const otherContext = await browser.newContext();
  const otherPage = await otherContext.newPage();
  await signInAs(otherPage, `/buyer/listings/${draft.listing_id}/chat`, "seller");
  await expect(otherPage.getByTestId("chat-user-message")).toHaveCount(0);
  await otherContext.close();

  // Confirm fixtures helper still works alongside chat.
  await publishedSearchFixtures(request);
});
