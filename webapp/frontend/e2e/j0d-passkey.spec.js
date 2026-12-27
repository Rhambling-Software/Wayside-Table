// J0d — a passkey, from the offer to the last way back in (#1148 part 3, D421).
//
// Somebody signs in with a code, takes the offer of a passkey, and next time
// uses that. In Profile they rename it and remove it, and then only a code
// opens the account.
//
// The device is Chromium's own virtual authenticator: it makes real keys, and
// the server checks real signatures. A browser has no passkeys without HTTPS,
// which this stack doesn't have, so this file's browser is told to treat its
// address as if it did. Only the full Chromium takes that: the headless shell
// the other journeys use ignores it.

import { test, expect } from "./fixtures.js";

const origin = new URL(process.env.PLAYWRIGHT_BASE_URL || "http://frontend").origin;
test.use({ channel: "chromium", launchOptions: { args: [`--unsafely-treat-insecure-origin-as-secure=${origin}`] } });

/** A device with a lock of its own, that says yes when `present`. */
async function device(page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  return {
    present: (enabled) =>
      cdp.send("WebAuthn.setAutomaticPresenceSimulation", { authenticatorId, enabled }),
  };
}

const CODE = /^(\d{4} \d{4}) is your Wayside Table code$/;

test("a passkey signs in, and stops when it is removed", async ({ page, mail, axe }, testInfo) => {
  const address = `ines-${testInfo.project.name}-${testInfo.retry}@e2e.invalid`;
  const phone = await device(page);

  await page.goto("/login");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Email address").press("Enter");
  let code;
  await expect
    .poll(
      async () => {
        const sent = (await mail()).find((m) => m.To.some((to) => to.Address === address));
        code = CODE.exec(sent?.Subject ?? "")?.[1];
        return Boolean(code);
      },
      { message: `a code to ${address}`, timeout: 20_000 },
    )
    .toBe(true);
  await page.getByLabel("Code").fill(code);
  await page.getByLabel("Code").press("Enter");
  await page.getByLabel("Name other people see").fill("Ines");
  await page.getByLabel("Name other people see").press("Enter");

  // Offered once, before the page they were going to.
  await expect(page.getByRole("heading", { name: "Add a passkey" })).toBeFocused();
  await axe();
  await page.getByRole("button", { name: "Add a passkey" }).press("Enter");
  await page.waitForURL(/\/dashboard\b/);

  // Out. The person says no the first time, so nothing signs them in.
  await page.request.post("/auth/logout");
  await phone.present(false);
  await page.goto("/login?next=%2Fprofile");
  const button = page.getByRole("button", { name: "Use a passkey" });
  await expect(button).toBeVisible();
  await axe();
  await phone.present(true);
  await button.press("Enter");
  await page.waitForURL(/\/profile\b/);

  await expect(page.getByRole("heading", { name: "Passkeys" })).toBeVisible();
  await page.getByRole("button", { name: /^Rename passkey/ }).press("Enter");
  const rename = page.getByRole("dialog", { name: "Rename passkey" });
  await rename.getByLabel("Name").fill("My tablet");
  await rename.getByLabel("Name").press("Enter");
  await expect(page.getByText("My tablet")).toBeVisible();
  await axe();

  await page.getByRole("button", { name: "Remove passkey “My tablet”" }).press("Enter");
  const remove = page.getByRole("dialog", { name: "Remove passkey “My tablet”" });
  await remove.getByRole("button", { name: "Remove passkey" }).press("Enter");
  await expect(page.getByText("You have no passkeys.")).toBeVisible();

  // The device still has it. The account doesn't.
  await page.request.post("/auth/logout");
  await phone.present(false);
  await page.goto("/login");
  await expect(button).toBeVisible();
  await phone.present(true);
  await button.press("Enter");
  await expect(page.getByText("The passkey didn’t sign you in")).toBeVisible();
  await expect(page).toHaveURL(/\/login\b/);
});
