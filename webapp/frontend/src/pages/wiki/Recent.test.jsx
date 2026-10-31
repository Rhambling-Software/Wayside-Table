/**
 * Recent — every page written, changed or revealed, newest first (WIKI-17,
 * lane 8 PR P2, #734).
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Recent from "./Recent.jsx";

const api = vi.hoisted(() => ({
  fetchWikiRecent: vi.fn(),
  fetchMembers: vi.fn(),
  fetchCampaigns: vi.fn(),
}));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1" }) };
});

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchMembers.mockResolvedValue([{ user_id: "u-dana", role: "gm", display_name: "Dana Whitlock" }]);
});

it("lists changes newest first, with the GM's own GM-only lines marked", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "gm" }]);
  api.fetchWikiRecent.mockResolvedValue({
    items: [
      { id: "c1", kind: "updated", lore_entry_id: "entry-1", title: "Odile Marsh", actor_id: "u-dana", created_at: "2026-09-20T00:00:00Z", is_gm_only: true },
    ],
  });

  render(
    <MemoryRouter>
      <Recent />
    </MemoryRouter>,
  );

  expect(await screen.findByRole("link", { name: "Odile Marsh" })).toHaveAttribute(
    "href",
    "/campaigns/campaign-1/wiki/entry-1",
  );
  expect(screen.getByText(/GMs only/)).toBeInTheDocument();
  // The GM gets a Deleted filter; a player does not.
  expect(screen.getByRole("button", { name: "Deleted" })).toBeInTheDocument();
});

it("hides the Deleted filter from a player", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "player" }]);
  api.fetchWikiRecent.mockResolvedValue({ items: [] });

  render(
    <MemoryRouter>
      <Recent />
    </MemoryRouter>,
  );

  await screen.findByText(/Nothing has changed yet/);
  expect(screen.queryByRole("button", { name: "Deleted" })).not.toBeInTheDocument();
});

it("re-queries the server when a filter chip is picked", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "gm" }]);
  api.fetchWikiRecent.mockResolvedValue({ items: [] });

  render(
    <MemoryRouter>
      <Recent />
    </MemoryRouter>,
  );

  await screen.findByText(/Nothing has changed yet/);
  await userEvent.click(screen.getByRole("button", { name: "Revealed" }));

  expect(api.fetchWikiRecent).toHaveBeenLastCalledWith(
    "campaign-1",
    expect.objectContaining({ filter: "revealed" }),
  );
});
