import { randomUUID } from "node:crypto";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { appOrigin } from "./fixture-settings.mjs";
import { propertyCredentials, signInAs } from "./stack-identity";
import { photoSample } from "./photo-samples";

const property = "http://127.0.0.1:8000";
test.use({ actionTimeout: 15000 });

async function loaded(page: Page, selector: string, count: number) {
  const images = page.locator(selector);
  await expect(images).toHaveCount(count);
  for (const image of await images.all()) {
    await expect(image).toHaveAttribute("alt", /.+/);
    await expect.poll(() => image.evaluate((element) => (element as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  }
}

async function layouts(page: Page, testInfo: TestInfo, name: string) {
  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.screenshot({ path: testInfo.outputPath(`${name}-${viewport.width}.png`), fullPage: true });
  }
}

test("verified photos flow through draft, gallery, story and publication with retry and snapshot isolation", async ({ page, browser, request }, testInfo) => {
  test.setTimeout(150000);
  const seller = await propertyCredentials(request, "seller");
  const buyerHeaders = await propertyCredentials(request, "buyer");
  const town = "Photo Town " + randomUUID().slice(0, 8);
  await signInAs(page, "/seller/workspace", "seller");
  await page.getByRole("button", { name: "Create draft", exact: true }).click();
  await expect(page.getByRole("heading", { name: "house draft", exact: true })).toBeVisible();
  const editor = new URL(page.url()).pathname;
  const listingId = editor.split("/").pop()!;
  const api = `${property}/listings/${listingId}`;
  const getDraft = async () => (await request.get(api, { headers: seller })).json();
  const getInventory = async () => (await request.get(api + "/photos", { headers: seller })).json();
  await page.getByLabel("District", { exact: true }).fill("Photo District");
  await page.getByLabel("Town", { exact: true }).fill(town);
  await page.getByLabel("Price basis").selectOption("total");
  await page.getByLabel("Entered price").fill("15000000");
  await page.getByLabel("Currency", { exact: true }).fill("LKR");
  await page.getByLabel("Land area", { exact: true }).fill("12");
  await page.getByRole("combobox", { name: "Land area unit", exact: true }).selectOption("perch");
  await page.getByLabel("Bedroom count", { exact: true }).fill("3");
  await page.getByLabel("Bathroom count", { exact: true }).fill("2");

  // Browser-level network failure leaves a pending server record and no image.
  let abortNextPut = true;
  await page.route("http://127.0.0.1:47122/**", async (route) => {
    if (route.request().method() === "PUT" && abortNextPut) {
      abortNextPut = false;
      await route.abort("failed");
    } else await route.continue();
  });
  const front = photoSample("front.png", [70, 100, 65]);
  await page.getByLabel("Upload photos", { exact: true }).setInputFiles(front);
  const frontRow = page.getByTestId("upload-row").filter({ hasText: "front.png" });
  await expect(frontRow.getByRole("button", { name: "Retry front.png" })).toBeVisible();
  expect((await getInventory())[0].upload_status).toBe("pending");
  expect((await getDraft()).photos).toEqual([]);
  await expect(page.getByLabel("Include photo 1 in draft", { exact: true })).toHaveCount(0);
  await frontRow.getByRole("button", { name: "Retry front.png" }).click();
  await expect(frontRow).toContainText("Verified — ready to include");

  // A declared image with spoofed bytes is rejected by Property after real PUT/HEAD/Range.
  await page.getByLabel("Upload photos", { exact: true }).setInputFiles({ name: "spoof.png", mimeType: "image/png", buffer: Buffer.from("not image bytes") });
  const spoofRow = page.getByTestId("upload-row").filter({ hasText: "spoof.png" });
  await expect(spoofRow.getByRole("button", { name: "Retry spoof.png" })).toBeVisible();
  await expect.poll(async () => (await getInventory()).filter((photo: { upload_status: string }) => photo.upload_status === "rejected").length).toBe(1);
  expect((await getDraft()).photos).toEqual([]);
  const garden = photoSample("garden.png", [130, 145, 90]);
  const terrace = photoSample("terrace.png", [170, 125, 80]);
  await page.getByLabel("Upload photos", { exact: true }).setInputFiles([garden, terrace]);
  await expect(page.getByTestId("upload-row").filter({ hasText: "garden.png" })).toContainText("Verified — ready to include");
  await expect(page.getByTestId("upload-row").filter({ hasText: "terrace.png" })).toContainText("Verified — ready to include");
  await loaded(page, ".photo-option img", 3);
  for (let index = 1; index <= 3; index++) await page.getByLabel(`Include photo ${index} in draft`, { exact: true }).check();
  await page.getByRole("button", { name: "Move draft photo 3 earlier", exact: true }).click();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
  const second = await getDraft();
  expect(second.photos).toHaveLength(3);
  await page.getByLabel("Phone 1", { exact: true }).fill("+15550106666");
  await page.getByRole("button", { name: "Save phone 1", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove phone 1", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Apply authored starter" }).click();
  await page.getByLabel("Headline", { exact: true }).fill("Photo acceptance home");
  for (let index = 1; index <= 3; index++) await page.getByLabel(`Use draft photo ${index} in gallery`, { exact: true }).check();
  await page.getByRole("button", { name: "Move gallery photo 2 earlier", exact: true }).click();
  for (let index = 1; index <= 3; index++) {
    await page.getByLabel(`Caption for gallery photo ${index}`, { exact: true }).fill(`Published view ${index}`);
    await page.getByLabel(`Feature gallery photo ${index}`, { exact: true }).check();
    await page.getByLabel(`Story title ${index}`, { exact: true }).fill(`Photo story ${index}`);
    await page.getByLabel(`Story text ${index}`, { exact: true }).fill(`Seller-authored story for view ${index}.`);
  }
  await page.getByRole("button", { name: "Move featured photo 3 earlier", exact: true }).click();
  await page.getByRole("button", { name: "Save showcase", exact: true }).click();
  await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();
  await layouts(page, testInfo, "photo-editor");
  const previewResponse = await request.get(api + "/showcase", { headers: seller });
  expect(previewResponse.headers()["cache-control"]).toBe("no-store");
  const preview = await previewResponse.json();
  expect(preview.gallery_photos).toHaveLength(3);
  expect(preview.featured_photos.map((photo: { title: string }) => photo.title)).toEqual(["Photo story 1", "Photo story 3", "Photo story 2"]);
  const blocked = (await getInventory()).filter((photo: { upload_status: string }) => photo.upload_status !== "verified");
  expect(blocked).toHaveLength(1);
  expect(blocked[0]).not.toHaveProperty("url");
  expect(preview.gallery_photos.map((photo: { photo_id: string }) => photo.photo_id)).not.toContain(blocked[0].id);
  await page.getByRole("link", { name: "Preview showcase", exact: true }).click();
  await loaded(page, "article img", 7);
  await expect(page.getByText("No photos published yet")).toHaveCount(0);
  await page.getByRole("button", { name: "Publish listing", exact: true }).click();
  await expect(page.getByText("Listing published.", { exact: true })).toBeVisible();

  const buyer = await browser.newPage({ baseURL: appOrigin });
  try {
    await signInAs(buyer, `/buyer/listings/${listingId}`, "buyer");
    await loaded(buyer, "article img", 7);
    await expect(buyer.locator(".showcase-story-row")).toHaveCount(3);
    await expect(buyer.locator(".showcase-gallery figure")).toHaveCount(3);
    await layouts(buyer, testInfo, "published-photos");
    const original = await (await request.get(property + "/published-listings/" + listingId, { headers: buyerHeaders })).json();
    await buyer.goto("/buyer/search?town=" + encodeURIComponent(town));
    const card = buyer.getByTestId("search-card").filter({ hasText: "Photo acceptance home" });
    await loaded(buyer, "[data-listing-id='" + listingId + "'] img", 1);
    await expect(card.getByText("No photos published yet")).toHaveCount(0);
    await layouts(buyer, testInfo, "photo-search");
    const originalCover = await card.locator("img").getAttribute("src");
    expect(new URL(originalCover!).pathname).toBe(new URL(original.gallery_photos[0].url).pathname);
    // Existing presigned upload cannot replace a verified, now published object.
    const firstPhoto = (await getInventory()).find((photo: { upload_status: string }) => photo.upload_status === "verified");
    const replay = await request.post(api + "/photos/uploads", { headers: seller, data: {
      upload_action_id: firstPhoto.upload_action_id, filename: "front.png", content_type: firstPhoto.content_type, size_bytes: firstPhoto.size_bytes } });
    expect(replay.status()).toBe(200);
    const upload = await replay.json();
    expect((await request.put(upload.upload_url, { headers: upload.required_headers, data: front.buffer })).status()).toBe(412);

    await page.goto(editor);
    await page.getByRole("button", { name: "Move draft photo 3 earlier", exact: true }).click();
    await page.getByRole("button", { name: "Save draft", exact: true }).click();
    await expect(page.getByText("Draft saved.", { exact: true })).toBeVisible();
    await expect(page.getByText(/showcase is based on an earlier revision/)).toBeVisible();
    await page.getByRole("button", { name: "Move gallery photo 3 earlier", exact: true }).click();
    await page.getByLabel("Caption for gallery photo 1", { exact: true }).fill("Private draft caption");
    await page.getByRole("button", { name: "Save showcase", exact: true }).click();
    await expect(page.getByText("Showcase saved.", { exact: true })).toBeVisible();
    await expect(page.getByText("Ready to publish this revision and showcase.")).toBeVisible();
    const current = await (await request.get(api + "/showcase", { headers: seller })).json();
    expect(current.revision.id).not.toBe(original.listing_revision_id);
    expect(current.gallery_photos.map((photo: { photo_id: string }) => photo.photo_id)).not.toEqual(original.gallery_photos.map((photo: { photo_id: string }) => photo.photo_id));
    await buyer.reload();
    await loaded(buyer, "[data-listing-id='" + listingId + "'] img", 1);
    expect(new URL((await card.locator("img").getAttribute("src"))!).pathname).toBe(new URL(originalCover!).pathname);
    await buyer.goto(`/buyer/listings/${listingId}`);
    await loaded(buyer, "article img", 7);
    await expect(buyer.getByText("Private draft caption")).toHaveCount(0);
    await expect(buyer.locator(".showcase-gallery figcaption")).toHaveText(["Published view 1", "Published view 2", "Published view 3"]);
    const later = await (await request.get(property + "/published-listings/" + listingId, { headers: buyerHeaders })).json();
    expect(later.gallery_photos.map((photo: { photo_id: string }) => photo.photo_id)).toEqual(original.gallery_photos.map((photo: { photo_id: string }) => photo.photo_id));
    expect(later.featured_photos.map((photo: { photo_id: string }) => photo.photo_id)).toEqual(original.featured_photos.map((photo: { photo_id: string }) => photo.photo_id));
    expect((await buyer.locator("body").innerText())).not.toContain("15550106666");
    expect((await request.get(api + "/photos", { headers: buyerHeaders })).status()).toBe(404);
  } finally {
    await buyer.close();
  }
});
