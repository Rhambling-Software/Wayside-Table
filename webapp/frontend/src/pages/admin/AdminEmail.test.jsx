/**
 * ADMIN-3 · Email — the inline test on typed values (A10, D147), answering
 * `{sent, error}` rather than queuing.
 */

import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminEmail from "./AdminEmail.jsx";

const api = vi.hoisted(() => ({
  fetchNotificationSettings: vi.fn(),
  saveNotificationSettings: vi.fn(),
  sendTestEmail: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

// `from_address` is a bare address, not "Name <email>": the field is
// `type="email"`, and jsdom (like a real browser) blocks a native form
// submit when a field fails HTML5 constraint validation, which a
// display-name-plus-angle-brackets value does against `type="email"`.
const SETTINGS = {
  smtp: {
    host: "smtp.fastmail.example",
    port: 587,
    username: "quests@amberwake.example",
    from_address: "quests@amberwake.example",
    use_tls: true,
    configured: true,
    password_set: true,
  },
};

function renderPage() {
  render(
    <MemoryRouter>
      <AdminEmail />
    </MemoryRouter>,
  );
}

/** Whether closing the tab now would be asked about. */
const asksBeforeLeaving = () => {
  const ev = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(ev);
  return ev.defaultPrevented;
};

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchNotificationSettings.mockResolvedValue(SETTINGS);
});

describe("AdminEmail", () => {
  it("shows the loaded settings as Set up", async () => {
    renderPage();
    expect(await screen.findByDisplayValue("smtp.fastmail.example")).toBeVisible();
    expect(screen.getByText("Set up")).toBeVisible();
  });

  it("saves what was changed, and takes Saved away once edited again", async () => {
    api.saveNotificationSettings.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    renderPage();
    await screen.findByDisplayValue("smtp.fastmail.example");

    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    expect(api.saveNotificationSettings).toHaveBeenCalledWith(
      expect.objectContaining({ smtp: expect.objectContaining({ host: "smtp.fastmail.example" }) }),
    );
    await user.type(screen.getByLabelText("Server"), "x");
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("leaves the mail server to the owner where sign-in codes go through it (#1148)", async () => {
    const theirs = { ...SETTINGS, sign_in_codes_an_hour: 200, can_change_smtp: false };
    api.fetchNotificationSettings.mockResolvedValue(theirs);
    api.saveNotificationSettings.mockResolvedValue(theirs);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByLabelText("Server")).toBeDisabled();
    expect(screen.getByLabelText("Password")).toBeDisabled();
    expect(screen.getByText(/Only the server’s owner can change the mail server/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(api.saveNotificationSettings).toHaveBeenCalledWith({ sign_in_codes_an_hour: 200 });
  });

  it("asks before you leave with something unsaved, and not after a save (#1820)", async () => {
    api.saveNotificationSettings.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    renderPage();
    await screen.findByDisplayValue("smtp.fastmail.example");
    expect(asksBeforeLeaving()).toBe(false);
    await user.type(screen.getByLabelText("Password"), "hunter2");
    expect(asksBeforeLeaving()).toBe(true);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    expect(asksBeforeLeaving()).toBe(false);
  });

  it("sends a test with what is typed, and shows the server's own refusal", async () => {
    api.sendTestEmail.mockResolvedValue({ sent: false, error: "535 authentication failed" });
    const user = userEvent.setup();
    renderPage();
    await screen.findByDisplayValue("smtp.fastmail.example");

    await user.click(screen.getByRole("button", { name: "Send me a test" }));

    await waitFor(() => expect(screen.getByText(/535 authentication failed/)).toBeVisible());
    expect(api.sendTestEmail).toHaveBeenCalledWith(expect.objectContaining({ host: "smtp.fastmail.example" }));
  });

  it("disables the test until a server is set up", async () => {
    api.fetchNotificationSettings.mockResolvedValue({
      smtp: { host: "", port: 587, username: "", from_address: "", use_tls: true, configured: false },
    });
    renderPage();
    expect(await screen.findByText("Not set up")).toBeVisible();
    expect(screen.getByRole("button", { name: "Send me a test" })).toHaveAttribute("aria-disabled", "true");
  });

  // #1678: every keystroke that left the box empty put 587 back in it.
  it("lets the port be cleared and typed again, and sends a number", async () => {
    api.saveNotificationSettings.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    renderPage();
    const port = await screen.findByLabelText("Port");
    await user.clear(port);
    expect(port).toHaveValue(null);
    await user.type(port, "465");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.saveNotificationSettings).toHaveBeenCalledWith({ smtp: expect.objectContaining({ port: 465 }) }),
    );
  });

  it.each(["", "70000"])("neither saves nor tests with %j as the port", async (typed) => {
    const user = userEvent.setup();
    renderPage();
    const port = await screen.findByLabelText("Port");
    await user.clear(port);
    if (typed) await user.type(port, typed);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await user.click(screen.getByRole("button", { name: "Send me a test" }));

    expect(await screen.findByText("Type a whole number from 1 to 65535.")).toBeVisible();
    expect(api.saveNotificationSettings).not.toHaveBeenCalled();
    expect(api.sendTestEmail).not.toHaveBeenCalled();
  });

  it("shows the server's reason when it refuses a value", async () => {
    api.saveNotificationSettings.mockRejectedValue(
      Object.assign(new Error("That server is not allowed."), { status: 400 }),
    );
    const user = userEvent.setup();
    renderPage();
    await screen.findByDisplayValue("smtp.fastmail.example");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("That server is not allowed.")).toBeVisible();
  });

  it("says a password is set only when one is, and that a new server drops it", async () => {
    api.saveNotificationSettings.mockResolvedValue({
      smtp: { ...SETTINGS.smtp, host: "smtp.other.example", password_set: false },
    });
    const user = userEvent.setup();
    renderPage();
    const host = await screen.findByDisplayValue("smtp.fastmail.example");
    const password = screen.getByLabelText("Password");
    expect(password).toHaveAttribute("placeholder", "A password is set. Leave blank to keep it.");
    await user.clear(host);
    await user.type(host, "smtp.other.example");
    expect(screen.getByText(/The saved password is for the old server/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Saved")).toBeVisible();
    expect(password).toHaveAttribute("placeholder", "");
    expect(screen.queryByText(/The saved password is for the old server/)).not.toBeInTheDocument();
  });
});

it("keeps a password typed while the save was on its way (#1682)", async () => {
  let finish;
  api.saveNotificationSettings.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(SETTINGS);
      }),
  );
  const user = userEvent.setup();
  renderPage();

  const password = await screen.findByLabelText("Password");
  await user.type(password, "first");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(finish).toBeTruthy());
  await user.type(password, "-second");
  await act(async () => finish());

  expect(screen.getByLabelText("Password")).toHaveValue("first-second");
});

// #1685: every box holds something different, so one sent as another shows.
it("sends each box as itself, in the save and in the test", async () => {
  api.saveNotificationSettings.mockResolvedValue(SETTINGS);
  api.sendTestEmail.mockResolvedValue({ sent: true });
  const user = userEvent.setup();
  renderPage();
  const fill = async (label, text) => {
    const box = await screen.findByLabelText(label);
    await user.clear(box);
    await user.type(box, text);
  };
  await fill("Server", "mail.hollow.example");
  await fill("Port", "2525");
  await fill("User name", "sender-name");
  await fill("Password", "a-new-password");
  await fill("Sent from", "table@hollow.example");
  await user.click(screen.getByRole("switch", { name: "Use STARTTLS" }));
  const typed = {
    host: "mail.hollow.example",
    port: 2525,
    username: "sender-name",
    password: "a-new-password",
    from_address: "table@hollow.example",
    use_tls: false,
  };

  await user.click(screen.getByRole("button", { name: "Send me a test" }));
  await waitFor(() => expect(api.sendTestEmail).toHaveBeenCalledWith(typed));
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(api.saveNotificationSettings).toHaveBeenCalledWith({ smtp: typed }));
});

it("sets the codes an hour only where people sign in with a code (#1148)", async () => {
  renderPage();
  await screen.findByDisplayValue("smtp.fastmail.example");
  expect(screen.queryByLabelText("Sign-in codes an hour")).not.toBeInTheDocument();
});

it("saves the codes an hour, and refuses a number it can't take", async () => {
  api.fetchNotificationSettings.mockResolvedValue({ ...SETTINGS, sign_in_codes_an_hour: 200 });
  api.saveNotificationSettings.mockResolvedValue({ ...SETTINGS, sign_in_codes_an_hour: 50 });
  renderPage();
  const box = await screen.findByLabelText("Sign-in codes an hour");
  await userEvent.clear(box);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(screen.getByText("Type a whole number from 10 to 10000.")).toBeInTheDocument();
  expect(api.saveNotificationSettings).not.toHaveBeenCalled();

  await userEvent.type(box, "50");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByText("Saved");
  const [sent] = api.saveNotificationSettings.mock.calls[0];
  expect(sent.sign_in_codes_an_hour).toBe(50);
  expect(sent.smtp).not.toHaveProperty("codes");
});
