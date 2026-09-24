/**
 * Tests for the wiki's front page.
 *
 * #375 — the only route to the suggestions queue was inside a `hidden md:flex`
 * rail, so a phone could not reach it; and a failed read of the queue rendered
 * identically to an empty queue.
 * #395 — a failed "Load more" replaced the whole storyline with a red string,
 * and "Full regenerate" rewrote the campaign story with no confirmation.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import WikiFront from "./WikiFront.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";

let mockUser = { id: "user-1", is_admin: false, display_name: "GM" };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1" }) };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSessions: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntriesPage: vi.fn(),
  fetchStoryline: vi.fn(),
  updateStoryline: vi.fn(),
  regenerateStoryline: vi.fn(),
  appendStorylineChapter: vi.fn(),
  fetchLoreProposals: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
}));

const GM = [{ user_id: "user-1", role: "gm", display_name: "GM" }];

/**
 * True when `el` sits inside something Tailwind hides at the default (mobile)
 * breakpoint. This is the whole of #375's complaint about this page, so it is
 * asserted rather than eyeballed.
 */
function hiddenOnMobile(el) {
  for (let node = el; node && node !== document.body; node = node.parentElement) {
    if (node.classList?.contains("hidden")) return true;
  }
  return false;
}

async function renderStoryline({
  members = GM,
  entriesPage = { items: [], total: 0 },
  storyline = { body: "Chapter 1 — The Road\n\nThey set out.", generated_at: null },
  sessions = [{ id: "s-1", status: "completed", has_summary: true }],
  proposals = [],
  relProposals = [],
  proposalsFail = false,
} = {}) {
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchMembers.mockResolvedValue(members);
  campaignsApi.fetchLoreEntriesPage.mockResolvedValue(entriesPage);
  campaignsApi.fetchStoryline.mockResolvedValue(storyline);
  sessionsApi.fetchSessions.mockResolvedValue(sessions);
  if (proposalsFail) {
    campaignsApi.fetchLoreProposals.mockRejectedValue(new Error("network down"));
    campaignsApi.fetchRelationshipProposals.mockRejectedValue(new Error("network down"));
  } else {
    campaignsApi.fetchLoreProposals.mockResolvedValue(proposals);
    campaignsApi.fetchRelationshipProposals.mockResolvedValue(relProposals);
  }

  render(
    <MemoryRouter>
      <WikiFront />
    </MemoryRouter>
  );
  await screen.findByRole("heading", { name: "Wiki" });
}


describe("WikiFront — reaching the suggestions queue (#375)", () => {
  beforeEach(() => {
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("offers a route to the queue that is not hidden on a phone", async () => {
    await renderStoryline({ proposals: [{ id: "p-1" }] });

    const links = await screen.findAllByRole("link", { name: /suggested wiki updates/i });
    const reachable = links.filter((l) => !hiddenOnMobile(l));
    expect(reachable.length).toBeGreaterThan(0);
    expect(reachable[0]).toHaveAttribute("href", "/campaigns/campaign-1/wiki/proposals");
  });

  it("counts relationship suggestions in the badge, not just entries", async () => {
    await renderStoryline({
      proposals: [{ id: "p-1" }, { id: "p-2" }],
      relProposals: [{ id: "r-1" }],
    });

    // The link renders before both suggestion counts have arrived, so wait for
    // the badge itself — re-querying the link each time, in case the render
    // that adds the count replaces the element (#604: flaked on a slow runner).
    await waitFor(() => {
      const links = screen.getAllByRole("link", { name: /suggested wiki updates/i });
      const reachable = links.find((l) => !hiddenOnMobile(l));
      expect(within(reachable).getByText("3")).toBeInTheDocument();
    });
  });

  it("says the suggestions could not be read instead of showing no badge", async () => {
    await renderStoryline({ proposalsFail: true });

    expect(
      await screen.findByText("Couldn't load suggested wiki updates.")
    ).toBeInTheDocument();
  });

  it("shows no suggestions link at all to a player", async () => {
    await renderStoryline({
      members: [{ user_id: "user-1", role: "player", display_name: "Player" }],
    });

    expect(
      screen.queryByRole("link", { name: /suggested wiki updates/i })
    ).not.toBeInTheDocument();
  });
});

describe("WikiFront — failures stay local, destruction asks first (#395)", () => {
  beforeEach(() => {
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("keeps the story on screen when 'Load more' fails", async () => {
    await renderStoryline({
      entriesPage: { items: [{ id: "entry-1", entry_type: "npc", title: "Mira" }], total: 5 },
    });

    campaignsApi.fetchLoreEntriesPage.mockRejectedValueOnce(new Error("500"));
    await userEvent.click(screen.getByRole("button", { name: /load more/i }));

    expect(await screen.findByText(/couldn't load more articles/i)).toBeInTheDocument();
    expect(screen.getByText("They set out.")).toBeInTheDocument();
  });

  it("asks before a full regenerate, and does nothing if the GM says no", async () => {
    await renderStoryline();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    await userEvent.click(screen.getByRole("button", { name: "Full regenerate" }));

    expect(confirmSpy).toHaveBeenCalled();
    expect(campaignsApi.regenerateStoryline).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it("regenerates once the GM confirms", async () => {
    campaignsApi.regenerateStoryline.mockResolvedValue({});
    await renderStoryline();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    await userEvent.click(screen.getByRole("button", { name: "Full regenerate" }));

    await waitFor(() =>
      expect(campaignsApi.regenerateStoryline).toHaveBeenCalledWith("campaign-1")
    );
    confirmSpy.mockRestore();
  });

  it("does not ask before appending a chapter, which only adds", async () => {
    campaignsApi.appendStorylineChapter.mockResolvedValue({});
    await renderStoryline();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);

    await userEvent.click(screen.getByRole("button", { name: "Append chapter" }));

    await waitFor(() => expect(campaignsApi.appendStorylineChapter).toHaveBeenCalled());
    expect(confirmSpy).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });
});

describe("WikiFront — the story's chapters (#773)", () => {
  beforeEach(() => {
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("renders the chapters as headings and prose with no literal rule line", async () => {
    await renderStoryline({
      storyline: {
        body: [
          "Chapter 1 — The Road",
          "They set out.",
          "---",
          "Chapter 2 — The Accord",
          "It was read aloud.",
        ].join("\n\n"),
        generated_at: null,
      },
    });

    expect(
      await screen.findByRole("heading", { name: "Chapter 1 — The Road" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Chapter 2 — The Accord" })).toBeInTheDocument();
    expect(screen.getByText("They set out.")).toBeInTheDocument();
    expect(screen.getByText("It was read aloud.")).toBeInTheDocument();
    expect(document.querySelector(".prose").textContent).not.toMatch(/---/);
  });
});

describe("WikiFront — search and the complete tree (#396)", () => {
  beforeEach(() => {
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("searches the whole wiki, not just the page the rail has loaded", async () => {
    await renderStoryline({
      entriesPage: { items: [{ id: "entry-1", entry_type: "npc", title: "Mira" }], total: 1 },
    });

    campaignsApi.fetchLoreEntriesPage.mockResolvedValue({
      items: [{ id: "entry-999", entry_type: "settlement", title: "Karrowmoor" }],
      total: 1,
    });
    await userEvent.type(screen.getByRole("searchbox", { name: /search the wiki/i }), "karrow");

    const hit = await screen.findByRole("link", { name: "Karrowmoor" });
    expect(hit).toHaveAttribute("href", "/campaigns/campaign-1/wiki/entry-999");
    expect(campaignsApi.fetchLoreEntriesPage).toHaveBeenLastCalledWith(
      "campaign-1",
      expect.objectContaining({ search: "karrow" }),
    );
  });

  it("says so when a search matches nothing", async () => {
    await renderStoryline({
      entriesPage: { items: [{ id: "entry-1", entry_type: "npc", title: "Mira" }], total: 1 },
    });

    campaignsApi.fetchLoreEntriesPage.mockResolvedValue({ items: [], total: 0 });
    await userEvent.type(screen.getByRole("searchbox", { name: /search the wiki/i }), "zzzz");

    expect(await screen.findByText(/no articles match/i)).toBeInTheDocument();
  });

  it("does not search on a single character", async () => {
    await renderStoryline();
    campaignsApi.fetchLoreEntriesPage.mockClear();

    await userEvent.type(screen.getByRole("searchbox", { name: /search the wiki/i }), "k");

    await new Promise((r) => setTimeout(r, 400));
    expect(campaignsApi.fetchLoreEntriesPage).not.toHaveBeenCalled();
  });

  it("shows every article past the backend's 200-entry page", async () => {
    // 30s, not the 15s default: this renders 250 entries and drives a real
    // userEvent click, and the CI runner is roughly 4x slower than a dev
    // machine (#684). It timed out under contention on a docs-only PR, which
    // is a flake rather than a signal. Same override WikiDraftReview uses.
    const page = (start, count) =>
      Array.from({ length: count }, (_, i) => ({
        id: `entry-${start + i}`,
        entry_type: "npc",
        title: `NPC ${String(start + i).padStart(3, "0")}`,
      }));

    await renderStoryline({ entriesPage: { items: page(0, 200), total: 250 } });
    expect(screen.queryByRole("link", { name: "NPC 230" })).not.toBeInTheDocument();

    campaignsApi.fetchLoreEntriesPage.mockResolvedValueOnce({ items: page(200, 50), total: 250 });
    await userEvent.click(screen.getByRole("button", { name: "Load more (200 of 250)" }));

    expect(await screen.findByRole("link", { name: "NPC 230" })).toBeInTheDocument();
    expect(campaignsApi.fetchLoreEntriesPage).toHaveBeenLastCalledWith(
      "campaign-1",
      expect.objectContaining({ offset: 200 }),
    );
  }, 30000);
});
