/**
 * ADMIN-3 · Email — the inline test on typed values (A10, D147), answering
 * `{sent, error}` rather than queuing.
 */

import { render, screen, waitFor } from "@testing-library/react";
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
  },
};

function renderPage() {
  render(
    <MemoryRouter>
      <AdminEmail />
    </MemoryRouter>,
  );
}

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

  it("saves what was changed", async () => {
    api.saveNotificationSettings.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    renderPage();
    await screen.findByDisplayValue("smtp.fastmail.example");

    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    expect(api.saveNotificationSettings).toHaveBeenCalledWith(
      expect.objectContaining({ smtp: expect.objectContaining({ host: "smtp.fastmail.example" }) }),
    );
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
});
