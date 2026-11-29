import { expect, test, type Page } from "@playwright/test";
import { appOrigin } from "./fixture-settings.mjs";
import { photoSample } from "./photo-samples";
import { signInAs } from "./stack-identity";

test.use({ actionTimeout: 15000 });

async function newDraft(page: Page, type: "house" | "apartment" | "land") {
  await page.getByLabel("Property type").selectOption(type);
  await page.getByRole("button", { name: "Create draft", exact: true }).click();
  await expect(page.getByRole("heading", { name: `${type} draft`, exact: true })).toBeVisible();
  return new URL(page.url()).pathname;
}

async function openAssistant(page: Page) {
  await page.getByRole("link", { name: "Open Seller Assistant", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Seller Assistant", exact: true })).toBeVisible();
  await expect(page.getByLabel("Describe your property", { exact: true })).toBeVisible();
}

async function send(page: Page, text: string) {
  await page.getByLabel("Describe your property", { exact: true }).fill(text);
  await page.getByRole("button", { name: "Send message", exact: true }).click();
}

test("seller resumes review and inspection, then reviews and publishes a showcase with an optional photo suggestion", async ({ page, browser }) => {
  test.setTimeout(150000);
  await signInAs(page, "/seller/workspace", "seller");
  const editor = await newDraft(page, "house");
  const listing = editor.split("/").at(-1)!;
  await page.getByLabel("District", { exact: true }).fill("Assistant District");
  await page.getByLabel("Town", { exact: true }).fill("Assistant Town");
  await page.getByLabel("Price basis").selectOption("total");
  await page.getByLabel("Entered price").fill("320000");
  await page.getByLabel("Currency", { exact: true }).fill("LKR");
  await page.getByLabel("Land area", { exact: true }).fill("10");
  await page.getByRole("combobox", { name: "Land area unit", exact: true }).selectOption("perch");
  await page.getByLabel("Upload photos", { exact: true }).setInputFiles(photoSample("dark-entrance.png", [28, 30, 31], 768, 512));
  await expect(page.getByTestId("upload-row")).toContainText("Verified — ready to include");
  await page.getByLabel("Include photo 1 in draft", { exact: true }).check();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  await page.getByLabel("Phone 1", { exact: true }).fill("+15550102222");
  await page.getByRole("button", { name: "Save phone 1" }).click();
  await expect(page.getByRole("button", { name: "Remove phone 1" })).toBeVisible();
  await openAssistant(page);

  const message = "There are two bedrooms and one bathroom.";
  let lostTurn = false;
  await page.route(`**${editor}/assist`, async (route) => {
    const request = route.request();
    if (request.method() === "POST" && request.headers()["next-action"] && !lostTurn) {
      const args = request.postDataJSON();
      if (Array.isArray(args) && args[3] === message) {
        lostTurn = true;
        await route.fetch();
        return route.abort();
      }
    }
    return route.continue();
  });
  await send(page, message);
  await expect(page.getByRole("button", { name: "Retry message", exact: true })).toBeEnabled();
  expect(lostTurn).toBeTruthy();
  await page.unroute(`**${editor}/assist`);
  await page.reload();
  const proposal = page.getByRole("group", { name: "Draft proposal" });
  await expect(proposal).toContainText("Bedroom count");
  await expect(proposal).toContainText("Seller-provided");
  await expect(page.getByText(message, { exact: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Send message", exact: true })).toBeDisabled();
  await proposal.getByRole("button", { name: "Confirm changes" }).click();
  await expect(proposal).toContainText("Changes saved to the draft.");
  await expect(page.getByText("House draft · Revision 3")).toBeVisible();

  const inspectionAttempts: unknown[][] = [];
  await page.route(`**${editor}/assist`, async (route) => {
    const request = route.request();
    if (request.method() === "POST" && request.headers()["next-action"]) {
      const args = request.postDataJSON();
      if (Array.isArray(args) && args.length === 3 && args[0] === listing && typeof args[2] === "string") {
        inspectionAttempts.push(args);
        if (inspectionAttempts.length === 1) {
          await route.fetch();
          return route.abort();
        }
      }
    }
    return route.continue();
  });
  await page.getByRole("button", { name: "Inspect saved draft" }).click();
  await expect(page.getByText("The inspection request could not be confirmed. Retry the request.")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Retry inspection request" }).click();
  const checklist = page.getByRole("list", { name: "Inspection checklist" });
  await expect(checklist.getByText("The photo appears dark.", { exact: true })).toBeVisible({ timeout: 30000 });
  await expect(checklist.getByText("Photo 1", { exact: true }).first()).toBeVisible();
  expect(inspectionAttempts).toHaveLength(2);
  expect(inspectionAttempts[1]).toEqual(inspectionAttempts[0]);
  await page.unroute(`**${editor}/assist`);

  const other = await browser.newContext({ baseURL: appOrigin });
  try {
    const otherPage = await other.newPage();
    await signInAs(otherPage, `${editor}/assist`, "buyer");
    await expect(otherPage.getByRole("heading", { name: "This draft is unavailable to your account." })).toBeVisible();
    await expect(otherPage.getByText(message, { exact: true })).toHaveCount(0);
  } finally {
    await other.close();
  }

  // Proceed with the original photo. Checklist advice does not grant or block publication.
  await page.getByRole("link", { name: "Continue to showcase" }).click();
  await expect(page.getByLabel("Bedroom count", { exact: true })).toHaveValue("2");
  await page.getByRole("button", { name: "Generate from saved draft" }).click();
  await page.getByRole("link", { name: "Review generated showcase" }).click({ timeout: 35000 });
  await expect(page.getByLabel("Headline", { exact: true })).toHaveValue("House in Assistant Town");
  await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();
  await page.getByRole("link", { name: "Preview showcase" }).click();
  await expect(page.getByRole("heading", { name: "House in Assistant Town", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();
});

test("apartment unknowns stay blank and plot approximation survives confirmation and later draft edits", async ({ page }) => {
  test.setTimeout(110000);
  await signInAs(page, "/seller/workspace", "seller");
  await newDraft(page, "apartment");
  await openAssistant(page);
  await send(page, "I don't know which floor the apartment is on.");
  await expect(page.getByText(/Which floor is the apartment on/)).toBeVisible();
  await expect(page.getByRole("group", { name: "Draft proposal" })).toHaveCount(0);
  await page.getByRole("button", { name: "Inspect saved draft" }).click();
  const checklist = page.getByRole("list", { name: "Inspection checklist" });
  await expect(checklist.getByText("Apartment floor no is unknown in this revision.")).toBeVisible({ timeout: 30000 });
  await page.getByRole("link", { name: "Back to listing editor" }).click();
  await expect(page.getByLabel("Apartment floor no", { exact: true })).toHaveValue("");

  await page.getByRole("link", { name: "Back to seller workspace" }).click();
  await newDraft(page, "land");
  await openAssistant(page);
  await send(page, "The plot is about ten perches.");
  const proposal = page.getByRole("group", { name: "Draft proposal" });
  await expect(proposal).toContainText("Approx. 10 perch");
  await page.reload();
  await proposal.getByRole("button", { name: "Confirm changes" }).click();
  await expect(proposal).toContainText("Changes saved to the draft.");
  await expect(page.getByText("Land draft · Revision 2")).toBeVisible();
  await page.getByRole("button", { name: "Inspect saved draft" }).click();
  await expect(page.getByText("Inspection ready.")).toBeVisible({ timeout: 30000 });
  await send(page, "There is no vehicle access.");
  await expect(proposal.filter({ hasText: "Vehicle access" })).toContainText("Seller-provided");
  await page.getByRole("link", { name: "Back to listing editor" }).click();
  await expect(page.getByLabel("Land area", { exact: true })).toHaveValue(/^10(?:\.0+)?$/);
  await expect(page.getByRole("combobox", { name: "Land area approximate", exact: true })).toHaveValue("true");
  await page.getByLabel("Town", { exact: true }).fill("A later town");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  await openAssistant(page);
  await expect(page.getByText(/Inspection for an earlier revision/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Inspect latest revision" })).toBeEnabled();
  const stale = proposal.filter({ hasText: "Vehicle access" });
  await expect(stale).toContainText("This proposal is based on an earlier draft.");
  await expect(stale.getByRole("button", { name: "Confirm changes" })).toHaveCount(0);
  await stale.getByRole("button", { name: "Reject proposal" }).click();
  await expect(stale).toContainText("Proposal declined.");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
});
