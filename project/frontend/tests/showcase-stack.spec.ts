import { expect, test } from "@playwright/test";
import { appOrigin } from "./fixture-settings.mjs";
import { signInAs } from "./stack-identity";

test.use({ actionTimeout: 15000 });

test("seller authors, previews and publishes the no-photo showcase through the UI", async ({ page }, testInfo) => {
  test.setTimeout(90000);
  await page.goto("/seller/workspace");
  await page.getByRole("button", { name: "Sign in with Cognito" }).click();
  await page.getByRole("link", { name: "Approve as seller" }).click();
  await expect(page.getByRole("heading", { name: "Seller workspace" })).toBeVisible();
  await page.getByRole("button", { name: "Create draft" }).click();
  await expect(page.getByRole("heading", { name: "house draft", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Apply authored starter" }).click();
  await page.getByRole("button", { name: "Save showcase", exact: true }).click();
  await expect(page.getByText("Showcase saved.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(page.getByText(/Publication requires:/)).toBeVisible();
  await page.getByLabel("District", { exact: true }).fill("Fictional District");
  await page.getByLabel("Town", { exact: true }).fill("Courtyard Town");
  await page.getByLabel("Price basis").selectOption("total");
  await page.getByLabel("Entered price").fill("100000");
  await page.getByLabel("Currency", { exact: true }).fill("LKR");
  await page.getByLabel("Land area", { exact: true }).fill("12");
  await page.getByRole("combobox", { name: "Land area unit", exact: true }).selectOption("perch");
  await page.getByLabel("Bedroom count", { exact: true }).fill("0");
  await page.getByLabel("Bathroom count", { exact: true }).fill("1");
  await page.getByLabel("Parking spaces", { exact: true }).fill("0");
  await page.getByRole("combobox", { name: "Vehicle access", exact: true }).selectOption("false");
  await page.getByLabel("Access road width", { exact: true }).fill("15");
  await page.getByRole("combobox", { name: "Road unit", exact: true }).selectOption("ft");
  await page.getByLabel("Show access road width on the published page").check();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  await expect(page.getByText(/showcase is based on an earlier revision/)).toBeVisible();
  await page.getByLabel("Phone 1", { exact: true }).fill("+15550101111");
  await page.getByRole("button", { name: "Save phone 1", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove phone 1", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Apply authored starter" }).click();
  await page.getByRole("button", { name: "Save showcase", exact: true }).click();
  await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();
  await page.getByRole("link", { name: "Preview showcase" }).click();
  await expect(page.getByText("Seller preview · Not a publication")).toBeVisible();
  await expect(page.getByRole("heading", { name: "House in Courtyard Town, Fictional District" })).toBeVisible();
  await expect(page.getByText("No photos published yet")).toBeVisible();
  await expect(page.locator("article img")).toHaveCount(0);
  await expect(page.getByTestId("asking-price")).toHaveText("LKR 100,000");
  await expect(page.locator(".showcase-fact-row").filter({ hasText: "Vehicle access" })).toContainText("No");
  await expect(page.locator(".showcase-fact-row").filter({ hasText: "Parking spaces" }).first()).toContainText("0");
  await expect(page.getByText("15 ft", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "View published listing" }).click();
  await expect(page.getByRole("heading", { name: "House in Courtyard Town, Fictional District" })).toBeVisible();
  await expect(page.getByText("Seller preview · Not a publication")).toHaveCount(0);
  await expect(page.getByTestId("asking-price")).toHaveText("LKR 100,000");
  await expect(page.locator("article img")).toHaveCount(0);
  await expect(page.getByText("+15550101111", { exact: true })).toHaveCount(0);
  await page.screenshot({ path: testInfo.outputPath("showcase-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await page.screenshot({ path: testInfo.outputPath("showcase-mobile.png"), fullPage: true });
});

test("seller reviews and explicitly publishes a generated showcase while a late job preserves manual edits", async ({ page, browser }) => {
  test.setTimeout(150000);
  await signInAs(page, "/seller/workspace", "seller");
  await page.getByRole("button", { name: "Create draft" }).click();
  await expect(page.getByRole("heading", { name: "house draft", exact: true })).toBeVisible();
  const listingId = new URL(page.url()).pathname.split("/").at(-1)!;
  const publishedPath = `/buyer/listings/${listingId}`;

  await page.getByLabel("District", { exact: true }).fill("Fictional District");
  await page.getByLabel("Town", { exact: true }).fill("Original Review Town");
  await page.getByLabel("Price basis").selectOption("total");
  await page.getByLabel("Entered price").fill("100000");
  await page.getByLabel("Currency", { exact: true }).fill("LKR");
  await page.getByLabel("Land area", { exact: true }).fill("12.5");
  await page.getByRole("combobox", { name: "Land area unit", exact: true }).selectOption("perch");
  await page.getByLabel("Bedroom count", { exact: true }).fill("2");
  await page.getByLabel("Bathroom count", { exact: true }).fill("1");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  await page.getByLabel("Phone 1", { exact: true }).fill("+15550101111");
  await page.getByRole("button", { name: "Save phone 1", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove phone 1", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Apply authored starter" }).click();
  await page.getByRole("button", { name: "Save showcase", exact: true }).click();
  await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();
  await page.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();

  const buyer = await browser.newContext({ baseURL: appOrigin });
  try {
    const buyerPage = await buyer.newPage();
    const originalHeadline = "House in Original Review Town, Fictional District";
    await signInAs(buyerPage, publishedPath, "buyer");
    await expect(buyerPage.getByRole("heading", { name: originalHeadline })).toBeVisible();

    const attempts: string[][] = [];
    await page.route(`**/seller/workspace/${listingId}`, async (route) => {
      const request = route.request();
      if (request.method() === "POST" && request.headers()["next-action"]) {
        const args = request.postDataJSON();
        if (Array.isArray(args) && args.length === 3 && args[0] === listingId) {
          attempts.push(args);
          if (attempts.length === 1) return route.abort();
        }
      }
      await route.continue();
    });
    await page.getByLabel("Town", { exact: true }).fill("Generated Review Town");
    await page.getByRole("button", { name: "Save and generate showcase" }).click();
    await expect(page.getByText(/Draft saved. Generation could not be confirmed/)).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("Town", { exact: true })).toHaveValue("Generated Review Town");
    await page.getByRole("button", { name: "Retry generation request" }).click();
    await expect(page.getByText(/Showcase generation pending|Generating showcase/)).toBeVisible();
    expect(attempts).toHaveLength(2);
    expect(attempts[1]).toEqual(attempts[0]);
    await page.unroute(`**/seller/workspace/${listingId}`);
    await page.reload();
    await expect(page.getByText(/Showcase generation pending|Generating showcase/)).toBeVisible();
    const headline = page.getByLabel("Headline", { exact: true });
    await headline.fill("Unsaved copy while generation runs");
    await expect(page.getByText("Generated showcase ready for review.")).toBeVisible({ timeout: 30000 });
    await expect(headline).toHaveValue("Unsaved copy while generation runs");
    await page.getByRole("link", { name: "Review generated showcase" }).click();
    await expect(headline).toHaveValue("House in Generated Review Town");
    await headline.fill("Seller-reviewed showcase");
    await page.getByRole("button", { name: "Save showcase", exact: true }).click();
    await expect(page.getByText("Showcase saved.", { exact: true })).toBeVisible();
    await page.getByRole("link", { name: "Preview showcase" }).click();
    await expect(page.getByRole("heading", { name: "Seller-reviewed showcase" })).toBeVisible();
    await buyerPage.reload();
    await expect(buyerPage.getByRole("heading", { name: originalHeadline })).toBeVisible();

    await page.getByRole("button", { name: "Publish listing", exact: true }).click();
    await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();
    await buyerPage.reload();
    await expect(buyerPage.getByRole("heading", { name: "Seller-reviewed showcase" })).toBeVisible();

    await page.goto(`/seller/workspace/${listingId}`);
    await page.getByRole("button", { name: "Regenerate showcase" }).click();
    await expect(page.getByText("Generating showcase.")).toBeVisible();
    await headline.fill("Manual edit saved during generation");
    await page.getByRole("button", { name: "Save showcase", exact: true }).click();
    await expect(page.getByText("Showcase saved.", { exact: true })).toBeVisible();
    await expect(page.getByText(/changed during generation/)).toBeVisible({ timeout: 30000 });
    await page.reload();
    await expect(headline).toHaveValue("Manual edit saved during generation");
    await buyerPage.reload();
    await expect(buyerPage.getByRole("heading", { name: "Seller-reviewed showcase" })).toBeVisible();
  } finally {
    await buyer.close();
  }
});
