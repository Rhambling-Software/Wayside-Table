/**
 * Home, mounted the way the app mounts it: the real route table under a memory
 * router, with the server stubbed and the other pages out of the way. The page
 * lives inside the frame — the Contents, the bell, the footer — and half of
 * what it promises is about what is *absent*, which is only true if the whole
 * document is there to be absent from.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { ThemeProvider } from "../hooks/useTheme.jsx";
import { routes } from "../App.jsx";

const api = vi.hoisted(() => ({
  fetchHome: vi.fn(),
  fetchAttention: vi.fn(),
  fetchStarWish: vi.fn(),
  sendStarWish: vi.fn(),
  dismissStarWish: vi.fn(),
  dismissArchiveSuggestion: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchCampaignLive: vi.fn(),
  joinCampaign: vi.fn(),
  restoreCampaign: vi.fn(),
  undeleteCampaign: vi.fn(),
  createCampaign: vi.fn(),
  importCampaign: vi.fn(),
  fetchMeta: vi.fn(),
  searchCampaign: vi.fn(),
  fetchNotifications: vi.fn(),
  fetchUnreadCount: vi.fn(),
  markRead: vi.fn(),
  markAllRead: vi.fn(),
  fetchGameSystems: vi.fn(),
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({
    user: { id: "u1", display_name: "Dana", effective_display_name: "Dana" },
    loading: false,
    setUser: () => {},
    refreshUser: () => {},
  }),
}));
vi.mock("../components/AuthGuard.jsx", () => ({ default: ({ children }) => children }));

/* A session's time is the reader's own (D17), so this file has to know where
   the reader is. London, and the fiction's table is in Chicago, so the two are
   never accidentally the same answer. */
process.env.TZ = "Europe/London";

vi.mock("../api/users.js", () => ({
  fetchHome: api.fetchHome,
  fetchAttention: api.fetchAttention,
}));
vi.mock("../api/feedback.js", () => ({
  fetchStarWish: api.fetchStarWish,
  sendStarWish: api.sendStarWish,
  dismissStarWish: api.dismissStarWish,
}));
vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  fetchCampaignLive: api.fetchCampaignLive,
  joinCampaign: api.joinCampaign,
  restoreCampaign: api.restoreCampaign,
  undeleteCampaign: api.undeleteCampaign,
  createCampaign: api.createCampaign,
  dismissArchiveSuggestion: api.dismissArchiveSuggestion,
  importCampaign: api.importCampaign,
}));
vi.mock("../api/gameSystems.js", () => ({ fetchGameSystems: api.fetchGameSystems }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));
vi.mock("../api/search.js", () => ({ searchCampaign: api.searchCampaign }));
vi.mock("../api/notifications.js", () => ({
  fetchNotifications: api.fetchNotifications,
  fetchUnreadCount: api.fetchUnreadCount,
  markRead: api.markRead,
  markAllRead: api.markAllRead,
}));

const page = (name) => ({ default: () => <div>{name}</div> });
vi.mock("./session/SessionPage.jsx", () => page("Session page"));

const EMPTY = { campaigns: [], archived: [], bin: [] };

const AMBERWAKE = {
  id: "c1",
  name: "The Amberwake Accord",
  game_system: "Pathfinder 2e",
  rules_linked: true,
  member_count: 5,
  my_role: "gm",
  is_one_shot: false,
  created_at: "2026-01-04T12:00:00Z",
  this_week: {
    session_id: "s14",
    number: 14,
    title: "The Amberwake Council",
    status: "confirmed",
    confirmed_time: new Date(Date.now() + 4 * 86400_000 + 3600_000).toISOString(),
    timezone: "America/Chicago",
    live: false,
    vote: null,
  },
  last_time: {
    session_id: "s13",
    number: 13,
    title: "The Drowned Halls",
    recap_line: "The party reached the Amberwake gate before dusk.",
  },
};

function renderAt(path = "/dashboard") {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <ThemeProvider>
      <RouterProvider router={router} />
    </ThemeProvider>,
  );
  return router;
}

/** The page, as against the chrome around it. */
const doc = () => document.querySelector(".qb-home");

/** The campaign cards, once the one read has answered. */
const findCards = () =>
  waitFor(() => {
    const cards = document.querySelectorAll(".camp");
    expect(cards.length).toBeGreaterThan(0);
    return cards;
  });
const findCard = async () => (await findCards())[0];

/*
 * Load the page's module once, before any test waits on it. `App.jsx` imports
 * Home lazily, so the first test to render the route used to pay the cold
 * import inside its own five-second wait. On a loaded CI runner that was not
 * always enough: the route was still showing its "Loading…" fallback when
 * the wait ran out, and whichever test ran first failed (#793's run #10457).
 * Warming it here moves that cost out of every assertion's wait.
 */
beforeAll(async () => {
  await import("./Home.jsx");
});

beforeEach(() => {
  api.fetchHome.mockResolvedValue(EMPTY);
  api.fetchAttention.mockResolvedValue({ items: [] });
  api.fetchStarWish.mockResolvedValue({ prompt: null });
  api.fetchCampaigns.mockResolvedValue([]);
  api.fetchCampaignLive.mockResolvedValue({ session: null, recording: { state: "none" } });
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
  api.fetchUnreadCount.mockResolvedValue({ unread: 0 });
  api.fetchNotifications.mockResolvedValue({ items: [], unread: 0 });
  api.searchCampaign.mockResolvedValue({ items: [], total: 0 });
  api.fetchGameSystems.mockResolvedValue([]);
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── Needs you ────────────────────────────────────────────────────────────── */

describe("Home · Needs you", () => {
  it("is not there at all when nothing is waiting (SH-040)", async () => {
    renderAt();
    await screen.findByRole("heading", { name: "Your campaigns" });
    expect(screen.queryByRole("heading", { name: "Needs you", level: 1 })).toBeNull();
    // The page still has a level-one heading; it is simply not drawn.
    expect(within(doc()).getByRole("heading", { level: 1 })).toHaveTextContent("Home");
  });

  it("asks whether to archive a one-shot that was played, and lets it be put off", async () => {
    api.dismissArchiveSuggestion.mockResolvedValue(null);
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "archive_one_shot",
          campaign_id: "c5",
          campaign_name: "The Salt Chapel",
          title: "The Salt Chapel",
          href: "/campaigns/c5/settings/archive",
        },
      ],
    });
    renderAt();
    expect(await screen.findByText("The Salt Chapel was a one-shot. Archive it?")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Archive one-shot" })).toHaveAttribute("href", "/campaigns/c5/settings/archive");
    await userEvent.click(screen.getByRole("button", { name: "Don’t archive it" }));
    expect(api.dismissArchiveSuggestion).toHaveBeenCalledWith("c5");
    await waitFor(() => expect(screen.queryByText(/was a one-shot/)).toBeNull());
  });

  it("says so when putting it off didn't get through (#1764)", async () => {
    api.dismissArchiveSuggestion.mockRejectedValue(new Error("network down"));
    api.fetchAttention.mockResolvedValue({
      items: [{ kind: "archive_one_shot", campaign_id: "c5", campaign_name: "The Salt Chapel", title: "The Salt Chapel", href: "/x" }],
    });
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Don’t archive it" }));
    expect(await screen.findByText("Wayside Table couldn’t save that. Try again.")).toBeInTheDocument();
    expect(screen.getByText(/was a one-shot/)).toBeInTheDocument();
  });

  it("shows the offer of the server, which belongs to no campaign (#1759)", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [{ kind: "server_owner_offer", title: "This server", href: "/admin", when: "2026-09-22T01:00:00Z" }],
    });
    renderAt();
    expect(await screen.findByText("You’ve been offered this server")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Answer the offer/ })).toHaveAttribute("href", "/admin");
  });

  it("lists what is waiting, each row with its own action", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "rsvp",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          session_id: "s14",
          session_number: 14,
          title: "The Amberwake Council",
          href: "/sessions/s14",
          when: "2026-09-22T01:00:00Z",
        },
        {
          kind: "wiki_suggestions",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          title: "The Amberwake Accord",
          href: "/campaigns/c1/wiki/proposals",
          count: 3,
        },
      ],
    });
    renderAt();

    expect(await screen.findByRole("heading", { name: "Needs you", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("Are you in?")).toBeInTheDocument();
    // The session by its number, then its campaign (D86): the drawing's
    // "Session 14 · The Amberwake Accord". The title is the session page's.
    const ask = screen.getByText("Are you in?").closest("li");
    expect(ask).toHaveTextContent("Session 14 · The Amberwake Accord");
    expect(ask).not.toHaveTextContent("The Amberwake Council");
    expect(screen.getByText("3 wiki suggestions")).toBeInTheDocument();
    const answer = screen.getByRole("link", { name: "Say if you’re in" });
    expect(answer).toHaveAttribute("href", "/sessions/s14");
    expect(answer).toHaveClass("btn--primary");
    expect(screen.getByRole("link", { name: "Review suggestions" })).toHaveAttribute(
      "href",
      "/campaigns/c1/wiki/proposals",
    );
  });

  it("renders a Needs you row's time in the reader's own zone, with its abbreviation (D17)", async () => {
    // 2026-04-21T20:00:00Z is 3:00 PM CDT where the table is and 9:00 PM BST
    // where this reader is. D17 says the reader's, always carrying the
    // abbreviation — it is what tells a traveller their device has moved.
    // This assertion used to be the other way round (#727, then #762); the
    // campaign's zone is still on the payload, to be reconciled to on This
    // week, and is deliberately not drawn here.
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "rsvp",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          session_id: "s14",
          title: "Session 14",
          href: "/sessions/s14",
          when: "2026-04-21T20:00:00Z",
          timezone: "America/Chicago",
        },
      ],
    });
    renderAt();

    const row = (await screen.findByText("Are you in?")).closest("li");
    expect(row).toHaveTextContent(/9:00\s?PM/);
    expect(row).not.toHaveTextContent(/CDT/);
    // A marker for the zone, always — that is the whole reason D17 keeps it.
    // Whether it reads "BST" or "GMT+1" is the reader's locale data's
    // business: CLDR names British Summer Time under en-GB and not en-US.
    expect(row).toHaveTextContent(/BST|GMT\+1/);
  });

  it("says when a session being played started, on the reader's clock", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "in_progress",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          session_id: "s14",
          title: "Session 14",
          href: "/campaigns/c1",
          when: "2026-04-21T20:00:00Z",
          timezone: "America/Chicago",
        },
      ],
    });
    renderAt();

    const row = (await screen.findByText("Being played now")).closest("li");
    expect(row).toHaveTextContent(/started 9:00\s?PM (BST|GMT\+1)/);
  });

  it("still renders a Needs you row when its campaign has no zone set", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "rsvp",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          session_id: "s14",
          title: "Session 14",
          href: "/sessions/s14",
          when: "2026-04-21T20:00:00Z",
          timezone: null,
        },
      ],
    });
    renderAt();

    expect(await screen.findByText("Are you in?")).toBeInTheDocument();
  });

  it("lists Discussions' rows: questions for you and the party, and the GM's rumours (IS-152)", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "question_for_you",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          title: "Did Bastian and Nix know each other before Lowmoor?",
          href: "/campaigns/c1/discussions/t1",
          when: "2026-09-23T18:00:00Z",
        },
        {
          kind: "question_for_party",
          campaign_id: "c1",
          campaign_name: "The Amberwake Accord",
          title: "Starting at level 5 on Monday?",
          href: "/campaigns/c1/discussions/t2",
          when: "2026-09-24T18:00:00Z",
        },
        {
          kind: "rumours_to_decide",
          campaign_id: "c2",
          campaign_name: "Hollow & Ash",
          title: "Hollow & Ash",
          href: "/campaigns/c2/discussions?kind=rumour&state=open",
          count: 2,
        },
        {
          kind: "questions_waiting",
          campaign_id: "c2",
          campaign_name: "Hollow & Ash",
          title: "Hollow & Ash",
          href: "/campaigns/c2/discussions?kind=question&state=open",
          count: 1,
        },
      ],
    });
    renderAt();

    const mine = (await screen.findByText("A question for you")).closest("li");
    expect(mine).toHaveTextContent("Did Bastian and Nix know each other before Lowmoor? · The Amberwake Accord");
    expect(within(mine).getByRole("link", { name: "Answer question" })).toHaveAttribute("href", "/campaigns/c1/discussions/t1");
    expect(screen.getByText("A question for the party")).toBeInTheDocument();
    const rumours = screen.getByText("2 rumors to decide on").closest("li");
    expect(within(rumours).getByRole("link", { name: "Decide on rumors" })).toHaveAttribute(
      "href",
      "/campaigns/c2/discussions?kind=rumour&state=open",
    );
    expect(screen.getByText("1 question waiting")).toBeInTheDocument();
  });

  it("drops a kind it does not know rather than drawing it wrong (SH-048)", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [
        { kind: "something_new", campaign_id: "c1", campaign_name: "X", title: "X", href: "/x" },
      ],
    });
    renderAt();
    await screen.findByRole("heading", { name: "Your campaigns" });
    expect(screen.queryByRole("heading", { name: "Needs you", level: 1 })).toBeNull();
  });

  it("puts a session being played at the top, and points it at the table", async () => {
    api.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "rsvp",
          campaign_id: "c1",
          campaign_name: "A",
          session_id: "s2",
          title: "Session 2",
          href: "/sessions/s2",
          when: "2026-09-22T01:00:00Z",
        },
        {
          kind: "in_progress",
          campaign_id: "c1",
          campaign_name: "A",
          session_id: "s1",
          title: "Session 1",
          href: "/sessions/s1",
          when: "2026-09-21T01:00:00Z",
        },
      ],
    });
    renderAt();

    const rows = await waitFor(() => {
      const found = document.querySelectorAll(".list > li");
      expect(found).toHaveLength(2);
      return found;
    });
    expect(rows[0]).toHaveTextContent("Being played now");
    expect(within(rows[0]).getByRole("link", { name: "Join the table" })).toHaveAttribute(
      "href",
      "/sessions/s1/table",
    );
  });

  it("says so when it cannot be loaded, and the campaigns carry on (SH-049)", async () => {
    api.fetchAttention.mockRejectedValue(new Error("nope"));
    api.fetchHome.mockResolvedValue({ ...EMPTY, campaigns: [AMBERWAKE] });
    renderAt();

    expect(await screen.findByText("Wayside Table couldn’t load what needs you")).toBeInTheDocument();
    expect(screen.getByText("Your campaigns are below.")).toBeInTheDocument();
    expect(
      within(doc()).getByRole("heading", { name: "The Amberwake Accord" }),
    ).toBeInTheDocument();
  });
});

/* ── The campaigns ────────────────────────────────────────────────────────── */

describe("Home · your campaigns", () => {
  it("draws a card with this week, last time and the recap's first line", async () => {
    api.fetchHome.mockResolvedValue({ ...EMPTY, campaigns: [AMBERWAKE] });
    renderAt();

    const card = await findCard();
    expect(within(card).getByRole("heading", { name: /The Amberwake Accord/ })).toBeInTheDocument();
    expect(within(card).getByText("Rules linked")).toBeInTheDocument();
    expect(card).toHaveTextContent("5 members · you run it");
    expect(within(card).getByText("This week")).toBeInTheDocument();
    expect(within(card).getByText(/in 4 days/)).toBeInTheDocument();
    // D86: This week leads with the number; Last time names both.
    expect(card).toHaveTextContent(/This week\s*Session 14 · /);
    expect(within(card).getByText("Session 13, “The Drowned Halls”")).toBeInTheDocument();
    expect(
      within(card).getByText("The party reached the Amberwake gate before dusk."),
    ).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Read the last recap" })).toHaveAttribute(
      "href",
      "/sessions/s13",
    );
  });

  it("says a fresh campaign has nothing yet, and offers the two next things (SH-054)", async () => {
    api.fetchHome.mockResolvedValue({
      ...EMPTY,
      campaigns: [
        {
          id: "c9",
          name: "Tidewater Nights",
          game_system: "Mothership",
          rules_linked: false,
          member_count: 1,
          my_role: "gm",
          is_one_shot: false,
          created_at: new Date().toISOString(),
          this_week: null,
          last_time: null,
        },
      ],
    });
    renderAt();

    const card = await findCard();
    expect(within(card).getByText("New")).toBeInTheDocument();
    expect(card).toHaveTextContent("1 member · you run it");
    expect(within(card).getByText("Nothing scheduled yet")).toBeInTheDocument();
    expect(within(card).queryByText("Last time")).toBeNull();
    // Each straight to the page that does it (B12), not to the campaign's
    // front door with the step somewhere behind it.
    expect(within(card).getByRole("link", { name: "Schedule the first session" })).toHaveAttribute(
      "href",
      "/campaigns/c9/sessions/new",
    );
    expect(within(card).getByRole("link", { name: "Invite players" })).toHaveAttribute(
      "href",
      "/campaigns/c9/settings/invites",
    );
  });

  // Both of those pages are the GM's, so a player in a campaign nobody has
  // scheduled yet is offered the campaign itself rather than two stops.
  it("offers a player in a fresh campaign the way in, not the GM's next steps", async () => {
    api.fetchHome.mockResolvedValue({
      ...EMPTY,
      campaigns: [
        {
          id: "c9",
          name: "Tidewater Nights",
          game_system: "Mothership",
          rules_linked: false,
          member_count: 2,
          my_role: "player",
          is_one_shot: false,
          created_at: new Date().toISOString(),
          this_week: null,
          last_time: null,
        },
      ],
    });
    renderAt();

    const card = await findCard();
    expect(within(card).getByText("Nothing scheduled yet")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Open campaign" })).toHaveAttribute("href", "/campaigns/c9");
    expect(within(card).queryByRole("link", { name: "Schedule the first session" })).toBeNull();
    expect(within(card).queryByRole("link", { name: "Invite players" })).toBeNull();
  });

  it("says a session is being played instead of counting down to one", async () => {
    api.fetchHome.mockResolvedValue({
      ...EMPTY,
      campaigns: [
        {
          ...AMBERWAKE,
          this_week: {
            session_id: "s14",
            number: 14,
            title: "The Amberwake Council",
            status: "in_progress",
            confirmed_time: null,
            timezone: null,
            live: true,
            vote: null,
          },
        },
      ],
    });
    renderAt();

    const card = await findCard();
    expect(within(card).getByText("being played now")).toBeInTheDocument();
    expect(card).toHaveTextContent("Session 14 · being played now");
    expect(within(card).getByRole("link", { name: "Join the table" })).toHaveAttribute(
      "href",
      "/sessions/s14/table",
    );
  });

  it("does not offer a recap there is none of", async () => {
    // A session played yesterday whose summary has not landed: the card names
    // it, says the recap is not there yet, and does not offer a button that
    // opens a page with nothing on it (D36).
    api.fetchHome.mockResolvedValue({
      ...EMPTY,
      campaigns: [
        {
          ...AMBERWAKE,
          last_time: { session_id: "s13", number: 13, title: "The Drowned Halls", recap_line: null },
        },
      ],
    });
    renderAt();

    const card = await findCard();
    expect(within(card).getByText("Session 13, “The Drowned Halls”")).toBeInTheDocument();
    expect(within(card).getByText("· no recap yet")).toBeInTheDocument();
    expect(within(card).queryByRole("link", { name: "Read the last recap" })).toBeNull();
  });

  it("offers Vote where a vote is open", async () => {
    api.fetchHome.mockResolvedValue({
      ...EMPTY,
      campaigns: [
        {
          ...AMBERWAKE,
          last_time: null,
          this_week: {
            session_id: "s9",
            number: 9,
            title: "A Civil Matter",
            status: "proposed",
            confirmed_time: null,
            timezone: null,
            live: false,
            vote: { options: 4, closes_at: null },
          },
        },
      ],
    });
    renderAt();

    const card = await findCard();
    expect(within(card).getByText("Session 9 · voting on a time, 4 options")).toBeInTheDocument();
    expect(within(card).getByText("No recap yet")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Vote" })).toHaveAttribute("href", "/sessions/s9");
  });

  it("offers the two ways in when there is nothing anywhere", async () => {
    renderAt();

    expect(
      await screen.findByText(/You aren’t in a campaign yet/),
    ).toBeInTheDocument();
    expect(within(doc()).getByRole("link", { name: /Start a campaign/ })).toHaveAttribute(
      "href",
      "/campaigns/new",
    );
    expect(within(doc()).getAllByRole("button", { name: "Join a campaign" })).toHaveLength(1);
  });

  it("says so, with a way to try again, when they will not load (SH-062)", async () => {
    api.fetchHome.mockRejectedValueOnce(new Error("nope"));
    renderAt();

    expect(await screen.findByText("Wayside Table couldn’t load your campaigns")).toBeInTheDocument();
    expect(screen.getByText("Nothing has changed in them.")).toBeInTheDocument();

    api.fetchHome.mockResolvedValue({ ...EMPTY, campaigns: [AMBERWAKE] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await within(doc()).findByRole("heading", { name: /The Amberwake Accord/ }),
    ).toBeInTheDocument();
  });

  it("says where the campaigns went when they are all put away (SH-066)", async () => {
    api.fetchHome.mockResolvedValue({
      ...EMPTY,
      archived: [
        {
          id: "a1",
          name: "Summer one-shot",
          game_system: "Pathfinder 2e",
          member_count: 4,
          my_role: "gm",
          archived_at: "2026-06-01T00:00:00Z",
          can_unarchive: true,
        },
      ],
    });
    renderAt();

    expect(
      await screen.findByText("No active campaigns. Archived ones and the trash are below."),
    ).toBeInTheDocument();
    // The fold holds all there is, so it is open.
    expect(document.querySelector("details.fold")).toHaveAttribute("open");
  });
});

/* ── Joining (HOME-3) ─────────────────────────────────────────────────────── */

describe("Home · joining a campaign", () => {
  beforeEach(() => {
    // With a campaign already there the head's buttons are the ones on screen,
    // which is where Join actually lives (SH-052).
    api.fetchHome.mockResolvedValue({ ...EMPTY, campaigns: [AMBERWAKE] });
  });

  async function openJoin() {
    renderAt();
    // Wait for the one read to answer before clicking: a button pressed while
    // the section is still re-rendering is a button nobody hears.
    await findCard();
    await userEvent.click(within(doc()).getByRole("button", { name: "Join a campaign" }));
    return screen.getByLabelText("Invite link or code");
  }

  it("takes a pasted link as readily as a code, and re-fetches on joining (SH-056)", async () => {
    api.joinCampaign.mockResolvedValue({
      outcome: "joined",
      campaign_id: "c2",
      campaign_name: "Hollow & Ash",
    });
    const field = await openJoin();
    await userEvent.type(field, "https://qb.example/join/HX7-KQ2");
    await userEvent.click(screen.getByRole("button", { name: "Join the campaign" }));

    expect(api.joinCampaign).toHaveBeenCalledWith("HX7-KQ2");
    expect(await screen.findByText("You’re in Hollow & Ash")).toBeInTheDocument();
    expect(screen.getByText("It’s in your campaigns.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/campaigns/c2");
    expect(api.fetchHome).toHaveBeenCalledTimes(2);
  });

  it.each([
    [400, "That link is no longer valid"],
    [429, "Wayside Table couldn’t use that link"],
    [undefined, "Wayside Table couldn’t use that link"],
  ])("calls a link dead only when the server refused it (%s, #1764)", async (status, title) => {
    api.joinCampaign.mockRejectedValue(Object.assign(new Error("Too many tries."), { status }));
    const field = await openJoin();
    await userEvent.type(field, "HX7-KQ2");
    await userEvent.click(screen.getByRole("button", { name: "Join the campaign" }));
    expect(await screen.findByText(title)).toBeInTheDocument();
  });

  it("adds no card when the GM has still to approve it (SH-057)", async () => {
    api.joinCampaign.mockResolvedValue({
      outcome: "requested",
      campaign_id: "c3",
      campaign_name: "Tidewater Nights",
    });
    const field = await openJoin();
    await userEvent.type(field, "HX7-KQ2");
    await userEvent.click(screen.getByRole("button", { name: "Join the campaign" }));

    expect(await screen.findByText("You asked to join Tidewater Nights")).toBeInTheDocument();
    expect(
      screen.getByText("It appears here once its GM approves."),
    ).toBeInTheDocument();
    // No card is added, and nothing is re-fetched: you are not in it yet.
    expect(document.querySelectorAll(".camp")).toHaveLength(1);
    expect(api.fetchHome).toHaveBeenCalledTimes(1);
  });

  it("says so by name when you are already in it (SH-058)", async () => {
    api.joinCampaign.mockResolvedValue({
      outcome: "already_member",
      campaign_id: "c2",
      campaign_name: "Hollow & Ash",
    });
    const field = await openJoin();
    await userEvent.type(field, "HX7-KQ2");
    await userEvent.click(screen.getByRole("button", { name: "Join the campaign" }));

    expect(await screen.findByText("You’re already in Hollow & Ash")).toBeInTheDocument();
    expect(screen.getByText("Nothing has changed.")).toBeInTheDocument();
  });

  it("gives one answer for every dead invite, with a way to try again", async () => {
    api.joinCampaign.mockRejectedValue(Object.assign(new Error("This invite link is no longer valid."), { status: 400 }));
    const field = await openJoin();
    await userEvent.type(field, "HX7-KQ2");
    await userEvent.click(screen.getByRole("button", { name: "Join the campaign" }));

    expect(await screen.findByText("That link is no longer valid")).toBeInTheDocument();
    expect(screen.getByText("Ask the GM for a new link.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("will not send an empty box, and says why", async () => {
    await openJoin();
    expect(screen.getByText("Paste the link or code first.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Join the campaign" }));
    expect(api.joinCampaign).not.toHaveBeenCalled();
  });
});

/* ── Put away (HOME-4) ────────────────────────────────────────────────────── */

const ARCHIVED = {
  id: "a1",
  name: "Summer one-shot",
  game_system: "Pathfinder 2e",
  member_count: 4,
  my_role: "gm",
  archived_at: "2026-06-01T00:00:00Z",
  can_unarchive: true,
};

const BINNED = {
  id: "b1",
  name: "The Lantern Road",
  deleted_at: new Date(Date.now() - 2 * 86400_000).toISOString(),
  // The half hour is what keeps the countdown assertion below honest rather
  // than lucky. `purge_at` is fixed when this module loads; the page reads the
  // clock *floored to the minute* (`useMinute`), and `gap()` floors again to
  // whole hours. So an exact `+5d3h` reads "5 days, 3 hours" only while the
  // render happens in the same minute this line ran — the moment the suite
  // crosses a minute boundary on its way to this test, the gap becomes
  // 5d 2h 59m and the text becomes "5 days, 2 hours". That is a real failure
  // on a green tree, and it happened (#728's run 10209, on a backend-only PR).
  // A 30-minute cushion makes the floored hour the same answer for any drift
  // this suite could plausibly have, without loosening what is asserted.
  purge_at: new Date(
    Date.now() + 5 * 86400_000 + 3 * 3600_000 + 30 * 60_000,
  ).toISOString(),
  can_restore: true,
  owner_name: "Dana",
};

describe("Home · the campaigns put away", () => {
  it("is absent when there are none (IS-367)", async () => {
    api.fetchHome.mockResolvedValue({ ...EMPTY, campaigns: [AMBERWAKE] });
    renderAt();
    await waitFor(() => expect(document.querySelector(".camp")).toBeInTheDocument());
    expect(document.querySelector("details.fold")).toBeNull();
  });

  it("counts what is in it, in words", async () => {
    api.fetchHome.mockResolvedValue({
      campaigns: [AMBERWAKE],
      archived: [ARCHIVED],
      bin: [BINNED],
    });
    renderAt();

    expect(await screen.findByText("1 archived · 1 in the trash")).toBeInTheDocument();
    // Closed, because there are campaigns on the go.
    expect(document.querySelector("details.fold")).not.toHaveAttribute("open");
  });

  it("says only what is there: no bin, no bin heading (SH-068)", async () => {
    api.fetchHome.mockResolvedValue({ campaigns: [AMBERWAKE], archived: [ARCHIVED], bin: [] });
    renderAt();

    expect(await screen.findByText("1 archived")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "In the trash" })).toBeNull();
  });

  it("counts down to the clear-out, and says when it has lapsed (SH-069)", async () => {
    api.fetchHome.mockResolvedValue({
      campaigns: [AMBERWAKE],
      archived: [],
      bin: [BINNED, { ...BINNED, id: "b2", name: "Old test campaign", purge_at: null }],
    });
    renderAt();

    expect(await screen.findByText(/deleted permanently in 5 days, 3 hours/)).toBeInTheDocument();
    expect(screen.getByText(/deleted permanently at the next cleanup/)).toBeInTheDocument();
  });

  it("restores from the bin and re-fetches the list (SH-070)", async () => {
    api.fetchHome.mockResolvedValue({ campaigns: [AMBERWAKE], archived: [], bin: [BINNED] });
    api.undeleteCampaign.mockResolvedValue({ id: "b1" });
    renderAt();

    await userEvent.click(await screen.findByRole("button", { name: /Restore/ }));
    await waitFor(() => expect(api.undeleteCampaign).toHaveBeenCalledWith("b1"));
    await waitFor(() => expect(api.fetchHome).toHaveBeenCalledTimes(2));
  });

  it("names who can restore it when it is not you", async () => {
    api.fetchHome.mockResolvedValue({
      campaigns: [AMBERWAKE],
      archived: [],
      bin: [{ ...BINNED, can_restore: false, owner_name: "Tomás" }],
    });
    renderAt();

    expect(
      await screen.findByText("Only Tomás, the owner, can restore it"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Restore/ })).toBeNull();
  });

  it("offers Un-archive only to whoever can (D36)", async () => {
    api.fetchHome.mockResolvedValue({
      campaigns: [AMBERWAKE],
      archived: [{ ...ARCHIVED, can_unarchive: false }],
      bin: [],
    });
    renderAt();

    expect(await screen.findByRole("heading", { name: "Archived" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Un-archive" })).toBeNull();
  });

  it("says so if the work did not land, without losing anything (SH-071)", async () => {
    api.fetchHome.mockResolvedValue({ campaigns: [AMBERWAKE], archived: [], bin: [BINNED] });
    api.undeleteCampaign.mockRejectedValue(new Error("nope"));
    renderAt();

    await userEvent.click(await screen.findByRole("button", { name: /Restore/ }));
    expect(await screen.findByText("Wayside Table couldn’t restore the campaign")).toBeInTheDocument();
    expect(screen.getByText("Nothing in it has been lost.")).toBeInTheDocument();
  });

  it("names un-archiving when that is what did not land (#1761)", async () => {
    api.fetchHome.mockResolvedValue({ campaigns: [AMBERWAKE], archived: [ARCHIVED], bin: [] });
    api.restoreCampaign.mockRejectedValue(new Error("nope"));
    renderAt();

    await userEvent.click(await screen.findByRole("button", { name: /Un-archive/ }));
    expect(await screen.findByText("Wayside Table couldn’t un-archive the campaign")).toBeInTheDocument();
  });

  it("keeps the page while it reads again, and moves on to the campaign brought back (#1761)", async () => {
    let answer;
    api.fetchHome.mockResolvedValueOnce({ campaigns: [AMBERWAKE], archived: [], bin: [BINNED] });
    api.fetchHome.mockImplementationOnce(() => new Promise((ok) => (answer = ok)));
    api.undeleteCampaign.mockResolvedValue({ id: "b1" });
    renderAt();

    await userEvent.click(await screen.findByRole("button", { name: /Restore/ }));
    await waitFor(() => expect(api.fetchHome).toHaveBeenCalledTimes(2));
    expect(screen.getAllByText(AMBERWAKE.name).length).toBeGreaterThan(0);

    await act(async () => answer({ campaigns: [AMBERWAKE, { ...AMBERWAKE, id: "b1", name: BINNED.name }], archived: [], bin: [] }));
    await waitFor(() => expect(document.activeElement).toHaveAccessibleName(BINNED.name));
  });

  it("keeps the campaigns when the second read fails (#1761)", async () => {
    api.fetchHome.mockResolvedValueOnce({ campaigns: [AMBERWAKE], archived: [], bin: [BINNED] });
    api.fetchHome.mockRejectedValueOnce(new Error("no"));
    api.undeleteCampaign.mockResolvedValue({ id: "b1" });
    renderAt();

    await userEvent.click(await screen.findByRole("button", { name: /Restore/ }));
    await waitFor(() => expect(api.fetchHome).toHaveBeenCalledTimes(2));
    await act(async () => {});
    expect(screen.getAllByText(AMBERWAKE.name).length).toBeGreaterThan(0);
  });
});

/* ── 1 star, 1 wish (IS-213) ──────────────────────────────────────────── */

const PROMPT = {
  prompt: {
    session_id: "s13",
    session_title: "Session 13",
    campaign_id: "c1",
    campaign_name: "The Amberwake Accord",
    gm_name: "Dana",
    completed_at: "2026-09-21T02:00:00Z",
  },
};

describe("Home · one star, one wish", () => {
  it("is not there when there is nothing to ask", async () => {
    renderAt();
    await screen.findByRole("heading", { name: "Your campaigns" });
    expect(screen.queryByText(/one star, one wish/)).toBeNull();
  });

  it("asks, then says where it goes and that it is unsigned", async () => {
    api.fetchStarWish.mockResolvedValue(PROMPT);
    api.sendStarWish.mockResolvedValue({ ok: true });
    renderAt();

    expect(
      await screen.findByText("Session 13, last night: 1 star, 1 wish?"),
    ).toBeInTheDocument();
    expect(screen.getByText("Optional.")).toBeInTheDocument();
    // Nothing written yet, so Send says what it is waiting for.
    expect(screen.getByText("Write a star or a wish first.")).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("A star: what shone"), "The gate.");
    await userEvent.click(screen.getByRole("button", { name: "Send star and wish" }));

    await waitFor(() =>
      expect(api.sendStarWish).toHaveBeenCalledWith("s13", {
        star: "The gate.",
        wish: "",
        signed: false,
      }),
    );
    expect(await screen.findByText("Thank you")).toBeInTheDocument();
    expect(screen.getByText(/unnamed unless you signed/)).toBeInTheDocument();
  });

  it("signs it only when asked to", async () => {
    api.fetchStarWish.mockResolvedValue(PROMPT);
    api.sendStarWish.mockResolvedValue({ ok: true });
    renderAt();

    await userEvent.type(
      await screen.findByLabelText("A wish: what you’d change"),
      "More gates.",
    );
    await userEvent.click(screen.getByRole("switch", { name: "Sign it with my name" }));
    await userEvent.click(screen.getByRole("button", { name: "Send star and wish" }));

    await waitFor(() =>
      expect(api.sendStarWish).toHaveBeenCalledWith("s13", {
        star: "",
        wish: "More gates.",
        signed: true,
      }),
    );
  });

  it("goes away when waved away, and never blocks the page", async () => {
    api.fetchStarWish.mockResolvedValue(PROMPT);
    api.dismissStarWish.mockResolvedValue(null);
    api.fetchHome.mockResolvedValue({ ...EMPTY, campaigns: [AMBERWAKE] });
    renderAt();

    await userEvent.click(await screen.findByRole("button", { name: "Skip the star and wish" }));
    await waitFor(() => expect(api.dismissStarWish).toHaveBeenCalledWith("s13"));
    await waitFor(() => expect(screen.queryByText(/one star, one wish/)).toBeNull());
    expect(within(doc()).getByRole("heading", { name: /The Amberwake Accord/ })).toBeInTheDocument();
  });

  it("says a failed send in one line, and offers it again", async () => {
    api.fetchStarWish.mockResolvedValue(PROMPT);
    api.sendStarWish.mockRejectedValue(new Error("nope"));
    renderAt();

    await userEvent.type(await screen.findByLabelText("A star: what shone"), "The gate.");
    await userEvent.click(screen.getByRole("button", { name: "Send star and wish" }));

    expect(await screen.findByText("Wayside Table couldn’t send your star and wish.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("thanks for one already sent from another tab, and says when Skip didn't get through (#1764)", async () => {
    api.fetchStarWish.mockResolvedValue(PROMPT);
    api.sendStarWish.mockRejectedValue(Object.assign(new Error("You've already answered this one."), { status: 409 }));
    api.dismissStarWish.mockRejectedValue(new Error("network down"));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Skip the star and wish" }));
    expect(await screen.findByText("Wayside Table couldn’t skip this. Try again.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("A star: what shone"), "The gate.");
    await userEvent.click(screen.getByRole("button", { name: "Send star and wish" }));
    expect(await screen.findByText("Thank you")).toBeInTheDocument();
  });

  // #980: two campaigns played last night; both are asked at once, each
  // naming its campaign, and waving one away leaves the other.
  const TWO = {
    prompts: [
      { ...PROMPT.prompt, session_id: "s-rr", session_title: "The Reading Room", campaign_id: "c2", campaign_name: "The Tuesday Tide" },
      { ...PROMPT.prompt, session_id: "s-tg", session_title: "The Tide-Gate" },
    ],
  };
  TWO.prompt = TWO.prompts[0];

  it("asks about two campaigns at once, each by name", async () => {
    api.fetchStarWish.mockResolvedValue(TWO);
    api.dismissStarWish.mockResolvedValue(null);
    renderAt();

    const tide = await screen.findByRole("group", {
      name: "The Reading Room in The Tuesday Tide, last night: 1 star, 1 wish?",
    });
    const amber = screen.getByRole("group", {
      name: "The Tide-Gate in The Amberwake Accord, last night: 1 star, 1 wish?",
    });

    await userEvent.click(within(tide).getByRole("button", { name: "Skip the star and wish" }));
    await waitFor(() => expect(api.dismissStarWish).toHaveBeenCalledWith("s-rr"));
    await waitFor(() => expect(tide).not.toBeInTheDocument());
    expect(amber).toBeInTheDocument();
    expect(api.fetchStarWish).toHaveBeenCalledTimes(1);
  });

  it("still reads a server that sends one prompt, without saying the campaign", async () => {
    api.fetchStarWish.mockResolvedValue(PROMPT);
    renderAt();
    expect(await screen.findByRole("group", { name: "Session 13, last night: 1 star, 1 wish?" })).toBeInTheDocument();
  });
});
