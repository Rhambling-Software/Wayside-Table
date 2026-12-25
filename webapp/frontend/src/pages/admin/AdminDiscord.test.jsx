/**
 * ADMIN-4 · Discord — where it runs, its key, and IS-394's identity check
 * (D139: no token field any more).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminDiscord from "./AdminDiscord.jsx";

const api = vi.hoisted(() => ({
  fetchBotSettings: vi.fn(),
  saveBotSettings: vi.fn(),
  pingBot: vi.fn(),
  getBotIdentity: vi.fn(),
  regenerateBotApiKey: vi.fn(),
}));
vi.mock("../../api/users.js", () => api);
vi.mock("../../api/admin.js", () => ({
  fetchFoundryWorlds: vi.fn().mockResolvedValue({ worlds: [] }),
  setFoundryWorldTrust: vi.fn(),
}));
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const SETTINGS = { bot_url: "http://bot:8081", api_key_configured: true };

function renderPage() {
  render(
    <MemoryRouter>
      <AdminDiscord />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchBotSettings.mockResolvedValue(SETTINGS);
  api.pingBot.mockResolvedValue({ reachable: true, latency_ms: 80 });
  api.getBotIdentity.mockResolvedValue({
    reachable: true,
    key_ok: true,
    discord: "ready",
    user: "QuestBoard#0420",
    guild_count: 2,
    detail: null,
  });
});

describe("AdminDiscord", () => {
  it("checks the bot on open and shows it is signed in", async () => {
    renderPage();
    expect(await screen.findByText(/Connected/)).toBeVisible();
    expect(await screen.findByText(/QuestBoard#0420/)).toBeVisible();
    expect(screen.getByText(/in 2 servers/)).toBeVisible();
    // Each answer is read out, not only drawn (#1686).
    expect(screen.getByText(/Connected/).closest("[role=status]")).not.toBeNull();
    expect(screen.getByText(/QuestBoard#0420/).closest("[role=status]")).not.toBeNull();
  });

  it("says the key does not match when the bot answers 401", async () => {
    api.getBotIdentity.mockResolvedValue({
      reachable: true,
      key_ok: false,
      discord: null,
      user: null,
      guild_count: null,
      detail: "The bot answered but does not have this server's key.",
    });
    renderPage();
    expect(await screen.findByText(/does not have this server's key/)).toBeVisible();
  });

  it("says the token was refused, separately from no token being set (#879 item 1)", async () => {
    api.getBotIdentity.mockResolvedValue({
      reachable: true,
      key_ok: true,
      discord: "disabled",
      reason: "token refused",
      user: null,
      guild_count: null,
      detail: null,
    });
    renderPage();
    expect(await screen.findByText(/Discord refused the token/)).toBeVisible();
    expect(screen.queryByText(/No Discord token set/)).not.toBeInTheDocument();
  });

  it("says no token is set when the bot was never given one", async () => {
    api.getBotIdentity.mockResolvedValue({
      reachable: true,
      key_ok: true,
      discord: "disabled",
      reason: "no token",
      user: null,
      guild_count: null,
      detail: null,
    });
    renderPage();
    expect(await screen.findByText(/No Discord token set/)).toBeVisible();
    expect(screen.queryByText(/Discord refused the token/)).not.toBeInTheDocument();
  });

  it("falls back to the generic message for an older bot with no reason", async () => {
    api.getBotIdentity.mockResolvedValue({
      reachable: true,
      key_ok: true,
      discord: "disabled",
      reason: null,
      user: null,
      guild_count: null,
      detail: null,
    });
    renderPage();
    expect(await screen.findByText(/^Not signed in to Discord\./)).toBeVisible();
  });

  it("makes a new key behind a confirm, and shows it once", async () => {
    api.regenerateBotApiKey.mockResolvedValue({ api_key: "qb_new_key_123" });
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make a new key…" }));
    expect(screen.getByText(/The bot stops working the moment you do/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Make a new key" }));

    await waitFor(() => expect(screen.getByText("qb_new_key_123")).toBeVisible());
    expect(screen.getByText(/Shown this once/)).toBeVisible();
  });

  it("saves the bot's address", async () => {
    api.saveBotSettings.mockResolvedValue(SETTINGS);
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Connected/);

    await user.clear(screen.getByLabelText("Where it runs"));
    await user.type(screen.getByLabelText("Where it runs"), "http://bot:9090");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.saveBotSettings).toHaveBeenCalledWith({ bot_url: "http://bot:9090" }));
  });
});

it("checks only an address that is saved (#1687)", async () => {
  const user = userEvent.setup();
  api.saveBotSettings.mockResolvedValue({});
  renderPage();
  const url = await screen.findByLabelText(/Where it runs/);
  await waitFor(() => expect(api.pingBot).toHaveBeenCalledTimes(1));
  await user.type(url, "/new");
  const check = () => screen.getByRole("button", { name: "Check it" });
  expect(check()).toHaveAttribute("aria-disabled", "true");
  expect(screen.getByText("Save first: this checks the saved address.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(check()).not.toHaveAttribute("aria-disabled", "true"));
  await user.click(check());
  expect(api.pingBot).toHaveBeenCalledTimes(2);
});
