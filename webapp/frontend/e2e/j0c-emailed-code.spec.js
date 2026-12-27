// J0c — in with an emailed code, and no identity provider (#1148, D421).
//
// Somebody new asks for a code, reads it in their email, gives the name other
// people see and is in. Then they come back and are let straight in. The code
// goes through the product's own SMTP code to Mailpit, and nothing here knows
// it any other way.
//
// One address per project and run: an address gets three codes in fifteen
// minutes, and the three projects share the stack.

import { test, expect } from "./fixtures.js";

test("a new person makes an account with a code, and comes back with another", async ({
  page,
  mail,
  axe,
}, testInfo) => {
  const address = `rowan-${testInfo.project.name}-${testInfo.retry}@e2e.invalid`;
  const used = new Set();

  /** The newest code sent to this address that hasn't been read yet. */
  async function newCode() {
    let code;
    await expect
      .poll(
        async () => {
          const message = (await mail()).find(
            (m) => m.To.some((to) => to.Address === address) && !used.has(m.ID),
          );
          code = /^(\d{4} \d{4}) is your Wayside Table code$/.exec(message?.Subject ?? "")?.[1];
          if (code) used.add(message.ID);
          return Boolean(code);
        },
        { message: `a code emailed to ${address}`, timeout: 20_000 },
      )
      .toBe(true);
    return code;
  }

  await page.goto("/login");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Email address").press("Enter");

  const field = page.getByLabel("Code");
  await expect(field).toBeFocused();
  await expect(page.getByText(address)).toBeVisible();
  await axe();

  // A wrong one first: it is told on the field, and the right one still works.
  const code = await newCode();
  await field.fill(code === "1234 5678" ? "8765 4321" : "1234 5678");
  await field.press("Enter");
  await expect(page.getByText("That code is wrong. You have 4 tries left.")).toBeVisible();
  await axe();
  await field.fill(code);
  await field.press("Enter");

  await expect(page.getByRole("heading", { name: "Make your account" })).toBeVisible();
  await axe();
  const name = page.getByLabel("Name other people see");
  await expect(name).toBeFocused();
  await name.fill("Rowan");
  await name.press("Enter");
  await page.waitForURL(/\/dashboard\b/);

  // Out, and back in: the address is known now, so the code is all it takes.
  await page.request.post("/auth/logout");
  await page.goto("/login?next=%2Fprofile");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Email address").press("Enter");
  await expect(field).toBeFocused();
  await field.fill(await newCode());
  await field.press("Enter");
  await page.waitForURL(/\/profile\b/);
});
