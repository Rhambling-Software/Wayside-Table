/**
 * ADMIN-2 · Campaigns — the list, an archived row, a campaign in the bin
 * ("In the bin, gone 3 October"), the empty state and a failed load (#872).
 *
 * The page always asks for the campaigns in the bin as well: the drawing
 * lists them in the same table, dimmed. Hand it on… is the only action, and
 * the only one the server has a route for (there is no admin restore).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminCampaigns from "./AdminCampaigns.jsx";

const api = vi.hoisted(() => ({
  fetchAdminCampaigns: vi.fn(),
  fetchAdminCampaignMembers: vi.fn(),
  reassignAdminCampaignOwner: vi.fn(),
}));
vi.mock("../../api/admin.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const CAMPAIGN = (over = {}) => ({
  id: "c1",
  name: "The Amberwake Accord",
  game_system: null,
  owner: { id: "u1", display_name: "Dana" },
  gms: [{ id: "u1", display_name: "Dana" }],
  gm_count: 1,
  member_count: 6,
  session_count: 14,
  has_guild: true,
  has_notification_channel: true,
  discord_delivery_failing: false,
  delivery_failing_since: null,
  owner_last_seen_at: "2026-09-25T09:00:00Z",
  uses_own_ai: false,
  retention_overrides: {},
  is_archived: false,
  created_at: "2026-03-01T00:00:00Z",
  deleted_at: null,
  purge_at: null,
  ...over,
});

const MEMBERS = (...ids) =>
  ids.map((id) => ({
    user_id: id,
    display_name: `Member ${id}`,
    role: "player",
    joined_at: "2026-03-01T00:00:00Z",
  }));

function renderPage() {
  render(
    <MemoryRouter>
      <AdminCampaigns />
    </MemoryRouter>,
  );
}

const row = (name) => screen.getByRole("row", { name: new RegExp(name) });

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchAdminCampaigns.mockResolvedValue([CAMPAIGN()]);
  api.fetchAdminCampaignMembers.mockResolvedValue([
    { user_id: "u1", display_name: "Dana", role: "gm", joined_at: "2026-03-01T00:00:00Z" },
    { user_id: "u2", display_name: "Ade", role: "player", joined_at: "2026-03-02T00:00:00Z" },
  ]);
  api.reassignAdminCampaignOwner.mockResolvedValue({});
});

describe("AdminCampaigns", () => {
  it("lists every campaign with its owner, GMs and counts, and asks for the binned ones too", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([
      CAMPAIGN({
        gms: [
          { id: "u1", display_name: "Dana" },
          { id: "u3", display_name: "Marcus" },
        ],
        gm_count: 2,
      }),
    ]);
    renderPage();

    await screen.findByText("The Amberwake Accord");
    expect(api.fetchAdminCampaigns).toHaveBeenCalledWith({ includeDeleted: true, limit: 101 });
    const r = row("The Amberwake Accord");
    expect(within(r).getByText("Dana, Marcus")).toBeVisible();
    expect(within(r).getByText("2 GMs")).toBeVisible();
    expect(within(r).getByText(/6 · 14/)).toBeVisible();
    expect(within(r).getByText("The instance’s")).toBeVisible();
  });

  it.each([
    [{ audio_retention_mode: "retain_days", audio_retention_days: 90 }, "Audio 90 days"],
    [{ audio_retention_mode: "retain_indefinitely" }, "Audio for good"],
    [{ audio_retention_mode: "trash_after_approval" }, "Audio moves to the trash once approved"],
    [{ transcript_retention_mode: "retain_months", transcript_retention_months: 12 }, "Transcripts 12 months"],
    [{ transcript_retention_mode: "retain_indefinitely" }, "Transcripts for good"],
    [
      { audio_retention_mode: "retain_days", audio_retention_days: 30, transcript_retention_mode: "retain_indefinitely" },
      "Audio 30 days · Transcripts for good",
    ],
  ])("says what a campaign keeps on its own, from the server's values: %j", async (overrides, words) => {
    api.fetchAdminCampaigns.mockResolvedValue([CAMPAIGN({ retention_overrides: overrides })]);
    renderPage();

    await screen.findByText("The Amberwake Accord");
    expect(within(row("The Amberwake Accord")).getByText(words)).toBeVisible();
  });

  it("scrolls inside a named, keyboard-reachable region, on a table with a width of its own", async () => {
    renderPage();
    const region = await screen.findByRole("region", { name: "Every campaign on this server" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toHaveClass("tscroll");
    expect(region.querySelector("table")).toHaveClass("atbl--wider");
  });

  it("dims an archived campaign and says so", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([CAMPAIGN({ name: "The Salt Crown", is_archived: true })]);
    renderPage();

    await screen.findByText("The Salt Crown");
    const r = row("The Salt Crown");
    expect(r).toHaveClass("is-dim");
    expect(within(r).getByText("Archived")).toBeVisible();
  });

  it("shows a campaign in the bin, dimmed, with the day it goes for good", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([
      CAMPAIGN({
        name: "Brinewatch",
        deleted_at: "2026-09-26T12:00:00Z",
        purge_at: "2026-10-03T12:00:00Z",
      }),
    ]);
    renderPage();

    await screen.findByText("Brinewatch");
    const day = new Date("2026-10-03T12:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "long" });
    const r = row("Brinewatch");
    expect(r).toHaveClass("is-dim");
    expect(within(r).getByText(`In the trash, gone ${day}`)).toBeVisible();
  });

  it("says only that it is in the bin when the server gave no date", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([
      CAMPAIGN({ name: "Brinewatch", deleted_at: "2026-09-26T12:00:00Z", purge_at: null }),
    ]);
    renderPage();

    await screen.findByText("Brinewatch");
    expect(within(row("Brinewatch")).getByText("In the trash")).toBeVisible();
  });

  it("hands a campaign in the bin on, as it does any other", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([
      CAMPAIGN({ name: "Brinewatch", deleted_at: "2026-09-26T12:00:00Z", purge_at: "2026-10-03T12:00:00Z" }),
    ]);
    const user = userEvent.setup();
    renderPage();

    await screen.findByText("Brinewatch");
    await user.click(within(row("Brinewatch")).getByRole("button", { name: "Hand it on…" }));
    await screen.findByText(/whoever you choose owns it straight away/);
    await user.click(await screen.findByRole("button", { name: "Hand it on" }));

    await waitFor(() => expect(api.reassignAdminCampaignOwner).toHaveBeenCalledWith("c1", "u2"));
    // The list is read again once it is done.
    await waitFor(() => expect(api.fetchAdminCampaigns).toHaveBeenCalledTimes(2));
  });

  it("keeps the table while it is read again, and when that fails (#1686)", async () => {
    let fail;
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The Amberwake Accord");
    expect(screen.getByRole("columnheader", { name: "Actions" })).toBeInTheDocument();
    api.fetchAdminCampaigns.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)));
    const kept = row("The Amberwake Accord");
    await user.click(within(kept).getByRole("button", { name: "Hand it on…" }));
    await user.click(await screen.findByRole("button", { name: "Hand it on" }));
    await waitFor(() => expect(api.fetchAdminCampaigns).toHaveBeenCalledTimes(2));
    expect(kept).toBeInTheDocument();
    fail(new TypeError("Failed to fetch"));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(kept).toBeInTheDocument();
  });

  const openHandOn = async (user) => {
    renderPage();
    await screen.findByText("The Amberwake Accord");
    await user.click(within(row("The Amberwake Accord")).getByRole("button", { name: "Hand it on…" }));
    return screen.findByRole("dialog", { name: "Hand The Amberwake Accord on" });
  };

  it("says the owner deleted their account, and who restores it (#1872)", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([
      CAMPAIGN({
        name: "Brinewatch",
        owner: { id: "de1e7ed0-0000-0000-0000-000000000000", display_name: "Deleted user" },
        owner_last_seen_at: null,
        deleted_at: "2026-09-26T12:00:00Z",
      }),
    ]);
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Brinewatch");
    await user.click(within(row("Brinewatch")).getByRole("button", { name: "Hand it on…" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("Its owner deleted their account.");
    expect(dialog).toHaveTextContent("can restore it from their trash");
    expect(dialog).not.toHaveTextContent("stays a member");
  });

  it("hands it to the person chosen, not the first in the list (#1683)", async () => {
    api.fetchAdminCampaignMembers.mockResolvedValue(MEMBERS("u1", "u2", "u3"));
    const user = userEvent.setup();
    const dialog = await openHandOn(user);

    await user.selectOptions(await within(dialog).findByLabelText("New owner"), "u3");
    await user.click(within(dialog).getByRole("button", { name: "Hand it on" }));
    await waitFor(() => expect(api.reassignAdminCampaignOwner).toHaveBeenCalledWith("c1", "u3"));
  });

  it("starts a second campaign with nobody picked for the first (#1683)", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([CAMPAIGN(), CAMPAIGN({ id: "c2", name: "Brinewatch" })]);
    api.fetchAdminCampaignMembers.mockImplementation(async (id) =>
      id === "c1" ? MEMBERS("u1", "u2", "u3") : MEMBERS("u1", "u8"),
    );
    const user = userEvent.setup();
    const first = await openHandOn(user);
    await user.selectOptions(await within(first).findByLabelText("New owner"), "u3");
    await user.click(within(first).getByRole("button", { name: "Cancel" }));

    await user.click(within(row("Brinewatch")).getByRole("button", { name: "Hand it on…" }));
    const second = await screen.findByRole("dialog", { name: "Hand Brinewatch on" });
    expect(await within(second).findByLabelText("New owner")).toHaveValue("u8");
    await user.click(within(second).getByRole("button", { name: "Hand it on" }));
    await waitFor(() => expect(api.reassignAdminCampaignOwner).toHaveBeenCalledWith("c2", "u8"));
  });

  it("says when its members wouldn’t load, and won’t hand it to nobody (#1680)", async () => {
    api.fetchAdminCampaignMembers.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const user = userEvent.setup();
    const dialog = await openHandOn(user);

    await within(dialog).findAllByText("Wayside Table couldn’t load its members.");
    await user.click(within(dialog).getByRole("button", { name: "Hand it on" }));
    expect(api.reassignAdminCampaignOwner).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole("button", { name: "Try again" }));
    expect(await within(dialog).findByLabelText("New owner")).toHaveValue("u2");
  });

  it("won’t hand on a campaign with nobody else in it, and says why (#1680)", async () => {
    api.fetchAdminCampaignMembers.mockResolvedValue([
      { user_id: "u1", display_name: "Dana", role: "gm", joined_at: "2026-03-01T00:00:00Z" },
    ]);
    const user = userEvent.setup();
    const dialog = await openHandOn(user);

    await within(dialog).findByText("There’s nobody else in this campaign to hand it to.");
    await user.click(within(dialog).getByRole("button", { name: "Hand it on" }));
    expect(api.reassignAdminCampaignOwner).not.toHaveBeenCalled();
  });

  it("gives the server’s own reason when it refuses (#1680)", async () => {
    api.reassignAdminCampaignOwner.mockRejectedValue(
      Object.assign(new Error("Ade already owns five campaigns."), { status: 409 }),
    );
    const user = userEvent.setup();
    const dialog = await openHandOn(user);
    await within(dialog).findByLabelText("New owner");
    await user.click(within(dialog).getByRole("button", { name: "Hand it on" }));

    expect(await within(dialog).findByText("Ade already owns five campaigns.")).toBeInTheDocument();
  });

  it("says plainly when there are no campaigns", async () => {
    api.fetchAdminCampaigns.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText("No campaigns on this server yet.")).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("says so, and tries again, when the campaigns would not load", async () => {
    api.fetchAdminCampaigns.mockRejectedValueOnce(new Error("Wayside Table couldn’t load the campaigns"));
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText("Wayside Table couldn’t load the campaigns")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The Amberwake Accord")).toBeVisible();
  });
});

it("shows the first hundred campaigns, and the rest on Show more (#1670)", async () => {
  const many = Array.from({ length: 101 }, (_, i) => CAMPAIGN({ id: `c${i}`, name: `Table ${i}` }));
  api.fetchAdminCampaigns.mockImplementation(({ limit }) => Promise.resolve(many.slice(0, limit)));
  render(<MemoryRouter><AdminCampaigns /></MemoryRouter>);
  expect(await screen.findByText("Table 99")).toBeInTheDocument();
  expect(screen.queryByText("Table 100")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(await screen.findByText("Table 100")).toBeInTheDocument();
  expect(api.fetchAdminCampaigns).toHaveBeenLastCalledWith({ includeDeleted: true, limit: 201 });
});
