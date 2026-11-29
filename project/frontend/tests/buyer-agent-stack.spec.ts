import { expect, test } from "@playwright/test";
import { signInAs } from "./stack-identity";
import { publishedSearchFixtures } from "./search-fixtures";

test("Buyer Agent interprets requirements and restores grounded results after listing navigation", async ({ page, request }) => {
  test.setTimeout(90000);
  const fixtures = await publishedSearchFixtures(request);
  const query = `Find properties in ${fixtures.town} under LKR 5,100,000 with vehicle access required; preferably land.`;
  const endpoint = "http://127.0.0.1:8002/buyer/search";
  expect((await request.post(endpoint, { data: { query } })).status()).toBe(401);
  const api = await request.post(endpoint, { data: { query }, headers: {
    ...fixtures.buyer, "X-EstateFlow-Service-Token": process.env.ESTATEFLOW_FRONTEND_TO_AGENT_TOKEN!,
  } });
  expect(api.status()).toBe(200);
  expect(api.headers()["cache-control"]).toBe("no-store");
  const result = await api.json();
  expect(result.status).toBe("results");
  expect(result.results.items.map((item: { listing_id: string }) => item.listing_id)).toEqual([fixtures.land.id, fixtures.unknown.id]);
  expect(result.results.items[1].match_status).toBe("needs_confirmation");
  await signInAs(page, "/buyer/search", "buyer");

  const input = page.getByRole("textbox", { name: /describe the property/i });
  const submit = page.getByRole("button", { name: "Search listings" });
  await input.fill("Only show listings with a private address");
  await submit.click();
  await expect(page.getByRole("alert").filter({ hasText: "Some criteria aren’t available" })).toBeVisible();
  await expect(input).toHaveValue("Only show listings with a private address");
  await input.fill(query);
  await submit.click();
  await expect(page.getByRole("textbox", { name: "Town", exact: true })).toHaveValue(fixtures.town);
  await expect(page.getByRole("spinbutton", { name: "Maximum price", exact: true })).toHaveValue("5100000");
  await expect(page.getByRole("combobox", { name: "Vehicle access", exact: true })).toHaveValue("required");

  const cards = page.getByTestId("search-card");
  await expect(cards).toHaveCount(2);
  await expect(cards.nth(0)).toHaveAttribute("data-listing-id", fixtures.land.id);
  await expect(cards.nth(1)).toHaveAttribute("data-listing-id", fixtures.unknown.id);
  await expect(cards.nth(0)).toContainText("Land · Preference met");
  await expect(cards.nth(1)).toContainText("Land · Preference unmet");
  await expect(cards.nth(1)).toContainText("Unknown — needs confirmation");
  await expect(page.getByText(fixtures.house.headline, { exact: true })).toHaveCount(0);
  await expect(page.getByText(fixtures.draft.headline, { exact: true })).toHaveCount(0);
  await expect(page.locator("body")).not.toContainText(fixtures.phone);

  const search = new URL(page.url());
  expect(search.searchParams.get("preferences")).toBe('[{"property_type":"land"}]');
  expect(search.searchParams.has("query")).toBe(false);
  const listing = cards.nth(1).getByRole("link", { name: fixtures.unknown.headline });
  const href = await listing.getAttribute("href");
  expect(new URL(href!, page.url()).searchParams.get("search")).toBe(search.search.slice(1));
  await listing.click();
  await page.getByRole("link", { name: "Back to Search", exact: true }).click();
  await expect(page).toHaveURL(search.toString());
  await expect(cards).toHaveCount(2);
  await expect(cards.nth(1)).toHaveAttribute("data-listing-id", fixtures.unknown.id);
});
