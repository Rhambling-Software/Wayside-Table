// J0c — in with an emailed code, and no identity provider (#1148, D421).
//
// Somebody new asks for a code, reads it in their email, gives the name other
// people see and is in. Then they come back and are let straight in. The code
// goes through the product's own SMTP code to Mailpit, and nothing here knows
// it any other way.
//
// The second test is Profile → Signing in (part 2): a new address, what the old
// one is told, and signing out everywhere.
//
// One address per project and run: an address gets three codes in fifteen
// minutes, and the three projects share the stack.

import { test, expect } from "./fixtures.js";

/** The newest message to `address` that `reads` accepts and nothing has read. */
async function newMail(mail, address, used, reads) {
  let found;
  await expect
    .poll(
      async () => {
        found = (await mail()).find(
          (m) => m.To.some((to) => to.Address === address) && !used.has(m.ID) && reads.test(m.Subject),
        );
        return Boolean(found);
      },
      { message: `an email to ${address}`, timeout: 20_000 },
    )
    .toBe(true);
  used.add(found.ID);
  return found;
}

const CODE = /^(\d{4} \d{4}) is your Wayside Table code$/;
const newCode = async (mail, address, used) =>
  CODE.exec((await newMail(mail, address, used, CODE)).Subject)[1];

test("a new person makes an account with a code, and comes back with another", async ({
  page,
  mail,
  axe,
}, testInfo) => {
  const address = `rowan-${testInfo.project.name}-${testInfo.retry}@e2e.invalid`;
  const used = new Set();

  await page.goto("/login");
  await page.getByLabel("Email address").fill(address);
  await page.getByLabel("Email address").press("Enter");

  const field = page.getByLabel("Code");
  await expect(field).toBeFocused();
  await expect(page.getByText(address)).toBeVisible();
  await axe();

  // A wrong one first: it is told on the field, and the right one still works.
  const code = await newCode(mail, address, used);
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
  await field.fill(await newCode(mail, address, used));
  await field.press("Enter");
  await page.waitForURL(/\/profile\b/);
});

test("a changed address tells the old one, and every device can be signed out", async ({
  page,
  mail,
  mailMessage,
  axe,
}, testInfo) => {
  const old = `wilf-${testInfo.project.name}-${testInfo.retry}@e2e.invalid`;
  const taken = `new-${old}`;
  const used = new Set();

  await page.goto("/login?next=%2Fprofile");
  await page.getByLabel("Email address").fill(old);
  await page.getByLabel("Email address").press("Enter");
  await page.getByLabel("Code").fill(await newCode(mail, old, used));
  await page.getByLabel("Code").press("Enter");
  await page.getByLabel("Name other people see").fill("Wilf");
  await page.getByLabel("Name other people see").press("Enter");
  await page.waitForURL(/\/profile\b/);

  // The sign-in's own code is recent, so nothing asks for another first.
  await page.getByRole("button", { name: "Change address" }).press("Enter");
  const dialog = page.getByRole("dialog", { name: "Change address" });
  await dialog.getByLabel("New email address").fill(taken);
  await axe();
  await dialog.getByLabel("New email address").press("Enter");
  await dialog.getByLabel("Code").fill(await newCode(mail, taken, used));
  await dialog.getByLabel("Code").press("Enter");
  await expect(page.getByText("Your address is saved")).toBeVisible();

  const notice = await newMail(mail, old, used, /has a new address$/);
  // It was this account's for a few seconds, so it is told and gets no way back:
  // a link is for an address used for a day (tests/test_sign_in_address.py).
  expect((await mailMessage(notice.ID)).Text).not.toContain("/restore-address");
  await page.goto("/restore-address#not-a-link");
  await expect(page.getByText("This link has run out")).toBeVisible();
  await axe();

  // Every device out, this one too.
  await page.goto("/profile");
  await page.getByRole("button", { name: "Sign out everywhere" }).press("Enter");
  const sure = page.getByRole("dialog", { name: "Sign out everywhere" });
  await sure.getByRole("button", { name: "Sign out everywhere" }).press("Enter");
  await page.waitForURL(/\/login\b/);
  await page.goto("/profile");
  await expect(page).toHaveURL(/\/login\b/);
});
