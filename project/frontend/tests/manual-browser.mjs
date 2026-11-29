import { chromium } from "playwright";

const origin = "http://127.0.0.1:3000";
const identities = {
  seller: ["/seller/workspace", "Approve as seller"],
  buyer: ["/buyer/search", "Approve sign-in"],
  "buyer-b": ["/buyer/search", "Approve as buyer B"],
  "buyer-c": ["/buyer/search", "Approve as buyer C"],
};
const smoke = process.argv[2] === "--check";
const browser = await chromium.launch({
  headless: smoke,
  args: ["--host-resolver-rules=MAP identity-fixture 127.0.0.1", "--no-proxy-server"],
});
const disconnected = new Promise((resolve) => browser.once("disconnected", resolve));
process.once("SIGINT", () => void browser.close());

try {
  for (const [role, [destination, approval]] of Object.entries(identities)) {
    const context = await browser.newContext({ baseURL: origin });
    const page = await context.newPage();
    await page.goto(destination);
    await page.getByRole("button", { name: "Sign in with Cognito" }).click();
    await page.getByRole("link", { name: approval, exact: true }).click();
    await page.waitForURL(origin + destination);
    console.log(`${role} signed in at ${origin}${destination}`);
  }
  if (!smoke) {
    console.log("The seller and buyer sessions are open. Press Ctrl+C here to close them.");
    await disconnected;
  }
} finally {
  await browser.close();
}
