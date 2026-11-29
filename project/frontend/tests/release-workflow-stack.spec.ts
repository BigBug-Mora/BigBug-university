import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { appOrigin } from "./fixture-settings.mjs";
import { photoSample } from "./photo-samples";
import { signInAs } from "./stack-identity";

test.use({ actionTimeout: 15000 });

type PropertyScenario = {
  type: "house" | "apartment" | "land";
  label: string;
  fillFacts: (page: Page) => Promise<void>;
  expectedPriceText: string;
  disclosureKind: "phone" | "exact_location";
};

const scenarios: PropertyScenario[] = [
  {
    type: "house",
    label: "House",
    fillFacts: async (page) => {
      await page.getByLabel("Price basis").selectOption("total");
      await page.getByLabel("Entered price").fill("16500000");
      await page.getByLabel("Currency", { exact: true }).fill("LKR");
      await page.getByLabel("Land area", { exact: true }).fill("14");
      await page.getByRole("combobox", { name: "Land area unit", exact: true }).selectOption("perch");
      await page.getByLabel("Floor area", { exact: true }).fill("2100");
      await page.getByRole("combobox", { name: "Floor area unit", exact: true }).selectOption("sq_ft");
      await page.getByLabel("Bedroom count", { exact: true }).fill("3");
      await page.getByLabel("Bathroom count", { exact: true }).fill("2");
      await page.getByLabel("Parking spaces", { exact: true }).fill("2");
      await page.getByRole("combobox", { name: "Vehicle access", exact: true }).selectOption("true");
    },
    expectedPriceText: "LKR 16,500,000",
    disclosureKind: "phone",
  },
  {
    type: "apartment",
    label: "Apartment",
    fillFacts: async (page) => {
      await page.getByLabel("Price basis").selectOption("total");
      await page.getByLabel("Entered price").fill("24000000");
      await page.getByLabel("Currency", { exact: true }).fill("LKR");
      await page.getByLabel("Floor area", { exact: true }).fill("1450");
      await page.getByRole("combobox", { name: "Floor area unit", exact: true }).selectOption("sq_ft");
      await page.getByLabel("Bedroom count", { exact: true }).fill("2");
      await page.getByLabel("Bathroom count", { exact: true }).fill("2");
      await page.getByLabel("Parking spaces", { exact: true }).fill("1");
      await page.getByRole("combobox", { name: "Vehicle access", exact: true }).selectOption("true");
    },
    expectedPriceText: "LKR 24,000,000",
    disclosureKind: "exact_location",
  },
  {
    type: "land",
    label: "Land",
    fillFacts: async (page) => {
      await page.getByLabel("Price basis").selectOption("per_unit");
      await page.getByLabel("Entered price").fill("350000");
      await page.getByLabel("Currency", { exact: true }).fill("LKR");
      await page.getByRole("combobox", { name: "Price area unit", exact: true }).selectOption("perch");
      await page.getByLabel("Land area", { exact: true }).fill("20");
      await page.getByRole("combobox", { name: "Land area unit", exact: true }).selectOption("perch");
      await page.getByRole("combobox", { name: "Land area approximate", exact: true }).selectOption("true");
      await page.getByRole("combobox", { name: "Vehicle access", exact: true }).selectOption("true");
    },
    expectedPriceText: "LKR 350,000 / perch",
    disclosureKind: "phone",
  },
];

for (const scenario of scenarios) {
  test(`full seller-to-buyer release workflow passes for ${scenario.type}`, async ({ page, browser }) => {
    test.setTimeout(180000);
    const tag = randomUUID().slice(0, 8);
    const town = `Release ${scenario.label} ${tag}`;
    const phone = `+9477555${tag.slice(0, 4).replace(/[^0-9]/g, "1").padEnd(4, "2")}`;
    const address = `Private ${scenario.label} Lane ${tag}`;
    const editedHeadline = `Edited ${scenario.label} ${tag}`;
    const editedDescription = `Seller-reviewed ${scenario.type} showcase copy for ${town}.`;
    const roadWording = "About 16 feet, near the gate";

    // 1. Seller creates a draft, uploads a dark photo, fills facts + private details.
    await signInAs(page, "/seller/workspace", "seller");
    await page.getByLabel("Property type").selectOption(scenario.type);
    await page.getByRole("button", { name: "Create draft", exact: true }).click();
    await expect(page.getByRole("heading", { name: `${scenario.type} draft`, exact: true })).toBeVisible();
    const editorPath = new URL(page.url()).pathname;
    const listingId = editorPath.split("/").at(-1)!;

    await page.getByLabel("District", { exact: true }).fill("Release District");
    await page.getByLabel("Town", { exact: true }).fill(town);
    await scenario.fillFacts(page);

    await page.getByLabel("Upload photos", { exact: true }).setInputFiles(
      photoSample("dark-entrance.png", [28, 30, 31], 768, 512),
    );
    await expect(page.getByTestId("upload-row")).toContainText("Verified — ready to include");
    await page.getByLabel("Include photo 1 in draft", { exact: true }).check();
    await page.getByRole("button", { name: "Save draft", exact: true }).click();
    await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();

    await page.getByLabel("Phone 1", { exact: true }).fill(phone);
    await page.getByRole("button", { name: "Save phone 1", exact: true }).click();
    await expect(page.getByRole("button", { name: "Remove phone 1", exact: true })).toBeVisible();

    await page.getByLabel("Written address", { exact: true }).fill(address);
    await page.getByRole("button", { name: "Save written address", exact: true }).click();
    await expect(page.getByRole("button", { name: "Remove written address", exact: true })).toBeVisible();

    // 2. Seller reviews inspection suggestions in Seller Assistant.
    await page.getByRole("link", { name: "Open Seller Assistant", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Seller Assistant", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Inspect saved draft" }).click();
    const checklist = page.getByRole("list", { name: "Inspection checklist" });
    await expect(checklist.getByText("The photo appears dark.", { exact: true })).toBeVisible({ timeout: 30000 });
    await expect(checklist.getByText("Access road width is unknown in this revision.", { exact: true })).toBeVisible();

    // 3. Seller generates, edits, previews, and explicitly publishes the showcase.
    await page.getByRole("link", { name: "Continue to showcase" }).click();
    await page.getByRole("button", { name: "Generate from saved draft" }).click();
    await page.getByRole("link", { name: "Review generated showcase" }).click({ timeout: 35000 });

    const headlineInput = page.getByLabel("Headline", { exact: true });
    await expect(headlineInput).toHaveValue(`${scenario.label} in ${town}`);
    await headlineInput.fill(editedHeadline);
    await page.getByRole("textbox", { name: "Description", exact: true }).fill(editedDescription);
    await page.getByRole("button", { name: "Save showcase", exact: true }).click();
    await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();

    await page.getByRole("link", { name: "Preview showcase" }).click();
    await expect(page.getByText("Seller preview · Not a publication")).toBeVisible();
    await expect(page.getByRole("heading", { name: editedHeadline, exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Publish listing", exact: true }).click();
    await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();

    // 4. Signed-in buyer searches for the published listing, opens it, and asks about missing road width.
    const buyerContext = await browser.newContext({ baseURL: appOrigin });
    const otherBuyerContext = await browser.newContext({ baseURL: appOrigin });
    try {
      const buyerPage = await buyerContext.newPage();
      await signInAs(buyerPage, "/buyer/search", "buyer");
      await buyerPage.getByRole("combobox", { name: "Property type", exact: true }).selectOption(scenario.type);
      await buyerPage.getByRole("textbox", { name: "Town", exact: true }).fill(town);
      await buyerPage.getByRole("button", { name: "Apply filters" }).click();
      await expect(buyerPage.getByTestId("search-card")).toHaveCount(1);
      await expect(buyerPage.getByTestId("search-card")).toContainText(editedHeadline);
      await buyerPage.getByRole("link", { name: editedHeadline }).click();

      await expect(buyerPage.getByRole("heading", { name: editedHeadline, exact: true })).toBeVisible();
      await expect(buyerPage.getByTestId("asking-price")).toContainText(scenario.expectedPriceText);
      await expect(buyerPage.locator("body")).not.toContainText(phone);
      await expect(buyerPage.locator("body")).not.toContainText(address);
      await expect(buyerPage.locator("body")).not.toContainText("16 ft");

      await buyerPage.getByRole("link", { name: "Property Chat", exact: true }).click();
      await buyerPage.getByRole("textbox", { name: /ask about this property/i }).fill("How wide is the access road?");
      await buyerPage.getByRole("button", { name: "Send message" }).click();
      const offer = buyerPage.getByTestId("chat-offer-card").last();
      await expect(offer).toHaveAttribute("data-fact-key", "access_road_width");
      await offer.getByRole("button", { name: "Ask the seller" }).click();
      await expect(offer).toHaveAttribute("data-inquiry-status", "pending");

      // 5. Seller reviews and shares the answer; buyer receives it in chat while public page stays unchanged.
      await page.goto(`${editorPath}/assist`);
      const groupOptionValue = await page
        .locator("#seller-reply-target option", { hasText: "Inquiry: Access road width" })
        .getAttribute("value");
      expect(groupOptionValue).toBeTruthy();
      await page.locator("#seller-reply-target").selectOption(groupOptionValue!);
      await page.getByLabel("Describe your property", { exact: true }).fill(roadWording);
      await page.getByRole("button", { name: "Send message", exact: true }).click();
      const reviewCard = page.getByTestId("inquiry-review-card").last();
      await expect(reviewCard).toContainText(roadWording);
      await reviewCard.getByRole("button", { name: "Share answer" }).click();
      await expect(page.getByTestId("inquiry-shared-outcome").last()).toContainText("Shared to Property Chat.");

      await buyerPage.reload();
      await expect(buyerPage.getByTestId("chat-shared-answer")).toHaveCount(1);
      await expect(buyerPage.getByTestId("chat-shared-answer").first()).toContainText(roadWording);

      await buyerPage.getByRole("link", { name: "Back to listing", exact: true }).click();
      await expect(buyerPage.locator("body")).not.toContainText("16 ft");

      // 6. Seller approves public display and republishes; public page now shows the road width.
      await page.goto(editorPath);
      await page.getByLabel("Show access road width on the published page").check();
      await page.getByRole("button", { name: "Save draft", exact: true }).click();
      await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
      await expect(page.getByText(/Author the copy for saved revision 4\./)).toBeVisible();
      await page.getByRole("button", { name: "Save showcase", exact: true }).click();
      await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();
      await page.getByRole("button", { name: "Publish listing", exact: true }).click();
      await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();

      await buyerPage.reload();
      await expect(buyerPage.locator("body")).toContainText("16 ft");

      // 7. Buyer requests a private detail, seller grants it, buyer opens it, and another buyer is denied.
      if (scenario.disclosureKind === "phone") {
        await buyerPage.getByTestId("disclosure-card-phone").getByRole("button", { name: "Request phone number" }).click();
        await expect(buyerPage.getByTestId("disclosure-card-phone")).toContainText("Pending seller review");
      } else {
        await buyerPage.getByTestId("disclosure-card-exact_location").getByRole("button", { name: "Request exact location" }).click();
        await expect(buyerPage.getByTestId("disclosure-card-exact_location")).toContainText("Pending seller review");
      }

      await page.goto(`${editorPath}#disclosures`);
      await page.reload();
      const sellerCard = page.getByTestId("seller-disclosure-card").first();
      if (scenario.disclosureKind === "phone") {
        await sellerCard.getByLabel(new RegExp(`Phone 1:.*${phone.replace("+", "\\+")}`)).check();
      } else {
        await sellerCard.getByLabel(new RegExp(`Written address:.*${address}`)).check();
      }
      await sellerCard.getByRole("button", { name: "Grant selected" }).click();
      await expect(sellerCard).toHaveAttribute("data-status", "granted");

      await buyerPage.reload();
      await buyerPage.getByTestId(`disclosure-result-link-${scenario.disclosureKind}`).click();
      await expect(buyerPage).toHaveURL(new RegExp(`/buyer/listings/${listingId}/disclosures/[a-f0-9-]+`));
      const resultUrl = new URL(buyerPage.url()).pathname;
      const expectedSecret = scenario.disclosureKind === "phone" ? phone : address;
      await expect(buyerPage.getByTestId("disclosure-item-active")).toContainText(expectedSecret);

      const otherBuyerPage = await otherBuyerContext.newPage();
      await signInAs(otherBuyerPage, `/buyer/listings/${listingId}`, "buyer-b");
      const denied = await otherBuyerPage.goto(resultUrl);
      expect(denied?.status()).toBe(404);
      await expect(otherBuyerPage.locator("body")).not.toContainText(expectedSecret);
    } finally {
      await buyerContext.close();
      await otherBuyerContext.close();
    }
  });
}
