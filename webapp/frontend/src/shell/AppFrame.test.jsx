/**
 * The frame, mounted the way the app mounts it: the real route table under a
 * memory router, with only the server and the pages stubbed. That is the point
 * of these tests — the frame's whole job is to read the address and the
 * campaign list and draw the right chrome, so testing it with a hand-made
 * `<AppFrame/>` outside the router would test something else.
 *
 * jsdom cannot evaluate a container query, so nothing here asserts what is
 * *visible* at a given width. The phone's Contents sheet is checked by its
 * presence and its roles, which is what the query hides and shows.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { ThemeProvider } from "../hooks/useTheme.jsx";
import { routes } from "../App.jsx";
import { clearApiCache, request } from "../api/client.js";
import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { NOTE_KIND } from "./AppFrame.jsx";
import { NOTE_ICON } from "../ui/index.js";

const api = vi.hoisted(() => ({
  user: { value: null },
  fetchCampaigns: vi.fn(),
  fetchCampaignLive: vi.fn(),
  fetchAttention: vi.fn(),
  fetchMeta: vi.fn(),
  searchCampaign: vi.fn(),
  fetchReferenceEntry: vi.fn(),
  fetchNotifications: vi.fn(),
  fetchUnreadCount: vi.fn(),
  markRead: vi.fn(),
  markAllRead: vi.fn(),
  fetchMyPlan: vi.fn(),
  fetchAddon: vi.fn(),
  fetchTalkCounts: vi.fn(),
  countLoreProposals: vi.fn(),
  fetchLoreSuggestions: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: api.user.value, loading: false, setUser: () => {}, refreshUser: () => {} }),
}));
// This device's recorder (#1726): what a test says it is doing, else nothing.
const recorder = vi.hoisted(() => ({ status: null }));
vi.mock("../pages/session/recorderContext.js", async (importOriginal) => {
  const real = await importOriginal();
  return {
    ...real,
    useRecorderStatus: () => {
      const quiet = real.useRecorderStatus();
      return recorder.status ? { ...quiet, ...recorder.status } : quiet;
    },
  };
});
vi.mock("../components/AuthGuard.jsx", () => ({ default: ({ children }) => children }));

vi.mock("../api/campaigns.js", async () => ({
  fetchCampaigns: api.fetchCampaigns,
  fetchCampaignLive: api.fetchCampaignLive,
  // A GM's Contents counts Suggested wiki updates (lane 8 PR P4).
  countLoreProposals: api.countLoreProposals,
  fetchLoreSuggestions: api.fetchLoreSuggestions,
  fetchRelationshipProposals: api.fetchRelationshipProposals,
  // The real rule: which writes the frame re-reads the list after is the
  // thing under test in "the Contents keeps up", not something to stub.
  changesCampaignList: (await vi.importActual("../api/campaigns.js")).changesCampaignList,
}));
// The real rule for which writes Needs you is asked again after (R1-1).
vi.mock("../api/users.js", async () => ({
  fetchAttention: api.fetchAttention,
  changesAttention: (await vi.importActual("../api/users.js")).changesAttention,
}));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));
vi.mock("../api/search.js", () => ({ searchCampaign: api.searchCampaign }));
// A rules hit opens in place (#1033), and reads its entry to do it.
vi.mock("../api/contentPacks.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchReferenceEntry: api.fetchReferenceEntry,
}));
vi.mock("../api/notifications.js", () => ({
  fetchNotifications: api.fetchNotifications,
  fetchUnreadCount: api.fetchUnreadCount,
  markRead: api.markRead,
  markAllRead: api.markAllRead,
}));
vi.mock("../api/plan.js", () => ({ fetchMyPlan: api.fetchMyPlan }));
vi.mock("../api/addon.js", () => ({ fetchAddon: api.fetchAddon }));
// The real rules for which writes and reads move the Talk counts (lane 7).
vi.mock("../api/discussions.js", async () => {
  const real = await vi.importActual("../api/discussions.js");
  return { changesTalk: real.changesTalk, onTalkRead: real.onTalkRead, fetchTalkCounts: api.fetchTalkCounts };
});

/* The pages are somebody else's lane; the frame only has to put them in the
   Book. Each one says its own name so a route test can see which landed. */
const page = (name) => ({ default: () => <div>{name}</div> });
vi.mock("../pages/Home.jsx", () => page("Home page"));
vi.mock("../pages/NewCampaign.jsx", () => page("New campaign page"));
// The campaign's landing page is This week now (lane 3).
vi.mock("../pages/ThisWeek.jsx", () => page("This week page"));
vi.mock("../pages/Sessions.jsx", () => page("Sessions page"));
/* The session form at `/sessions/:id/edit` is the one page here whose address
   carries no campaign id, so the stub declares one the way the real page does
   — that declaration is what keeps the Contents from emptying on the way in,
   and it is what the crumb below is drawn from. */
vi.mock("../pages/SessionForm.jsx", async () => {
  const { useDeclareCampaign } = await vi.importActual("../components/CampaignContext.jsx");
  const { useParams } = await vi.importActual("react-router");
  return {
    default: function SessionFormStub() {
      // The session too, as the real page does once it has loaded it (#760):
      // that is what the crumb names it by. `s-unnumbered` stands for a
      // response cached from before sessions had numbers.
      const { id } = useParams();
      useDeclareCampaign(
        "c1",
        id === "s-unnumbered"
          ? { id, title: "The Salt Marshal" }
          : { id, number: 14, title: "The Amberwake Council" },
      );
      return <div>Session form</div>;
    },
  };
});
/* The session page (#730) declares its place the way the real one does once
   it has loaded: the campaign, the session's number, and the headings it
   draws — which differ by the session's state, so the page says them. */
vi.mock("../pages/session/SessionPage.jsx", async () => {
  const { useDeclareCampaign } = await vi.importActual("../components/CampaignContext.jsx");
  const { useParams } = await vi.importActual("react-router");
  return {
    default: function SessionPageStub() {
      const { id } = useParams();
      useDeclareCampaign("c1", {
        id,
        number: 14,
        title: null,
        sections: [
          { id: "times", label: "Times to vote on" },
          { id: "who", label: "Who is in" },
          { id: "notes", label: "Notes" },
        ],
      });
      return (
        <div>
          Session page
          <section id="times" />
          <section id="who" />
          <section id="notes" />
        </div>
      );
    },
  };
});
vi.mock("../pages/wiki/Party.jsx", () => page("Party page"));
vi.mock("../pages/wiki/Quests.jsx", () => page("Quests page"));
vi.mock("../pages/CampaignHighlights.jsx", () => page("Highlights page"));
// The page behind the search box (#1033), as a heading the frame can land on.
vi.mock("../pages/SearchResults.jsx", () => ({ default: () => <h1>Search results page</h1> }));
vi.mock("../pages/wiki/Front.jsx", () => page("Wiki page"));
vi.mock("../pages/wiki/Group.jsx", () => page("Wiki group page"));
vi.mock("../pages/CampaignStoryline.jsx", () => page("Storyline page"));
vi.mock("../pages/Members.jsx", () => page("Members page"));
vi.mock("../pages/safety/TableRules.jsx", () => page("Table rules page"));
vi.mock("../pages/CampaignSettings.jsx", () => page("Settings page"));
vi.mock("../pages/CampaignSettingsInvites.jsx", () => page("Invites page"));
vi.mock("../pages/prep/Planning.jsx", () => page("Planning page"));
vi.mock("../pages/prep/History.jsx", () => page("History page"));
vi.mock("../pages/prep/NextSheet.jsx", () => page("Next sheet page"));
/* A session's prep sheet (lane 6) declares its place as the session page
   does: the campaign, the session's number, and the sheet's headings. */
vi.mock("../pages/prep/PrepSheet.jsx", async () => {
  const { useDeclareCampaign } = await vi.importActual("../components/CampaignContext.jsx");
  const { useParams } = await vi.importActual("react-router");
  return {
    default: function PrepSheetStub() {
      const { id } = useParams();
      useDeclareCampaign("c1", {
        id,
        number: id === "s-15" ? 15 : 14,
        title: null,
        sections: [
          { id: "p-where", label: "Where we left it" },
          { id: "p-plan", label: "The plan" },
        ],
      });
      return (
        <div>
          Prep sheet page
          <section id="p-where" />
          <section id="p-plan" />
        </div>
      );
    },
  };
});
vi.mock("../pages/Profile.jsx", () => page("Profile page"));
vi.mock("../pages/Notifications.jsx", () => page("Notifications page"));
vi.mock("../pages/Plan.jsx", () => page("Plan page"));
vi.mock("../pages/discussions/Board.jsx", () => page("Discussions page"));
vi.mock("../pages/discussions/Thread.jsx", () => page("Thread page"));
vi.mock("../pages/discussions/NewThread.jsx", () => page("New thread page"));

/**
 * The breadcrumb, once its campaign link carries the campaign's name.
 *
 * Which entry is current, and the crumb's last step, come from the address
 * alone and are there on first paint. The campaign's *name* comes with the
 * campaign list, a request later. Waiting on the first and then reading the
 * second is a race that passes locally and fails on a loaded runner: the
 * sessions-list test below did exactly that on main (run #10371), the same
 * day two other tests failed the same way. Wait for the data the assertion
 * depends on.
 */
async function crumbToCampaign(name = "The Amberwake Accord") {
  return waitFor(() => {
    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    within(crumb).getByRole("link", { name });
    return crumb;
  });
}

const RUNS = {
  id: "c1",
  name: "The Amberwake Accord",
  game_system: "Pathfinder 2e",
  my_role: "gm",
  is_owner: true,
};
const PLAYS = {
  id: "c2",
  name: "Hollow & Ash",
  game_system: "Blades",
  my_role: "player",
  is_owner: false,
};

function notFound() {
  const err = new Error("Not Found");
  err.status = 404;
  return Promise.reject(err);
}

function renderAt(path) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <ThemeProvider>
      <RouterProvider router={router} />
    </ThemeProvider>,
  );
  return router;
}

/** The rail. The sheet has the same label, so this is the first of them. */
const rail = () => screen.getAllByRole("navigation", { name: "Contents" })[0];
/* The live bar by its class, not by its role: Search keeps a `role="status"`
   live region mounted beside it, so "the status" is ambiguous inside a
   campaign. */
const liveBar = () => document.querySelector(".livebar");

beforeEach(() => {
  recorder.status = null;
  api.user.value = { id: "u1", display_name: "Dana Whitlock", effective_display_name: "Dana Whitlock" };
  api.fetchCampaigns.mockResolvedValue([RUNS, PLAYS]);
  api.fetchAttention.mockResolvedValue({ items: [{ kind: "vote" }, { kind: "rsvp" }] });
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
  api.fetchCampaignLive.mockResolvedValue({ session: null, recording: { state: "none" } });
  api.fetchUnreadCount.mockResolvedValue({ unread: 0 });
  api.fetchNotifications.mockResolvedValue({ items: [], unread: 0 });
  api.searchCampaign.mockResolvedValue({ items: [], total: 0 });
  // What every instance answers today (#642, D49).
  api.fetchMyPlan.mockResolvedValue({ hosted: false });
  api.fetchAddon.mockResolvedValue({ pages: [] });
  api.fetchTalkCounts.mockResolvedValue({ discussions_unread: 0, about: null, safety_waiting: null });
  api.countLoreProposals.mockResolvedValue({ items: [], total: 0 });
  api.fetchLoreSuggestions.mockResolvedValue([]);
  api.fetchRelationshipProposals.mockResolvedValue([]);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Home", () => {
  it("draws the Contents: where you are, what needs you, and every campaign", async () => {
    renderAt("/dashboard");

    expect(await screen.findByText("Home page")).toBeInTheDocument();
    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByRole("link", { name: /The Amberwake Accord/ });
      return nav;
    });
    expect(within(toc).getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
    expect(within(toc).getByRole("link", { name: /Needs you/ })).toHaveAttribute(
      "href",
      "/dashboard#needs-you",
    );
    // The count is the attention list's length.
    expect(within(toc).getByRole("link", { name: /Needs you/ })).toHaveTextContent("2");
    expect(within(toc).getByRole("link", { name: /Hollow & Ash/ })).toHaveAttribute(
      "href",
      "/campaigns/c2",
    );
    // Home is not inside a campaign, so there is no way "back out" of it.
    expect(within(toc).queryByRole("link", { name: "All campaigns" })).not.toBeInTheDocument();
  });

  it("says so, in the kit's words, when there are no campaigns", async () => {
    api.fetchCampaigns.mockResolvedValue([]);
    renderAt("/dashboard");

    expect(await screen.findByText(/No campaigns yet/)).toBeInTheDocument();
    expect(screen.getByText(/open an invite link/)).toBeInTheDocument();
  });

  it("draws the frame even when every one of its calls fails", async () => {
    api.fetchCampaigns.mockImplementation(notFound);
    api.fetchAttention.mockImplementation(notFound);
    api.fetchMeta.mockImplementation(notFound);
    api.fetchUnreadCount.mockImplementation(notFound);
    renderAt("/dashboard");

    expect(await screen.findByText("Home page")).toBeInTheDocument();
    // No banner, anywhere: a frame is on every screen.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(/Wayside Table 4\.5\.0/)).not.toBeInTheDocument();
  });

  // The same six the public pages carry, from the same array (lane 2): the
  // accessibility statement and the privacy policy are one pair of pages, not
  // two, and the footer is the only door either of them has.
  it("puts the version and all six doors in the footer", async () => {
    renderAt("/dashboard");

    // Wait for the version, not the footer. The footer is on the first paint;
    // the version comes from /api/meta a render later, so finding the footer
    // and then reading the version raced that request.
    const foot = await waitFor(() => {
      const footer = screen.getByRole("contentinfo");
      expect(footer).toHaveTextContent("Wayside Table 4.5.0");
      return footer;
    });
    expect(within(foot).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "The project",
      "Help",
      "Accessibility",
      "Privacy",
      "Licenses & notices",
    ]);
    expect(within(foot).getByRole("link", { name: "Help" })).toHaveAttribute("href", "/help");
    expect(within(foot).getByRole("link", { name: "The project" })).toHaveAttribute(
      "href",
      "https://git.rhoving.com/rbrooks/Wayside-Table",
    );
    expect(within(foot).getByRole("link", { name: "Privacy" })).toHaveAttribute(
      "href",
      "/privacy",
    );
  });
});

describe("inside a campaign", () => {
  it("lists the campaign's chapters, and only the ones that have a page", async () => {
    renderAt("/campaigns/c1");

    expect(await screen.findByText("This week page")).toBeInTheDocument();
    // Wait for the campaign's own name, not for "This week". The entries that
    // come from the address alone are there on first paint; the GM-only ones
    // (Settings) wait for `my_role`, which arrives with the campaign list — the
    // same row as the name. Waiting on "This week" and then asserting Settings
    // raced that request: green three times in CI, then red on a loaded runner.
    // The player test below waits on its campaign's name for the same reason.
    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("The Amberwake Accord");
      return nav;
    });
    // The campaign's landing page is This week (lane 3), so it is the entry
    // that is current at the campaign's own address.
    expect(within(toc).getByRole("link", { name: "This week" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(toc).getByRole("link", { name: "Sessions" })).toHaveAttribute(
      "href",
      "/campaigns/c1/sessions",
    );
    expect(within(toc).getByRole("link", { name: "Highlights" })).toHaveAttribute(
      "href",
      "/campaigns/c1/highlights",
    );
    // CAMP-8, built: every member has a door to who is at this table.
    expect(within(toc).getByRole("link", { name: "Members & characters" })).toHaveAttribute(
      "href",
      "/campaigns/c1/members",
    );
    expect(within(toc).getByRole("link", { name: "Front page & search" })).toHaveAttribute(
      "href",
      "/campaigns/c1/wiki",
    );
    expect(within(toc).getByRole("link", { name: "All campaigns" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
    // Storyline has a door of its own since #766 (D47, CAMP-6), between
    // Highlights and Members & characters.
    expect(within(toc).getByRole("link", { name: "Storyline" })).toHaveAttribute(
      "href",
      "/campaigns/c1/storyline",
    );
    // Settings is the GM's cupboard, and this is the GM's campaign (D45).
    expect(within(toc).getByRole("link", { name: "Settings" })).toHaveAttribute(
      "href",
      "/campaigns/c1/settings",
    );
    // The board (IS-157, lane 7), with no count while nothing is new.
    expect(within(toc).getByRole("link", { name: "Discussions" })).toHaveAttribute(
      "href",
      "/campaigns/c1/discussions",
    );
    // CAMP-18, built (lane 7): every member has the door.
    expect(within(toc).getByRole("link", { name: "Table rules & safety" })).toHaveAttribute(
      "href",
      "/campaigns/c1/safety",
    );
  });

  it("counts the threads with something new beside Discussions (IS-157)", async () => {
    api.fetchTalkCounts.mockResolvedValue({ discussions_unread: 2, about: null, safety_waiting: 1 });
    renderAt("/campaigns/c1/discussions/t1");
    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("The Amberwake Accord");
      return nav;
    });
    const entry = await within(toc).findByRole("link", { name: /^Discussions\s*2$/ });
    // A thread is inside the board, so the board is where you are.
    expect(entry).toHaveAttribute("aria-current", "page");
    expect(api.fetchTalkCounts).toHaveBeenCalledWith("c1", {}, expect.anything());
  });

  // IS-212: the GM's count is how many wait, and a player is never shown one —
  // they see neither the queue nor its size (#121). One read for both counts:
  // `…/talk-counts` carries it for a GM.
  it("counts what waits in Table rules & safety for the GM, from the Talk counts", async () => {
    api.fetchTalkCounts.mockResolvedValue({ discussions_unread: 0, about: null, safety_waiting: 2 });
    renderAt("/campaigns/c1/safety");

    expect(await screen.findByText("Table rules page")).toBeInTheDocument();
    await waitFor(() =>
      expect(within(rail()).getByRole("link", { name: /Table rules & safety/ })).toHaveTextContent(
        "Table rules & safety2",
      ),
    );
    expect(within(rail()).getByRole("link", { name: /Table rules & safety/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(api.fetchTalkCounts).toHaveBeenCalledWith("c1", {}, expect.anything());
  });

  // WK-005, WK-017 (lane 8 PR P4): Suggested wiki updates carries the
  // queue's count for a GM — "?" when it could not be counted, never nothing.
  it("counts Suggested wiki updates for the GM, and says when it could not", async () => {
    api.countLoreProposals.mockResolvedValue({ items: [{ id: "p" }], total: 2 });
    api.fetchLoreSuggestions.mockResolvedValue([{ id: "s" }]);
    api.fetchRelationshipProposals.mockResolvedValue([{ id: "r" }]);
    renderAt("/campaigns/c1/safety");
    await waitFor(() =>
      expect(within(rail()).getByRole("link", { name: /Suggested wiki updates/ })).toHaveTextContent("Suggested wiki updates4"),
    );
    expect(api.countLoreProposals).toHaveBeenCalledWith("c1", expect.anything());
  });

  it("marks the count '?' when the queue could not be read (WK-017)", async () => {
    api.fetchLoreSuggestions.mockRejectedValue(new Error("down"));
    renderAt("/campaigns/c1/safety");
    await waitFor(() =>
      expect(within(rail()).getByRole("link", { name: /Suggested wiki updates/ })).toHaveTextContent(
        "Wayside Table couldn’t count the suggestions",
      ),
    );
  });

  it("never reads the queue for a player", async () => {
    renderAt("/campaigns/c2/safety");
    expect(await screen.findByText("Table rules page")).toBeInTheDocument();
    expect(api.countLoreProposals).not.toHaveBeenCalled();
    expect(api.fetchLoreSuggestions).not.toHaveBeenCalled();
  });

  it("draws no safety count for a player, even if a number came back", async () => {
    // The server sends a player null; the Contents holds the line itself too.
    api.fetchTalkCounts.mockResolvedValue({ discussions_unread: 0, about: null, safety_waiting: 3 });
    renderAt("/campaigns/c2/safety");

    expect(await screen.findByText("Table rules page")).toBeInTheDocument();
    const link = await waitFor(() => {
      within(rail()).getByText("Hollow & Ash");
      return within(rail()).getByRole("link", { name: /Table rules & safety/ });
    });
    await waitFor(() => expect(api.fetchTalkCounts).toHaveBeenCalledWith("c2", {}, expect.anything()));
    expect(link).toHaveTextContent(/^Table rules & safety$/);
  });

  // The whole cupboard, not a greyed row: D45 moved what a member reads of a
  // campaign onto This week, so a player has no door to Settings at all.
  it("keeps Settings out of a player's Contents entirely", async () => {
    renderAt("/campaigns/c2");

    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("Hollow & Ash");
      return nav;
    });
    expect(within(toc).queryByRole("link", { name: "Settings" })).not.toBeInTheDocument();
    // …but the wiki's own Party and Quests pages are read by players too
    // (lane 8 PR P5, #734), and are under "The wiki" rather than Settings.
    expect(within(toc).getByRole("link", { name: "The party" })).toHaveAttribute(
      "href",
      "/campaigns/c2/wiki/party",
    );
    expect(within(toc).getByRole("link", { name: "Quests" })).toHaveAttribute(
      "href",
      "/campaigns/c2/wiki/quests",
    );
  });

  it("gives the sessions list a page of its own, and says so in the crumb", async () => {
    renderAt("/campaigns/c1/sessions");

    expect(await screen.findByText("Sessions page")).toBeInTheDocument();
    await waitFor(() => {
      expect(rail().querySelector('[aria-current="page"]')).toHaveTextContent("Sessions");
    });
    const crumb = await crumbToCampaign();
    expect(within(crumb).getByRole("link", { name: "The Amberwake Accord" })).toHaveAttribute(
      "href",
      "/campaigns/c1",
    );
    expect(within(crumb).getByText("Sessions")).toHaveAttribute("aria-current", "page");
  });

  // CAMP-3 is reached from the list and Cancel goes back to it, so it is not
  // a Contents entry of its own — a person filling the form in is still
  // inside Sessions, and the rail and the crumb both say so.
  it("keeps the new-session form inside Sessions, in the rail and in the crumb", async () => {
    renderAt("/campaigns/c1/sessions/new");

    expect(await screen.findByText("Session form")).toBeInTheDocument();
    await waitFor(() => {
      expect(rail().querySelector('[aria-current="page"]')).toHaveTextContent("Sessions");
    });
    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumb).getByText("Sessions")).toHaveAttribute("aria-current", "page");
    expect(within(rail()).queryByRole("link", { name: /New session/ })).not.toBeInTheDocument();
  });

  it("says what the campaign is and what you are to it", async () => {
    renderAt("/campaigns/c1");

    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("The Amberwake Accord");
      return nav;
    });
    expect(within(toc).getByText(/Pathfinder 2e/)).toBeInTheDocument();
    expect(within(toc).getByText(/You run it/)).toBeInTheDocument();
  });

  it("says why a read-only campaign can't be changed, in that campaign only (#1143)", async () => {
    const reason = "Dana's plan has ended.";
    api.fetchCampaigns.mockResolvedValue([{ ...RUNS, read_only_reason: reason }, PLAYS]);
    const router = renderAt("/campaigns/c1");
    expect(await screen.findByText(reason)).toBeInTheDocument();

    await act(() => router.navigate("/campaigns/c2"));
    await waitFor(() => within(rail()).getByText(PLAYS.name));
    expect(screen.queryByText(reason)).toBeNull();
  });

  it("gives the GM the Running it group, and the player nothing of it", async () => {
    renderAt("/campaigns/c1");
    const asGm = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("Running it");
      return nav;
    });
    expect(within(asGm).getByRole("link", { name: "Prep" })).toHaveAttribute(
      "href",
      "/campaigns/c1/prep",
    );
    expect(within(asGm).getByRole("link", { name: "Suggested wiki updates" })).toBeInTheDocument();
  });

  it("…and the player does not get it", async () => {
    renderAt("/campaigns/c2");

    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("Hollow & Ash");
      return nav;
    });
    expect(within(toc).queryByText("Running it")).not.toBeInTheDocument();
    expect(within(toc).queryByRole("link", { name: "Prep" })).not.toBeInTheDocument();
    expect(within(toc).getByText(/You’re a player/)).toBeInTheDocument();
  });

  it("marks the wiki current for everything under it, and the crumb says where you are", async () => {
    renderAt("/campaigns/c1/wiki");

    expect(await screen.findByText("Wiki page")).toBeInTheDocument();
    await waitFor(() => {
      expect(rail().querySelector('[aria-current="page"]')).toHaveTextContent("Front page & search");
    });
    // The crumb's campaign link carries the campaign's *name*, which arrives
    // with the campaign list — a later request than the address the current
    // entry is worked out from. So wait for it rather than read it straight
    // after; see `crumbToCampaign`.
    const crumb = await crumbToCampaign();
    expect(within(crumb).getByRole("link", { name: "The Amberwake Accord" })).toHaveAttribute(
      "href",
      "/campaigns/c1",
    );
    expect(within(crumb).getByText("Wiki")).toHaveAttribute("aria-current", "page");
  });

  // `IS-310`: Settings is one door with nine sections behind it, and the
  // Contents opens into them — but only while you are in one, so the rail
  // carries the extra rows only where they mean something. The sheet and the
  // rail draw from the same Contents, so the phone gets the sub-list for free.
  it("opens into the settings sections, in the rail and in the phone's sheet", async () => {
    const user = userEvent.setup();
    renderAt("/campaigns/c1/settings/invites");

    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByRole("link", { name: "Invites & joining" });
      return nav;
    });
    expect(within(toc).getByRole("link", { name: "Settings" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(toc).getByRole("link", { name: "Invites & joining" })).toHaveAttribute(
      "aria-current",
      "location",
    );
    expect(within(toc).getByRole("link", { name: "General" })).not.toHaveAttribute("aria-current");

    await user.click(screen.getByRole("button", { name: "Contents" }));
    const sheet = screen.getAllByRole("navigation", { name: "Contents" })[1];
    expect(within(sheet).getByRole("link", { name: "Ownership" })).toHaveAttribute(
      "href",
      "/campaigns/c1/settings/ownership",
    );
  });

  /** The Settings sub-list's labels, once the campaign's row has arrived. */
  async function settingsSub(name) {
    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText(name);
      within(nav).getByRole("link", { name: "Settings" });
      return nav;
    });
    const settings = within(toc).getByRole("link", { name: "Settings" });
    const sub = settings.closest("li").querySelector("ul");
    return sub ? within(sub).getAllByRole("link").map((a) => a.textContent) : [];
  }

  // D93: a GM who owns the campaign gets every section that is built.
  it("opens every built section to a GM who owns the campaign", async () => {
    renderAt("/campaigns/c1/settings");
    expect(await settingsSub("The Amberwake Accord")).toEqual([
      "General",
      "Invites & joining",
      "Ownership",
      "Discord",
      "Recording, retention & AI",
      "Wiki",
      "Files",
      "Calendar",
      "Content packs",
      "Foundry",
      "Archive, export & delete",
    ]);
  });

  // …a GM who does not own it, everything but the owner's own section…
  it("leaves Ownership out for a GM who does not own the campaign", async () => {
    api.fetchCampaigns.mockResolvedValue([{ ...RUNS, is_owner: false }, PLAYS]);
    renderAt("/campaigns/c1/settings");
    const sub = await settingsSub("The Amberwake Accord");
    expect(sub).not.toContain("Ownership");
    expect(sub).toContain("General");
    // Split down the middle: the export half is the GM's.
    expect(sub).toContain("Archive, export & delete");
  });

  // …and an owner who only plays (#644) the door, with exactly their two
  // sections behind it and nothing that is the GM's (D93).
  it("gives an owner who only plays Settings, with only the owner's sections", async () => {
    api.fetchCampaigns.mockResolvedValue([RUNS, { ...PLAYS, is_owner: true }]);
    renderAt("/campaigns/c2/settings");
    expect(await settingsSub("Hollow & Ash")).toEqual(["Ownership", "Archive, export & delete"]);
    // Still a player everywhere else: Running it is the GM's.
    expect(within(rail()).queryByText("Running it")).not.toBeInTheDocument();
  });

  it("keeps the sections out of the Contents everywhere else", async () => {
    renderAt("/campaigns/c1");

    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByRole("link", { name: "Settings" });
      return nav;
    });
    expect(within(toc).queryByRole("link", { name: "General" })).not.toBeInTheDocument();
  });

  it("follows a Contents entry through the router, without reloading the app", async () => {
    const user = userEvent.setup();
    const router = renderAt("/campaigns/c1");

    const link = await waitFor(() => within(rail()).getByRole("link", { name: "Highlights" }));
    await user.click(link);

    await waitFor(() => expect(router.state.location.pathname).toBe("/campaigns/c1/highlights"));
    expect(await screen.findByText("Highlights page")).toBeInTheDocument();
  });

  it("takes the wordmark back out to Home, through the router (#1020)", async () => {
    const user = userEvent.setup();
    const router = renderAt("/campaigns/c1/highlights");

    const brand = await screen.findByRole("link", { name: /^Wayside ?Table, home$/ });
    expect(brand).toHaveAttribute("href", "/dashboard");
    // The two letters of the mark are what the phone shows; the name is the same.
    expect(brand).toHaveTextContent("Wayside Table");
    await user.click(brand);

    await waitFor(() => expect(router.state.location.pathname).toBe("/dashboard"));
    expect(await screen.findByText("Home page")).toBeInTheDocument();
  });

  it("carries the same wordmark link on Home itself", async () => {
    renderAt("/dashboard");
    expect(await screen.findByRole("link", { name: /^Wayside ?Table, home$/ })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });
});

/* The footer is at the bottom of the page at every width (#1020): inside the
   scroller, after the `<main>` and not in it. jsdom lays nothing out, so what
   is asserted is where it is in the document. */
describe("the footer's place", () => {
  it("is the one top-level contentinfo, in the scroller after the main and not inside it", async () => {
    renderAt("/dashboard");
    await screen.findByText("Home page");

    expect(screen.getAllByRole("contentinfo")).toHaveLength(1);
    const foot = screen.getByRole("contentinfo");
    const main = document.getElementById("main");
    expect(main).toHaveClass("book__main");
    const scroller = main.parentElement;
    expect(scroller).toHaveClass("book__scroll");
    expect(foot.parentElement).toBe(scroller);
    expect(scroller.lastElementChild).toBe(foot);
    expect(main.nextElementSibling).toBe(foot);
    // The page's landmark holds the page only, and the footer has no role of
    // its own to say: nothing above it makes it anything but contentinfo.
    expect(main.querySelector("footer, .foot, [role=contentinfo]")).toBeNull();
    expect(foot).not.toHaveAttribute("role");
    expect(document.querySelectorAll(".foot")).toHaveLength(1);
    await waitFor(() => expect(foot).toHaveTextContent("Wayside Table 4.5.0"));
  });

  it("is under the page's column only: the Contents rail is beside the scroller, not above it", async () => {
    renderAt("/dashboard");
    await screen.findByText("Home page");
    const railEl = document.querySelector(".book .rail");
    expect(railEl).not.toBeNull();
    expect(railEl.contains(screen.getByRole("contentinfo"))).toBe(false);
    expect(railEl.parentElement).toBe(document.querySelector(".book"));
    expect(screen.getByRole("contentinfo").closest(".book__scroll")).not.toBeNull();
  });

  it("is there inside a campaign, after the page", async () => {
    renderAt("/campaigns/c1");
    await screen.findByText("This week page");
    const main = document.getElementById("main");
    expect(screen.getAllByRole("contentinfo")).toHaveLength(1);
    expect(main.nextElementSibling).toBe(screen.getByRole("contentinfo"));
    expect(main.firstElementChild).toHaveClass("qb-legacy");
  });

  it("keeps the skip link landing on the main region, which is still the focus target", async () => {
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");
    const main = document.getElementById("main");
    expect(main).toHaveAttribute("tabindex", "-1");
    await user.click(screen.getByRole("link", { name: "Skip to the page" }));
    expect(main).toHaveFocus();
  });

  it("takes its doors through the router like the rest of the chrome", async () => {
    const user = userEvent.setup();
    const router = renderAt("/dashboard");
    await screen.findByText("Home page");
    await user.click(within(screen.getByRole("contentinfo")).getByRole("link", { name: "Help" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/help"));
  });
});

describe("the search box", () => {
  it("is there inside a campaign", async () => {
    renderAt("/campaigns/c1");

    expect(await screen.findByRole("searchbox", { name: "Search this campaign" })).toBeInTheDocument();
  });

  it("is not on Home: it searches one campaign and never crosses between them", async () => {
    renderAt("/dashboard");

    expect(await screen.findByText("Home page")).toBeInTheDocument();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("waits for a second letter before it asks", async () => {
    const user = userEvent.setup();
    renderAt("/campaigns/c1");
    const box = await screen.findByRole("searchbox", { name: "Search this campaign" });

    await user.type(box, "o");
    expect(await screen.findByText(/A single letter matches most of the campaign/)).toBeInTheDocument();
    expect(api.searchCampaign).not.toHaveBeenCalled();
  });
});

describe("the search box, from one campaign to another (#1758)", () => {
  const box = () => screen.findByRole("searchbox", { name: "Search this campaign" });

  it("leaves one campaign's results behind", async () => {
    const user = userEvent.setup();
    api.searchCampaign.mockImplementation((id) =>
      id === "c1"
        ? Promise.resolve({ items: [{ id: "w1", kind: "wiki", title: "The harbour's secret", line: "x", href: "/campaigns/c1/wiki/w1" }], total: 1 })
        : new Promise(() => {}),
    );
    const router = renderAt("/campaigns/c1");
    await user.type(await box(), "tide");
    expect(await screen.findByText("The harbour's secret")).toBeInTheDocument();
    await act(() => router.navigate("/campaigns/c2"));
    expect(await box()).toHaveValue("");
    await user.type(await box(), "tide");
    expect(screen.queryByText("The harbour's secret")).toBeNull();
  });

  it("asks for transcripts only where you run the game", async () => {
    const user = userEvent.setup();
    api.searchCampaign.mockResolvedValue({ items: [], total: 0 });
    const router = renderAt("/campaigns/c1");
    await user.type(await box(), "tide");
    await user.click(await screen.findByRole("switch"));
    await waitFor(() => expect(api.searchCampaign.mock.calls.at(-1)[2].transcripts).toBe(true));
    await act(() => router.navigate("/campaigns/c2"));
    await user.type(await box(), "tide");
    await waitFor(() => expect(api.searchCampaign.mock.calls.at(-1)[0]).toBe("c2"));
    expect(api.searchCampaign.mock.calls.at(-1)[2].transcripts).toBe(false);
    expect(screen.queryByRole("switch")).toBeNull();
  });

  it("starts with transcripts off in another campaign you run", async () => {
    const user = userEvent.setup();
    api.fetchCampaigns.mockResolvedValue([RUNS, { ...PLAYS, my_role: "gm" }]);
    const router = renderAt("/campaigns/c1");
    await user.type(await box(), "tide");
    await user.click(await screen.findByRole("switch"));
    await waitFor(() => expect(api.searchCampaign.mock.calls.at(-1)[2].transcripts).toBe(true));
    await act(() => router.navigate("/campaigns/c2"));
    await user.type(await box(), "tide");
    await waitFor(() => expect(api.searchCampaign.mock.calls.at(-1)[0]).toBe("c2"));
    expect(api.searchCampaign.mock.calls.at(-1)[2].transcripts).toBe(false);
    expect(await screen.findByRole("switch")).not.toBeChecked();
  });
});

/* The page behind the panel (#1033). Until it existed the frame passed neither
   link, and a kind stopped at the ten the server sends with no way to the
   rest. */
describe("the search box and the page of results", () => {
  const wiki = (n) => ({
    id: `w${n}`,
    kind: "wiki",
    title: `Tidemark ${n}`,
    line: "location · on the tidal road",
    href: `/campaigns/c1/wiki/w${n}`,
  });
  const RULE = { id: "r1", kind: "rule", title: "Tidal Surge", line: "hazard 3 · the water rises", href: null };
  const FOUND = {
    q: "tide",
    items: [...[0, 1, 2, 3, 4].map(wiki), RULE],
    total: 15,
    by_kind: { session: 0, person: 0, wiki: 14, rule: 1 },
  };
  // The rule preview is a lazy chunk (`useRulePeek`), fetched at the first
  // press. In the app that is a network fetch behind a Suspense; here it is a
  // module transform, which on a loaded machine outlasts findBy's one second
  // (#1080). Loaded here, outside any test's own clock, the press is answered
  // from the module cache.
  beforeAll(() => import("../components/rulePeek/RulePeek.jsx"), 60_000);

  const panel = () => screen.findByRole("dialog", { name: "Search results" });

  async function search(user, text = "tide") {
    api.searchCampaign.mockResolvedValue(FOUND);
    const router = renderAt("/campaigns/c1");
    const box = await screen.findByRole("searchbox", { name: "Search this campaign" });
    await user.type(box, text);
    return { router, box };
  }

  it("shows three of a kind, then the way into the rest, with the true counts", async () => {
    const user = userEvent.setup();
    await search(user);
    const results = await panel();
    const all = await within(results).findByRole("link", { name: "All 14 in Wiki" });
    expect(all).toHaveAttribute("href", "/campaigns/c1/search?q=tide&kind=wiki");
    expect(within(results).getByRole("link", { name: "See all 15 results" })).toHaveAttribute(
      "href",
      "/campaigns/c1/search?q=tide",
    );
    expect(within(results).getAllByRole("button", { name: /Tidemark/ })).toHaveLength(3);
    // Ten of each of the four kinds, so a kind late in the order is not cut
    // off behind two full ones.
    expect(api.searchCampaign.mock.calls.at(-1)[2]).toMatchObject({ limit: 40, transcripts: false });
  });

  it("following See all goes to the page, closes the panel and lands on its heading", async () => {
    const user = userEvent.setup();
    const { router } = await search(user);
    await user.click(await within(await panel()).findByRole("link", { name: "See all 15 results" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/campaigns/c1/search"));
    expect(router.state.location.search).toBe("?q=tide");
    const heading = await screen.findByRole("heading", { level: 1, name: "Search results page" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.queryByRole("dialog", { name: "Search results" })).not.toBeInTheDocument();
    // The page is named in the bar and in the tab, not left as This week.
    const crumb = await crumbToCampaign();
    expect(within(crumb).getByText("Search")).toHaveAttribute("aria-current", "page");
    expect(document.title).toBe("Search · The Amberwake Accord · Wayside Table");
  });

  it("Enter in the box goes to the page for what was typed", async () => {
    const user = userEvent.setup();
    const { router } = await search(user, "black water");
    await within(await panel()).findByRole("link", { name: /See all/ });
    await user.keyboard("{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/campaigns/c1/search"));
    expect(router.state.location.search).toBe("?q=black+water");
    expect(screen.queryByRole("dialog", { name: "Search results" })).not.toBeInTheDocument();
  });

  it("Enter with one letter goes nowhere", async () => {
    const user = userEvent.setup();
    const { router } = await search(user, "t");
    await user.keyboard("{Enter}");
    expect(router.state.location.pathname).toBe("/campaigns/c1");
  });

  it("a GM's links carry the transcript switch when it is on", async () => {
    const user = userEvent.setup();
    await search(user);
    const results = await panel();
    await user.click(await within(results).findByRole("switch", { name: "Look inside transcripts" }));
    await waitFor(() =>
      expect(within(results).getByRole("link", { name: "See all 15 results" })).toHaveAttribute(
        "href",
        "/campaigns/c1/search?q=tide&transcripts=1",
      ),
    );
    expect(within(results).getByRole("link", { name: "All 14 in Wiki" })).toHaveAttribute(
      "href",
      "/campaigns/c1/search?q=tide&kind=wiki&transcripts=1",
    );
  });

  it("choosing a wiki hit still goes to its page", async () => {
    const user = userEvent.setup();
    const { router } = await search(user);
    await user.click(await within(await panel()).findByRole("button", { name: /Tidemark 1/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/campaigns/c1/wiki/w1"));
  });

  it("choosing a rule opens it in place, and Escape gives focus back to its row", async () => {
    api.fetchReferenceEntry.mockResolvedValue({
      id: "r1",
      name: "Tidal Surge",
      kind: "hazard",
      level: 3,
      summary: "The water rises a foot a round.",
    });
    const user = userEvent.setup();
    const { router } = await search(user);
    const row = await within(await panel()).findByRole("button", { name: /Tidal Surge/ });
    row.focus();
    await user.keyboard("{Enter}");

    const preview = await screen.findByRole("dialog", { name: "Tidal Surge" });
    expect(await within(preview).findByText("The water rises a foot a round.")).toBeInTheDocument();
    expect(api.fetchReferenceEntry).toHaveBeenCalledWith("r1", { campaignId: "c1" });
    // Nowhere was gone to, and the panel it was chosen from is still there.
    expect(router.state.location.pathname).toBe("/campaigns/c1");
    expect(screen.getByRole("dialog", { name: "Search results" })).toBeInTheDocument();

    // A press inside the preview is not a press outside the panel.
    await user.click(within(preview).getByText("The water rises a foot a round."));
    expect(screen.getByRole("dialog", { name: "Search results" })).toBeInTheDocument();

    act(() => {
      preview.dispatchEvent(new Event("cancel", { bubbles: true, cancelable: true }));
    });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Tidal Surge" })).not.toBeInTheDocument());
    expect(row).toHaveFocus();
  });
});

describe("the bell", () => {
  it("wears the count when the server answers", async () => {
    api.fetchUnreadCount.mockResolvedValue({ unread: 3 });
    renderAt("/dashboard");

    expect(await screen.findByRole("button", { name: "Notifications, 3 unread" })).toBeInTheDocument();
  });

  it("wears nothing when the endpoint is not there yet", async () => {
    api.fetchUnreadCount.mockImplementation(notFound);
    renderAt("/dashboard");

    expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /unread/ })).not.toBeInTheDocument();
  });

  it("fetches the list when it is opened, and marks one read where it stands", async () => {
    const user = userEvent.setup();
    api.fetchUnreadCount.mockResolvedValue({ unread: 1 });
    api.fetchNotifications.mockResolvedValue({
      items: [
        { id: "n1", kind: "vote", what: "Priya voted on Session 14", meta: "10 minutes ago", href: "/sessions/s1", unread: true },
      ],
      unread: 1,
    });
    api.markRead.mockResolvedValue(null);
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    expect(await within(panel).findByText("Priya voted on Session 14")).toBeInTheDocument();
    expect(api.fetchNotifications).toHaveBeenCalled();

    await user.click(within(panel).getByRole("button", { name: /Mark as read/ }));
    expect(api.markRead).toHaveBeenCalledWith("n1");
    // Optimistic: the badge is gone before the request is.
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
  });

  describe("opening a notification clears it (#1020)", () => {
    const note = (id, unread) => ({
      id,
      kind: "vote",
      what: `Note ${id}`,
      meta: "10 minutes ago",
      href: `/sessions/${id}`,
      unread,
    });
    const openWith = async (user, items, unread) => {
      api.fetchUnreadCount.mockResolvedValue({ unread });
      api.fetchNotifications.mockResolvedValue({ items, unread });
      api.markRead.mockResolvedValue(null);
      const router = renderAt("/dashboard");
      await user.click(
        await screen.findByRole("button", { name: unread ? `Notifications, ${unread} unread` : "Notifications" }),
      );
      const panel = await screen.findByRole("dialog", { name: "Notifications" });
      return { router, panel };
    };

    it("marks it read once when its link is clicked, lowers the count, and still navigates", async () => {
      const user = userEvent.setup();
      const { router, panel } = await openWith(user, [note("s1", true), note("s2", true)], 2);

      await user.click(await within(panel).findByRole("link", { name: /Note s1/ }));

      expect(api.markRead).toHaveBeenCalledTimes(1);
      expect(api.markRead).toHaveBeenCalledWith("s1");
      expect(await screen.findByRole("button", { name: "Notifications, 1 unread" })).toBeInTheDocument();
      await waitFor(() => expect(router.state.location.pathname).toBe("/sessions/s1"));
    });

    it("makes no call for a row that is already read", async () => {
      const user = userEvent.setup();
      const { router, panel } = await openWith(user, [note("s1", false), note("s2", true)], 1);

      await user.click(await within(panel).findByRole("link", { name: /Note s1/ }));

      await waitFor(() => expect(router.state.location.pathname).toBe("/sessions/s1"));
      expect(api.markRead).not.toHaveBeenCalled();
      expect(screen.getByRole("button", { name: "Notifications, 1 unread" })).toBeInTheDocument();
    });

    it("does the same on Enter", async () => {
      const user = userEvent.setup();
      const { panel } = await openWith(user, [note("s1", true)], 1);

      (await within(panel).findByRole("link", { name: /Note s1/ })).focus();
      await user.keyboard("{Enter}");

      expect(api.markRead).toHaveBeenCalledTimes(1);
      expect(api.markRead).toHaveBeenCalledWith("s1");
      expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
    });

    it("does the same for a row Show older added", async () => {
      const user = userEvent.setup();
      api.fetchUnreadCount.mockResolvedValue({ unread: 1 });
      api.fetchNotifications
        .mockResolvedValueOnce({ items: [note("s1", false)], unread: 1, next_before: "c1" })
        .mockResolvedValueOnce({ items: [note("s2", true)], unread: 1, next_before: null });
      api.markRead.mockResolvedValue(null);
      renderAt("/dashboard");
      await user.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
      const panel = await screen.findByRole("dialog", { name: "Notifications" });
      await user.click(await within(panel).findByRole("button", { name: "Show older" }));

      await user.click(await within(panel).findByRole("link", { name: /Note s2/ }));

      expect(api.markRead).toHaveBeenCalledTimes(1);
      expect(api.markRead).toHaveBeenCalledWith("s2");
      expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
    });
  });

  it("draws the server's own kinds, rather than counting them and dropping them", async () => {
    // The bell drops a kind it does not know (IS-048), and the badge is the
    // server's count — so a frame that handed `/api/me/notifications`' twelve
    // kinds straight through drew "N unread" over "Nothing needs you". Found
    // by the journeys (#726); the map is `NOTE_KIND` in AppFrame.jsx.
    const user = userEvent.setup();
    api.fetchUnreadCount.mockResolvedValue({ unread: 3 });
    api.fetchNotifications.mockResolvedValue({
      items: [
        { id: "n1", kind: "session_confirmed", what: "Session 14 is on: Mon 22 Sep", meta: "1 hour ago", href: "/sessions/s1", unread: true },
        { id: "n2", kind: "member_joined", what: "Priya joined The Amberwake Accord", meta: "2 hours ago", href: "/campaigns/c1", unread: true },
        { id: "n3", kind: "ownership_offer", what: "Tomás offered you The Lantern Road", meta: "a day ago", href: "/campaigns/c3", unread: true },
      ],
      unread: 3,
    });
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications, 3 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    expect(await within(panel).findByText("Session 14 is on: Mon 22 Sep")).toBeInTheDocument();
    expect(within(panel).getByText("Priya joined The Amberwake Accord")).toBeInTheDocument();
    expect(within(panel).getByText("Tomás offered you The Lantern Road")).toBeInTheDocument();
    expect(within(panel).queryByText("Nothing needs you.")).not.toBeInTheDocument();
  });

  it("draws a failed transcription for the GM", async () => {
    // D96 moved this out of the campaign's Discord channel and into the GMs'
    // bell. Unmapped, it would be the same "1 unread · Nothing needs you".
    const user = userEvent.setup();
    api.fetchUnreadCount.mockResolvedValue({ unread: 1 });
    api.fetchNotifications.mockResolvedValue({
      items: [
        { id: "n1", kind: "transcript_failed", what: "A recording could not be transcribed · The Amberwake Accord", meta: "The Amberwake Accord · just now", href: "/sessions/s1", unread: true },
      ],
      unread: 1,
    });
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    expect(
      await within(panel).findByText("A recording could not be transcribed · The Amberwake Accord"),
    ).toBeInTheDocument();
    expect(within(panel).queryByText("Nothing needs you.")).not.toBeInTheDocument();
  });

  it("draws lane 10's reminder and the GM's two warnings", async () => {
    // #736: a reminder, and the two warnings D151 moved out of the whole
    // table's channel into the GMs' bell. Unmapped, each is "N unread ·
    // Nothing needs you" again.
    const user = userEvent.setup();
    api.fetchUnreadCount.mockResolvedValue({ unread: 3 });
    api.fetchNotifications.mockResolvedValue({
      items: [
        { id: "n1", kind: "session_reminder", what: "Tomorrow: Session 14 at 8:00 PM · You said you're in", meta: "The Amberwake Accord · just now", href: "/sessions/s1", unread: true },
        { id: "n2", kind: "session_at_risk", what: "Session 14 may be short of players · Mon 22 Sep", meta: "The Amberwake Accord · 1 hour ago", href: "/sessions/s1", unread: true },
        { id: "n3", kind: "audio_deletion_pending", what: "Session 12's recording will be deleted soon", meta: "The Amberwake Accord · a day ago", href: "/sessions/s2/review", unread: true },
      ],
      unread: 3,
    });
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications, 3 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    expect(
      await within(panel).findByText("Tomorrow: Session 14 at 8:00 PM · You said you're in"),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Session 14 may be short of players · Mon 22 Sep")).toBeInTheDocument();
    expect(within(panel).getByText("Session 12's recording will be deleted soon")).toBeInTheDocument();
  });

  it("draws lane 7's kinds — discussions, and the GM's safety row", async () => {
    // The same trap again: five kinds the server learned in lane 7, which the
    // badge would have counted and the list dropped.
    const user = userEvent.setup();
    api.fetchUnreadCount.mockResolvedValue({ unread: 5 });
    api.fetchNotifications.mockResolvedValue({
      items: [
        { id: "n1", kind: "thread_started", what: "Priya asked you something: Can I bring a guest?", meta: "just now", href: "/campaigns/c1/discussions/t1", unread: true },
        { id: "n2", kind: "thread_reply", what: "Dana replied to Can I bring a guest?", meta: "just now", href: "/campaigns/c1/discussions/t1#post-p2", unread: true },
        { id: "n3", kind: "rumour_decided", what: "Confirmed: Someone saw Quill at the assay office", meta: "1 hour ago", href: "/campaigns/c1/discussions/t2", unread: true },
        { id: "n4", kind: "thread_widened", what: "More people can see Ossian’s debt now", meta: "2 hours ago", href: "/campaigns/c1/discussions/t3", unread: true },
        { id: "n5", kind: "safety_waiting", what: "Something is waiting in Table rules & safety", meta: "today", href: "/campaigns/c1/safety", unread: true },
      ],
      unread: 5,
    });
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications, 5 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    for (const what of [
      "Priya asked you something: Can I bring a guest?",
      "Dana replied to Can I bring a guest?",
      "Confirmed: Someone saw Quill at the assay office",
      "More people can see Ossian’s debt now",
      "Something is waiting in Table rules & safety",
    ]) {
      expect(await within(panel).findByText(what)).toBeInTheDocument();
    }
  });

  it("has a bell entry for every kind the server sends", () => {
    // The server's `NotificationKind` (webapp/backend/app/models/notification.py).
    // A kind added there and not here is the J2 bug waiting to happen, so a
    // new kind fails this test until it has an entry — and the file below is
    // read too, where it is on disk (CI checks out the whole repository).
    const SERVER_KINDS = [
      "session_scheduled",
      "session_confirmed",
      "session_cancelled",
      "vote_opened",
      "rsvp_requested",
      "transcript_ready",
      "summary_ready",
      "wiki_suggestions",
      "member_joined",
      "ownership_offer",
      "ownership_answered",
      "calendar_invite",
      "transcript_failed",
      "safety_waiting",
      "thread_started",
      "thread_reply",
      "rumour_decided",
      "thread_widened",
      "server_ownership_offer",
      "campaign_handed_on",
      "session_reminder",
      "session_at_risk",
      "audio_deletion_pending",
      "feedback_requested",
      "reveal_taken_back",
      "level_waiting",
      "campaign_invitation",
      "backup_failed",
      "erasure_finished",
      "erasure_incomplete",
      "vote_undecided",
    ];
    for (const kind of SERVER_KINDS) {
      expect(NOTE_KIND[kind], kind).toBeDefined();
      expect(NOTE_ICON[NOTE_KIND[kind]], kind).toBeDefined();
    }
  });

  const MODEL = resolve(process.cwd(), "../backend/app/models/notification.py");
  it.runIf(existsSync(MODEL))("agrees with the server's own list of kinds", () => {
    const src = readFileSync(MODEL, "utf8");
    const body = src.slice(src.indexOf("class NotificationKind"));
    const block = body.slice(0, body.indexOf("\nclass ", 1));
    const kinds = [...block.matchAll(/^\s+(\w+) = "(\w+)"/gm)].map((m) => m[2]);
    expect(kinds.length).toBeGreaterThan(10);
    for (const kind of kinds) expect(NOTE_KIND[kind], kind).toBeDefined();
  });

  it("still drops a kind nobody has heard of", async () => {
    const user = userEvent.setup();
    api.fetchUnreadCount.mockResolvedValue({ unread: 1 });
    api.fetchNotifications.mockResolvedValue({
      items: [{ id: "n1", kind: "weather", what: "It is raining", meta: "now", href: "/w", unread: true }],
      unread: 1,
    });
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    const panel = await screen.findByRole("dialog", { name: "Notifications" });
    expect(within(panel).queryByText("It is raining")).not.toBeInTheDocument();
  });

  describe("Show older (#1000)", () => {
    const page = (from, n, next) => ({
      items: Array.from({ length: n }, (_, i) => ({
        id: `n${from + i}`,
        kind: "vote",
        what: `Note ${from + i}`,
        meta: "a while ago",
        href: `/sessions/s${from + i}`,
        unread: false,
      })),
      unread: 2,
      next_before: next,
    });
    const openBell = async (user) => {
      api.fetchUnreadCount.mockResolvedValue({ unread: 2 });
      renderAt("/dashboard");
      await user.click(await screen.findByRole("button", { name: "Notifications, 2 unread" }));
      return screen.findByRole("dialog", { name: "Notifications" });
    };

    it("appends the next twenty with the cursor and moves focus to the first new row", async () => {
      const user = userEvent.setup();
      api.fetchNotifications
        .mockResolvedValueOnce(page(1, 20, "c20"))
        .mockResolvedValueOnce(page(21, 5, null));
      const panel = await openBell(user);
      await within(panel).findByText("Note 20");

      await user.click(within(panel).getByRole("button", { name: "Show older" }));
      expect(api.fetchNotifications).toHaveBeenLastCalledWith({ limit: 20, before: "c20" });
      expect(await within(panel).findByText("Note 25")).toBeInTheDocument();
      expect(within(panel).getByText("Note 1")).toBeInTheDocument();
      expect(within(panel).getAllByRole("listitem")).toHaveLength(25);
      expect(within(panel).getByRole("link", { name: /Note 21/ })).toHaveFocus();
      // Nothing older is left, so the button goes.
      expect(within(panel).queryByRole("button", { name: /Show older|Loading/ })).not.toBeInTheDocument();
    });

    it("has no button when the server says there is nothing older", async () => {
      const user = userEvent.setup();
      api.fetchNotifications.mockResolvedValue(page(1, 3, null));
      const panel = await openBell(user);
      await within(panel).findByText("Note 3");
      expect(within(panel).queryByRole("button", { name: "Show older" })).not.toBeInTheDocument();
    });

    it("is disabled and says Loading… while the older rows are on their way", async () => {
      const user = userEvent.setup();
      let release;
      api.fetchNotifications
        .mockResolvedValueOnce(page(1, 20, "c20"))
        .mockReturnValueOnce(new Promise((r) => (release = r)));
      const panel = await openBell(user);
      await user.click(await within(panel).findByRole("button", { name: "Show older" }));
      const busy = await within(panel).findByRole("button", { name: "Loading…" });
      expect(busy).toHaveAttribute("aria-busy", "true");
      await user.click(busy);
      expect(api.fetchNotifications).toHaveBeenCalledTimes(2);
      await act(async () => release(page(21, 1, null)));
      expect(await within(panel).findByText("Note 21")).toBeInTheDocument();
    });

    it("says so when the older rows did not come, and keeps the button", async () => {
      const user = userEvent.setup();
      api.fetchNotifications
        .mockResolvedValueOnce(page(1, 20, "c20"))
        .mockRejectedValueOnce(new Error("down"))
        .mockResolvedValueOnce(page(21, 2, null));
      const panel = await openBell(user);
      await user.click(await within(panel).findByRole("button", { name: "Show older" }));
      expect(await within(panel).findByRole("alert")).toHaveTextContent(
        "Wayside Table couldn’t load the older notifications. Select Show older to try again.",
      );
      expect(within(panel).getByText("Note 20")).toBeInTheDocument();
      await user.click(within(panel).getByRole("button", { name: "Show older" }));
      expect(await within(panel).findByText("Note 22")).toBeInTheDocument();
      expect(within(panel).queryByRole("alert")).not.toBeInTheDocument();
    });

    it("goes back to the newest twenty when the bell is closed and reopened", async () => {
      const user = userEvent.setup();
      api.fetchNotifications
        .mockResolvedValueOnce(page(1, 20, "c20"))
        .mockResolvedValueOnce(page(21, 5, null))
        .mockResolvedValueOnce(page(1, 20, "c20"));
      let panel = await openBell(user);
      await user.click(await within(panel).findByRole("button", { name: "Show older" }));
      await within(panel).findByText("Note 25");

      await user.click(screen.getByRole("button", { name: /^Notifications/ }));
      await user.click(screen.getByRole("button", { name: /^Notifications/ }));
      panel = await screen.findByRole("dialog", { name: "Notifications" });
      await within(panel).findByText("Note 20");
      expect(within(panel).queryByText("Note 25")).not.toBeInTheDocument();
      expect(within(panel).getByRole("button", { name: "Show older" })).toBeInTheDocument();
      expect(api.fetchNotifications).toHaveBeenLastCalledWith({ limit: 20 });
    });

    it("still marks an appended row read", async () => {
      const user = userEvent.setup();
      const second = page(21, 1, null);
      second.items[0].unread = true;
      api.fetchNotifications.mockResolvedValueOnce(page(1, 20, "c20")).mockResolvedValueOnce(second);
      api.markRead.mockResolvedValue(null);
      const panel = await openBell(user);
      await user.click(await within(panel).findByRole("button", { name: "Show older" }));
      await user.click(await within(panel).findByRole("button", { name: /Mark as read: Note 21/ }));
      expect(api.markRead).toHaveBeenCalledWith("n21");
    });
  });

  it("says it did not load, but only once somebody has asked", async () => {
    const user = userEvent.setup();
    api.fetchNotifications.mockImplementation(notFound);
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Notifications" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wayside Table couldn’t load your notifications.");
  });
});

describe("the account menu", () => {
  it("opens on the disc and offers the way out", async () => {
    const user = userEvent.setup();
    api.user.value = { ...api.user.value, is_admin: true, pronouns: "she/her" };
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Your account" }));
    const menu = screen.getByRole("menu", { name: "Account" });
    // The identity block sits outside the menu role (#745) — it is a
    // heading, not something to choose — but still inside the account
    // menu's own box (`menu`'s parent, not the dashboard's Contents rail,
    // which happens to head itself with the same name).
    const box = menu.parentElement;
    expect(within(box).getByText("Dana Whitlock")).toBeInTheDocument();
    expect(within(box).getByText("she/her")).toBeInTheDocument();
    expect(within(menu).queryByText("Dana Whitlock")).not.toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: "Profile" })).toHaveAttribute("href", "/profile");
    expect(within(menu).getByRole("menuitem", { name: "Help" })).toHaveAttribute("href", "/help");
    expect(within(menu).getByRole("menuitem", { name: "Accessibility" })).toHaveAttribute("href", "/accessibility");
    expect(within(menu).getByRole("menuitem", { name: "Admin" })).toHaveAttribute("href", "/admin");
    expect(within(menu).getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  });

  // #1163: signed out means the server said so. Any failure leaves you here,
  // signed in, and says so; nothing falls back to a GET.
  it.each([
    ["rejects", () => vi.fn().mockRejectedValue(new TypeError("Failed to fetch"))],
    [
      "is refused (403)",
      () => vi.fn().mockResolvedValue({ ok: false, status: 403, json: async () => ({ detail: "no" }) }),
    ],
    [
      "fails (500)",
      () => vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({ detail: "boom" }) }),
    ],
  ])("keeps you signed in and says so when the sign-out request %s", async (_name, makeFetch) => {
    const user = userEvent.setup();
    const fetchMock = makeFetch();
    vi.stubGlobal("fetch", fetchMock);
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Your account" }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Wayside Table couldn’t sign you out. Try again.");
    const calls = fetchMock.mock.calls.filter(([url]) => String(url).includes("/auth/logout"));
    expect(calls).toHaveLength(1);
    expect(calls[0][1].method).toBe("POST");
    // Still the signed-in frame: the account control is there.
    expect(screen.getByRole("button", { name: "Your account" })).toBeInTheDocument();
  });

  it("offers Admin to nobody else", async () => {
    const user = userEvent.setup();
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Your account" }));
    const menu = screen.getByRole("menu", { name: "Account" });
    expect(within(menu).queryByRole("menuitem", { name: "Admin" })).not.toBeInTheDocument();
  });

  it("carries the three-way theme choice", async () => {
    const user = userEvent.setup();
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Your account" }));
    const menu = screen.getByRole("menu", { name: "Account" });
    await user.click(within(menu).getByRole("menuitemradio", { name: "Light" }));
    await waitFor(() => expect(document.documentElement).toHaveAttribute("data-mode", "light"));
  });
});

/* #1726: a recording belongs to the device, so every page says it is running. */
describe("this device's recording, on another page", () => {
  const MINE = { sessionId: "s14", label: "Session 14", status: "recording", since: Date.now() };
  const barAt = async (path) => {
    renderAt(path);
    return waitFor(() => {
      const el = liveBar();
      expect(el).not.toBeNull();
      return el;
    });
  };

  it("is on the bar with its clock, outside any campaign, and leads back", async () => {
    recorder.status = { ...MINE, since: Date.now() - 65_000 };
    const bar = await barAt("/dashboard");
    expect(bar).toHaveTextContent(/Session 14 · recording from a microphone\s*0:01:0\d/);
    expect(within(bar).getByRole("link", { name: /Back to the recording/ })).toHaveAttribute(
      "href",
      "/sessions/s14#recording",
    );
  });

  it.each([
    ["the recording isn’t being saved", { problem: true }],
    ["sending the end of the recording", { status: "stopping" }],
    ["the end of the recording isn’t sent", { status: "stopping", problem: true }],
    ["the recording on this device stopped", { status: "idle", stopped: true }],
    ["the recording on this device stopped", { status: "idle", stopped: true, problem: true }],
    ["the microphone is muted", { muted: true }],
  ])("says %s", async (words, change) => {
    recorder.status = { ...MINE, ...change };
    const bar = await barAt("/dashboard");
    expect(bar).toHaveTextContent(`Session 14 · ${words}`);
    expect(within(bar).getByRole("link", { name: /Open the recording/ })).toBeInTheDocument();
  });

  it("leaves the bar alone while its own panel is on screen", async () => {
    recorder.status = { ...MINE, watched: true };
    renderAt("/dashboard");
    await screen.findByText("Home page");
    expect(liveBar()).toBeNull();
  });

  it.each([
    ["recording", "This device is recording Session 14. Stop the recording before you sign out."],
    ["stopping", "This device is still sending the recording of Session 14. Sign out when it’s done."],
  ])("holds a sign-out while it is %s, and says why", async (status, words) => {
    recorder.status = { ...MINE, status };
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderAt("/dashboard");
    await user.click(await screen.findByRole("button", { name: "Your account" }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(words);
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("/auth/logout"))).toEqual([]);
  });

  it("lets a sign-out through when the end was refused, since waiting can't help", async () => {
    recorder.status = { ...MINE, status: "stopping", problem: true };
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({ detail: "boom" }) });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderAt("/dashboard");
    await user.click(await screen.findByRole("button", { name: "Your account" }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));
    await screen.findByText("Wayside Table couldn’t sign you out. Try again.");
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/auth/logout"))).toBe(true);
  });
});

describe("the live bar", () => {
  it("is there when a session is in progress and the bot is recording", async () => {
    api.fetchCampaignLive.mockResolvedValue({
      session: { id: "s1", number: 14, title: "The ferry", status: "in_progress", started_at: "2026-09-21T20:04:00Z" },
      recording: { state: "recording", since: new Date(Date.now() - 3600_000).toISOString() },
    });
    renderAt("/campaigns/c1");

    const bar = await waitFor(() => {
      const el = liveBar();
      expect(el).not.toBeNull();
      return el;
    });
    expect(bar).toHaveTextContent("Session 14 · recording");
    expect(within(bar).getByRole("link", { name: /Back to the table/ })).toHaveAttribute(
      "href",
      "/sessions/s1/table",
    );
  });

  it("says the session is in progress and nothing is being recorded", async () => {
    api.fetchCampaignLive.mockResolvedValue({
      session: { id: "s1", number: 14, status: "in_progress", started_at: "2026-09-21T20:04:00Z" },
      recording: { state: "none" },
    });
    renderAt("/campaigns/c1");

    const bar = await waitFor(() => {
      const el = liveBar();
      expect(el).not.toBeNull();
      return el;
    });
    expect(bar).toHaveTextContent("not being recorded");
    expect(bar).toHaveTextContent(/Start the bot from the table/);
  });

  it("doesn’t tell a player to start the bot (#1757)", async () => {
    api.fetchCampaignLive.mockResolvedValue({
      session: { id: "s1", number: 14, status: "in_progress", started_at: "2026-09-21T20:04:00Z" },
      recording: { state: "none" },
    });
    renderAt("/campaigns/c2");

    await waitFor(() => expect(liveBar()).not.toBeNull());
    expect(liveBar()).toHaveTextContent(/In progress since/);
    expect(liveBar()).not.toHaveTextContent(/Start the bot/);
  });

  it("tells a player too that a microphone is recording (#1757)", async () => {
    api.fetchCampaignLive.mockResolvedValue({
      session: { id: "s1", number: 14, status: "in_progress", started_at: "2026-09-21T20:04:00Z" },
      recording: { state: "mic", since: "2026-09-21T20:05:00Z" },
    });
    renderAt("/campaigns/c2");

    await waitFor(() => expect(liveBar()).not.toBeNull());
    expect(liveBar()).not.toHaveTextContent("not being recorded");
    expect(liveBar()).toHaveTextContent(/recording/);
  });

  it("is not there when nothing is happening", async () => {
    renderAt("/campaigns/c1");

    expect(await screen.findByText("This week page")).toBeInTheDocument();
    await waitFor(() => expect(api.fetchCampaignLive).toHaveBeenCalled());
    expect(liveBar()).toBeNull();
  });

  // Never in Table mode (SH-6, IS-309): Table mode is a frame of its own now
  // (D111, lane 5) and never renders inside this one, so there is nothing
  // here to hide. `pages/table/TableMode.test.jsx` holds it: no live bar, no
  // Contents, no footer.

  it("does not fail the frame when /live is not there", async () => {
    api.fetchCampaignLive.mockImplementation(notFound);
    renderAt("/campaigns/c1");

    expect(await screen.findByText("This week page")).toBeInTheDocument();
    expect(liveBar()).toBeNull();
  });
});

describe("the phone's Contents sheet", () => {
  it("opens from the bar's Contents button, with the account menu in it", async () => {
    const user = userEvent.setup();
    renderAt("/campaigns/c1");

    const button = await screen.findByRole("button", { name: "Contents" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await user.click(button);

    const navs = screen.getAllByRole("navigation", { name: "Contents" });
    expect(navs).toHaveLength(2);
    const sheet = navs[1];
    expect(within(sheet).getByRole("link", { name: "Sessions" })).toBeInTheDocument();
    // SH-4: there is no identity disc in the phone bar, so the sheet carries
    // the account menu instead.
    expect(within(sheet).getByText("Dana Whitlock")).toBeInTheDocument();
    expect(within(sheet).getByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(within(sheet).getByRole("radiogroup")).toBeInTheDocument();
  });

  it("closes when a row in it is followed", async () => {
    // Every row in the sheet is a door, and the sheet is the *only* way to
    // reach one on a phone — so leaving it open over the page it just opened
    // covers the whole screen with the thing you used to get there. J0b found
    // it (#727); `ContentsSheet` cannot fix it itself, because `/design` draws
    // it with no router at all.
    const user = userEvent.setup();
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Contents" }));
    const sheet = screen.getAllByRole("navigation", { name: "Contents" })[1];
    await user.click(within(sheet).getByRole("link", { name: "Profile" }));

    expect(await screen.findByText("Profile page")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryAllByRole("navigation", { name: "Contents" })).toHaveLength(1),
    );
  });

  it("closes on Escape", async () => {
    const user = userEvent.setup();
    renderAt("/dashboard");

    await user.click(await screen.findByRole("button", { name: "Contents" }));
    expect(screen.getAllByRole("navigation", { name: "Contents" })).toHaveLength(2);

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.getAllByRole("navigation", { name: "Contents" })).toHaveLength(1),
    );
  });
});

describe("the pages inside it", () => {
  it("keeps the old pages' own look: no base-type class above the Outlet", async () => {
    renderAt("/dashboard");
    await screen.findByText("Home page");

    const main = document.querySelector(".book__main");
    expect(main.closest(".qb")).toBeNull();
    // …and the colour the layout div it replaced used to give them.
    expect(main.firstElementChild).toHaveClass("bg-white", "dark:bg-gray-950");
  });

  it("puts the base type on the chrome instead", async () => {
    renderAt("/dashboard");
    await screen.findByText("Home page");

    expect(screen.getByRole("banner")).toHaveClass("qb");
    expect(rail()).toHaveClass("qb");
    expect(screen.getByRole("contentinfo")).toHaveClass("qb");
  });

  it("knows /campaigns/new is a page and not a campaign called “new”", async () => {
    renderAt("/campaigns/new");

    expect(await screen.findByText("New campaign page")).toBeInTheDocument();
    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumb).getByRole("link", { name: "Home" })).toHaveAttribute("href", "/dashboard");
    expect(within(crumb).getByText("New campaign")).toHaveAttribute("aria-current", "page");
    // Home's Contents, not a campaign's — and nothing asked about a campaign
    // that does not exist.
    expect(within(rail()).getByRole("link", { name: /Needs you/ })).toBeInTheDocument();
    expect(api.fetchCampaignLive).not.toHaveBeenCalled();
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  // Editing one is a page of its own (`SE-011`), so it is a step of its own in
  // the trail — and the session is named by its number (#760, D86).
  it("gives editing a session its own step in the trail", async () => {
    renderAt("/sessions/s-14/edit");

    expect(await screen.findByText("Session form")).toBeInTheDocument();
    const crumb = await crumbToCampaign();
    expect(within(crumb).getByRole("link", { name: "Session 14" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
    expect(within(crumb).getByText("Editing it")).toHaveAttribute("aria-current", "page");
    // Under Sessions, as the session page itself is (#730).
    expect(within(crumb).getByRole("link", { name: "Sessions" })).toHaveAttribute(
      "href",
      "/campaigns/c1/sessions",
    );
  });

  // A played session's Review tab is its own address (D27), so it is a step
  // of its own, under the session — and the tab says which page it is.
  it("gives a played session's Review tab its own step in the trail, and its title", async () => {
    renderAt("/sessions/s-14/review");

    expect(await screen.findByText("Session page")).toBeInTheDocument();
    const crumb = await crumbToCampaign();
    expect(within(crumb).getByRole("link", { name: "Session 14" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
    expect(within(crumb).getByText("Review")).toHaveAttribute("aria-current", "page");
    expect(within(rail()).getByRole("link", { name: /^Sessions/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await waitFor(() =>
      expect(document.title).toBe("Session 14 · Review · The Amberwake Accord · Wayside Table"),
    );
  });

  it("names the session in the Contents, under Sessions (#760, D86)", async () => {
    renderAt("/sessions/s-14/edit");
    await crumbToCampaign();

    // Sessions is where a session's pages are, and the rail says which one.
    const sessions = within(rail()).getByRole("link", { name: /^Sessions/ });
    expect(sessions).toHaveAttribute("aria-current", "page");
    expect(rail().querySelector(".toc--sub")).toHaveTextContent("Session 14");
    // The title is not the short name: it stays on the page, out of the chrome.
    expect(rail()).not.toHaveTextContent("The Amberwake Council");
  });

  it("titles the tab by the session's number, the page and the campaign", async () => {
    renderAt("/sessions/s-14/edit");
    await crumbToCampaign();

    await waitFor(() =>
      expect(document.title).toBe("Session 14 · Editing it · The Amberwake Accord · Wayside Table"),
    );
  });

  /* ── The session page's place (#730, lane 4) ──────────────────────────── */

  it("puts the session under Sessions in the crumb, named by its number (D86)", async () => {
    renderAt("/sessions/s-14");

    expect(await screen.findByText("Session page")).toBeInTheDocument();
    const crumb = await crumbToCampaign();
    // The Amberwake Accord › Sessions › Session 14 — Sessions a door back to
    // the list, the session the page you are on.
    expect(within(crumb).getByRole("link", { name: "Sessions" })).toHaveAttribute(
      "href",
      "/campaigns/c1/sessions",
    );
    await waitFor(() =>
      expect(within(crumb).getByText("Session 14")).toHaveAttribute("aria-current", "page"),
    );
  });

  it("hangs the session's own headings under Sessions, headed by its number", async () => {
    renderAt("/sessions/s-14");
    await crumbToCampaign();

    const sub = await waitFor(() => {
      const list = rail().querySelector(".toc--sub");
      expect(list).toHaveTextContent("Times to vote on");
      return list;
    });
    expect(sub).toHaveTextContent("Session 14");
    expect(within(sub).getByRole("link", { name: "Times to vote on" })).toHaveAttribute(
      "href",
      "/sessions/s-14#times",
    );
    expect(within(sub).getByRole("link", { name: "Who is in" })).toHaveAttribute(
      "href",
      "/sessions/s-14#who",
    );
    expect(within(sub).getByRole("link", { name: "Notes" })).toBeInTheDocument();
    // Sessions is the entry you are inside, and the first heading is where a
    // page read from the top is.
    expect(within(rail()).getByRole("link", { name: /^Sessions/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(sub).getByRole("link", { name: "Times to vote on" })).toHaveAttribute(
      "aria-current",
      "location",
    );
  });

  // The GM's Review tab is its own address (D27), so its headings are places
  // on it — not jumps back to the Read tab they would otherwise land on.
  it("keeps a heading on the Review tab on the Review tab", async () => {
    renderAt("/sessions/s-14/review");
    await crumbToCampaign();

    const sub = await waitFor(() => {
      const list = rail().querySelector(".toc--sub");
      expect(list).toHaveTextContent("Times to vote on");
      return list;
    });
    expect(within(sub).getByRole("link", { name: "Times to vote on" })).toHaveAttribute(
      "href",
      "/sessions/s-14/review#times",
    );
    expect(within(sub).getByRole("link", { name: "Notes" })).toHaveAttribute(
      "href",
      "/sessions/s-14/review#notes",
    );
  });

  it("follows the vote email's old #vote to Times to vote on", async () => {
    // `notification_service.py` has linked to `#vote` since before the page
    // had sections, and those links are in people's inboxes.
    renderAt("/sessions/s-14#vote");
    await crumbToCampaign();

    await waitFor(() =>
      expect(
        within(rail().querySelector(".toc--sub")).getByRole("link", { name: "Times to vote on" }),
      ).toHaveAttribute("aria-current", "location"),
    );
  });

  it("titles the session page's tab by its number and campaign, not by Sessions", async () => {
    renderAt("/sessions/s-14");
    await crumbToCampaign();

    await waitFor(() =>
      expect(document.title).toBe("Session 14 · The Amberwake Accord · Wayside Table"),
    );
  });

  it("falls back to the title for a session with no number to show", async () => {
    renderAt("/sessions/s-unnumbered/edit");

    const crumb = await crumbToCampaign();
    expect(within(crumb).getByRole("link", { name: "The Salt Marshal" })).toHaveAttribute(
      "href",
      "/sessions/s-unnumbered",
    );
  });

  it("keeps every route under the frame working", async () => {
    renderAt("/profile");
    expect(await screen.findByText("Profile page")).toBeInTheDocument();
    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(crumb).getByRole("link", { name: "Home" })).toHaveAttribute("href", "/dashboard");
    // Home › You › Profile: "You" is a place, not a door — Profile is the You
    // index, so there is nothing for it to link to (D21).
    expect(within(crumb).getByText("You")).toBeInTheDocument();
    expect(within(crumb).getByText("Profile")).toHaveAttribute("aria-current", "page");
  });
});

/* ── You (lane 1b, #727) ──────────────────────────────────────────────────── */

describe("the You group", () => {
  it("is in the Contents only while you are on one of its pages", async () => {
    renderAt("/dashboard");
    await screen.findByText("Home page");
    // The desktop rail deliberately has no standing You group: the identity
    // disc is two inches away on every page.
    expect(within(rail()).queryByRole("link", { name: "Profile" })).toBeNull();

    renderAt("/profile");
    await screen.findByText("Profile page");
    const tocs = screen.getAllByRole("navigation", { name: "Contents" });
    expect(within(tocs[tocs.length - 1]).getByRole("link", { name: "Profile" })).toBeInTheDocument();
  });

  it("hangs Profile's sections under it, with the one in view marked", async () => {
    renderAt("/profile#p-cal");
    await screen.findByText("Profile page");

    const toc = screen.getAllByRole("navigation", { name: "Contents" }).pop();
    const calendar = within(toc).getByRole("link", { name: "Calendar" });
    expect(calendar).toHaveAttribute("href", "/profile#p-cal");
    // "location", not "page": it is a place inside the page you are on.
    expect(calendar).toHaveAttribute("aria-current", "location");
    expect(within(toc).getByRole("link", { name: "When you can play" })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it("lands the bell's old /profile#notifications on the Notifications section", async () => {
    // The bell's panel has linked there since #655 and the address is in
    // people's history, so the fragment still names a section.
    renderAt("/profile#notifications");
    await screen.findByText("Profile page");

    const toc = screen.getAllByRole("navigation", { name: "Contents" }).pop();
    expect(within(toc).getByRole("link", { name: "Notifications" })).toHaveAttribute(
      "aria-current",
      "location",
    );
  });

  it("puts the standalone Notifications page inside Profile, at its section", async () => {
    // `/profile/notifications` is that section drawn as a page, so the
    // Contents says where it reads as being rather than inventing a chapter.
    renderAt("/profile/notifications");
    await screen.findByText("Notifications page");

    const toc = screen.getAllByRole("navigation", { name: "Contents" }).pop();
    expect(within(toc).getByRole("link", { name: "Profile" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(within(toc).getByRole("link", { name: "Notifications" })).toHaveAttribute(
      "aria-current",
      "location",
    );
  });
});

describe("an add-on's pages (#1143)", () => {
  it("are in the account menu, and in the phone's sheet", async () => {
    api.fetchAddon.mockResolvedValue({
      pages: [
        { slot: "account", path: "things", label: "Your things" },
        { slot: "admin", path: "all-things", label: "Everyone’s things" },
      ],
    });
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");

    await user.click(screen.getByRole("button", { name: "Contents" }));
    const sheet = screen.getAllByRole("navigation", { name: "Contents" })[1];
    expect(await within(sheet).findByRole("link", { name: "Your things" })).toHaveAttribute("href", "/addon/things");
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Your account" }));
    const menu = await screen.findByRole("menu", { name: "Account" });
    expect(within(menu).getByRole("menuitem", { name: "Your things" })).toHaveAttribute("href", "/addon/things");
    expect(within(menu).queryByRole("menuitem", { name: "Everyone’s things" })).toBeNull();
  });
});

describe("Plan & billing", () => {
  it("is nowhere at all on a self-hosted instance", async () => {
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");

    await user.click(screen.getByRole("button", { name: "Your account" }));
    const menu = await screen.findByRole("menu", { name: "Account" });
    expect(within(menu).queryByRole("menuitem", { name: "Plan & billing" })).toBeNull();
    expect(within(menu).getByRole("menuitem", { name: "Profile" })).toBeInTheDocument();
  });

  it("appears in the account menu when the instance is hosted", async () => {
    api.fetchMyPlan.mockResolvedValue({ hosted: true });
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");

    await user.click(screen.getByRole("button", { name: "Your account" }));
    const menu = await screen.findByRole("menu", { name: "Account" });
    const row = await within(menu).findByRole("menuitem", { name: "Plan & billing" });
    // The page is at /profile/plan; `AccountMenu`'s own `billing` prop points
    // at /billing, which is why the row is passed in rather than switched on.
    expect(row).toHaveAttribute("href", "/profile/plan");
  });

  it("appears in the phone's Contents sheet too, on the same answer", async () => {
    api.fetchMyPlan.mockResolvedValue({ hosted: true });
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");

    await user.click(await screen.findByRole("button", { name: "Contents" }));
    const sheet = screen.getAllByRole("navigation", { name: "Contents" })[1];
    expect(
      await within(sheet).findByRole("link", { name: "Plan & billing" }),
    ).toHaveAttribute("href", "/profile/plan");
  });

  it("does not light Profile up for the plan page a self-hoster typed", async () => {
    // Profile is current for `/profile/notifications`, which is one of its
    // sections drawn as a page; `/profile/plan` is not one of them, and with
    // no billing entry to match it exactly there would otherwise be nothing
    // to stop the prefix claiming it.
    renderAt("/profile/plan");
    await screen.findByText("Plan page");

    const toc = screen.getAllByRole("navigation", { name: "Contents" }).pop();
    expect(within(toc).getByRole("link", { name: "Profile" })).not.toHaveAttribute(
      "aria-current",
    );
  });

  it("does not ask the page to exist when nothing answers", async () => {
    // A frame is on every screen, so a failed optional call is silence.
    // `mockImplementation`, not `mockRejectedValue(notFound())`: the latter
    // builds the rejected promise at setup time, and if nothing awaits it in
    // that tick vitest reports an unhandled rejection.
    api.fetchMyPlan.mockImplementation(notFound);
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");

    await user.click(screen.getByRole("button", { name: "Your account" }));
    const menu = await screen.findByRole("menu", { name: "Account" });
    expect(within(menu).queryByRole("menuitem", { name: "Plan & billing" })).toBeNull();
  });
});

/* ── The Contents keeps up (B11) ──────────────────────────────────────────── */

describe("the Contents keeps up with this tab", () => {
  const MADE = {
    id: "c9",
    name: "The Tidewater Accord",
    game_system: "Mothership",
    my_role: "gm",
    is_owner: true,
  };

  afterEach(() => {
    vi.unstubAllGlobals();
    clearApiCache();
  });

  // J1 walked round this for a lane: the list was read once per app load, so
  // a campaign made in this tab was missing from the rail until a reload.
  it("lists a campaign made in this tab as soon as you are somewhere else", async () => {
    const router = renderAt("/campaigns/new");
    await screen.findByText("New campaign page");
    await waitFor(() => within(rail()).getByRole("link", { name: /The Amberwake Accord/ }));
    expect(within(rail()).queryByRole("link", { name: /The Tidewater Accord/ })).toBeNull();

    // What New campaign does: make it, then go Home.
    api.fetchCampaigns.mockResolvedValue([MADE, RUNS, PLAYS]);
    await act(() => router.navigate("/dashboard"));

    expect(
      await within(rail()).findByRole("link", { name: /The Tidewater Accord/ }),
    ).toHaveAttribute("href", "/campaigns/c9");
  });

  // A rename in Settings changes the list without going anywhere.
  it("reads the list again after a write that changes it, without a navigation", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    renderAt("/campaigns/c1");
    await waitFor(() => within(rail()).getByText("The Amberwake Accord"));

    api.fetchCampaigns.mockResolvedValue([{ ...RUNS, name: "The Amberwake Compact" }, PLAYS]);
    await act(() => request("/api/campaigns/c1", { method: "PATCH", body: "{}" }));

    expect(await within(rail()).findByText("The Amberwake Compact")).toBeInTheDocument();
  });

  it("does not read it again after a write that cannot change it", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    renderAt("/campaigns/c1");
    await waitFor(() => within(rail()).getByText("The Amberwake Accord"));
    const asked = api.fetchCampaigns.mock.calls.length;

    await act(() => request("/api/campaigns/c1/lore", { method: "POST", body: "{}" }));
    // A write the list ignores gives the frame nothing to re-render for, so
    // there is no later moment to wait for: the answer is now.
    expect(api.fetchCampaigns.mock.calls.length).toBe(asked);
  });
});

/* ── Needs you keeps up (R1-1, #727) ──────────────────────────────────────── */

describe("the count beside Needs you keeps up with this tab", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    clearApiCache();
  });

  const needsLink = () => within(rail()).getByRole("link", { name: /Needs you/ });

  // The owner's report: they voted, and the count stayed where it was, "even
  // switching to other pages" — it was read once per app load.
  it("drops after a vote, by the time you are back Home", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    const router = renderAt("/dashboard");
    await waitFor(() => expect(needsLink()).toHaveTextContent("2"));

    await act(() => router.navigate("/sessions/s1"));
    await screen.findByText("Session page");
    api.fetchAttention.mockResolvedValue({ items: [{ kind: "rsvp" }] });
    await act(() => request("/api/sessions/s1/timeslots/t1/vote", { method: "PUT", body: "{}" }));
    await act(() => router.navigate("/dashboard"));

    await screen.findByText("Home page");
    await waitFor(() => expect(needsLink()).toHaveTextContent("1"));
  });

  it("drops without a navigation when the answer is given on the page you are on", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    renderAt("/dashboard");
    await waitFor(() => expect(needsLink()).toHaveTextContent("2"));

    api.fetchAttention.mockResolvedValue({ items: [{ kind: "vote" }] });
    await act(() => request("/api/sessions/s1/rsvp", { method: "PUT", body: "{}" }));

    await waitFor(() => expect(needsLink()).toHaveTextContent("1"));
  });

  it("goes when the last thing is answered", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    renderAt("/dashboard");
    await waitFor(() => expect(needsLink()).toHaveTextContent("2"));

    api.fetchAttention.mockResolvedValue({ items: [] });
    await act(() => request("/api/sessions/s1/approve", { method: "POST" }));

    await waitFor(() => expect(needsLink()).not.toHaveTextContent(/\d/));
  });

  it("is not asked again for a note's autosave", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    renderAt("/dashboard");
    await waitFor(() => expect(needsLink()).toHaveTextContent("2"));
    const asked = api.fetchAttention.mock.calls.length;

    await act(() => request("/api/sessions/s1/notes/gm", { method: "PUT", body: "{}" }));
    expect(api.fetchAttention.mock.calls.length).toBe(asked);
  });
});

/* ── Skip to the page, and focus that follows a navigation (#780) ─────────── */

describe("the keyboard's way through the frame", () => {
  it("offers the skip link as the first Tab, and it lands in the page", async () => {
    const user = userEvent.setup();
    renderAt("/dashboard");
    await screen.findByText("Home page");

    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to the page" });
    expect(skip).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("moves focus into the new page when a Contents entry is followed", async () => {
    const user = userEvent.setup();
    renderAt("/campaigns/c1");
    const link = await waitFor(() => within(rail()).getByRole("link", { name: "Highlights" }));
    await user.click(link);

    await screen.findByText("Highlights page");
    // The stub pages draw no heading, so the place held is the top of the
    // page itself — never the rail entry that was pressed.
    await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
  });

  it("leaves focus alone on the first load", async () => {
    renderAt("/campaigns/c1");
    await screen.findByText("This week page");
    expect(screen.getByRole("main")).not.toHaveFocus();
  });
});

/* ── The browser tab's title (#796, WCAG 2.4.2) ───────────────────────────── */

describe("the browser tab's title", () => {
  it("names Home, plain, before anything else has a name to add", async () => {
    renderAt("/dashboard");
    await screen.findByText("Home page");
    expect(document.title).toBe("Home · Wayside Table");
  });

  it("names This week under the campaign it belongs to", async () => {
    renderAt("/campaigns/c1");
    await screen.findByText("This week page");
    await crumbToCampaign();
    expect(document.title).toBe("This week · The Amberwake Accord · Wayside Table");
  });

  it("names Sessions the same way", async () => {
    renderAt("/campaigns/c1/sessions");
    await screen.findByText("Sessions page");
    await crumbToCampaign();
    expect(document.title).toBe("Sessions · The Amberwake Accord · Wayside Table");
  });

  // The grouping word first, the specific section second — the same order the
  // crumb already reads them in, moved ahead of the campaign it sits under.
  it("names a Settings section with the cupboard and the section both", async () => {
    renderAt("/campaigns/c1/settings/invites");
    await screen.findByText("Invites page");
    await crumbToCampaign();
    expect(document.title).toBe("Settings · Invites & joining · The Amberwake Accord · Wayside Table");
  });

  // The campaign's name arrives with the campaign list, a request later than
  // the page itself — so the title has to be sensible before it, and never
  // read "undefined" while it waits.
  it("never reads undefined while the campaign's name is still loading", async () => {
    renderAt("/campaigns/c1");
    await screen.findByText("This week page");
    expect(document.title).not.toMatch(/undefined/);
    expect(document.title).toBe("This week · Campaign · Wayside Table");
    await crumbToCampaign();
    expect(document.title).toBe("This week · The Amberwake Accord · Wayside Table");
  });
});

/* ── The player-owner's Contents line (D93, #789) ─────────────────────────── */

describe("the campaign meta line", () => {
  it("tells an owner who only plays that they own the campaign", async () => {
    api.fetchCampaigns.mockResolvedValue([RUNS, { ...PLAYS, is_owner: true }]);
    renderAt("/campaigns/c2");

    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("Hollow & Ash");
      return nav;
    });
    // Regex, not the exact string: the game system and this line share one
    // element, `<br/>`-joined (`meta` in `AppFrame.jsx`), so the element's own
    // text is both lines run together.
    expect(
      within(toc).getByText(/You’re a player, and you own this campaign\./),
    ).toBeInTheDocument();
  });

  it("leaves a GM's line alone even when they own the campaign", async () => {
    renderAt("/campaigns/c1");
    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("The Amberwake Accord");
      return nav;
    });
    expect(within(toc).getByText(/You run it/)).toBeInTheDocument();
    expect(within(toc).queryByText(/own this campaign/)).not.toBeInTheDocument();
  });

  it("leaves a plain player's line alone", async () => {
    renderAt("/campaigns/c2");
    const toc = await waitFor(() => {
      const nav = rail();
      within(nav).getByText("Hollow & Ash");
      return nav;
    });
    // The `$` is what tells the plain line apart from the owner's, which
    // shares the same "You’re a player" opening.
    expect(within(toc).getByText(/You’re a player$/)).toBeInTheDocument();
    expect(within(toc).queryByText(/own this campaign/)).not.toBeInTheDocument();
  });
});

/* ── Prep (lane 6, #732, CA-183, P1) ─────────────────────────────────────── */

describe("Prep in the frame", () => {
  const NEXT = { ...RUNS, prep_session: { id: "s-14", number: 14, title: null } };

  it("names the next session's sheet in Running it, and goes straight to it", async () => {
    api.fetchCampaigns.mockResolvedValue([NEXT, PLAYS]);
    renderAt("/campaigns/c1");
    const link = await waitFor(() => within(rail()).getByRole("link", { name: "Prep · Session 14" }));
    expect(link).toHaveAttribute("href", "/sessions/s-14/prep");
  });

  it("is current on a sheet, with the sheet's headings under it", async () => {
    api.fetchCampaigns.mockResolvedValue([NEXT, PLAYS]);
    renderAt("/sessions/s-14/prep");
    expect(await screen.findByText("Prep sheet page")).toBeInTheDocument();
    await crumbToCampaign();

    const sub = await waitFor(() => {
      const list = rail().querySelector(".toc--sub");
      expect(list).toHaveTextContent("Where we left it");
      return list;
    });
    expect(within(sub).getByRole("link", { name: "The plan" })).toHaveAttribute(
      "href",
      "/sessions/s-14/prep#p-plan",
    );
    // The next session's own sheet: the entry already names it.
    expect(sub).not.toHaveTextContent("Session 14");
    await waitFor(() =>
      expect(within(rail()).getByRole("link", { name: /^Prep · Session 14/ })).toHaveAttribute(
        "aria-current",
        "page",
      ),
    );
    // Not Sessions: the sheet is the GM's, under Running it.
    expect(within(rail()).getByRole("link", { name: /^Sessions/ })).not.toHaveAttribute("aria-current");
  });

  it("names a sheet that is not the next one under the entry", async () => {
    api.fetchCampaigns.mockResolvedValue([NEXT, PLAYS]);
    renderAt("/sessions/s-15/prep");
    await crumbToCampaign();
    const sub = await waitFor(() => {
      const list = rail().querySelector(".toc--sub");
      expect(list).toHaveTextContent("Session 15");
      return list;
    });
    expect(within(sub).getByRole("link", { name: "Where we left it" })).toHaveAttribute(
      "href",
      "/sessions/s-15/prep#p-where",
    );
  });

  it("puts the sheet under its session in the crumb and the tab (PR-001)", async () => {
    renderAt("/sessions/s-14/prep");
    const crumb = await crumbToCampaign();
    await waitFor(() =>
      expect(within(crumb).getByRole("link", { name: "Session 14" })).toHaveAttribute(
        "href",
        "/sessions/s-14",
      ),
    );
    expect(within(crumb).getByText("Prep")).toHaveAttribute("aria-current", "page");
    await waitFor(() =>
      expect(document.title).toBe("Session 14 · Prep · The Amberwake Accord · Wayside Table"),
    );
  });

  it("says plain Prep, to the next-sheet address, with nothing coming", async () => {
    renderAt("/campaigns/c1/prep");
    expect(await screen.findByText("Next sheet page")).toBeInTheDocument();
    const link = await waitFor(() => within(rail()).getByRole("link", { name: "Prep" }));
    expect(link).toHaveAttribute("href", "/campaigns/c1/prep");
    expect(link).toHaveAttribute("aria-current", "page");
  });

  it("sends an old link that named a session and the plan to that sheet (P1)", async () => {
    const router = renderAt("/campaigns/c1/planning?tool=session_prep&session=s-14");
    expect(await screen.findByText("Prep sheet page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/sessions/s-14/prep");
    expect(router.state.location.hash).toBe("#p-plan");
  });

  it("opens Planning for a bare bookmark and the old Arc Board (the flip, P1)", async () => {
    const router = renderAt("/campaigns/c1/planning?tool=arcs&session=s-14");
    expect(await screen.findByText("Planning page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/campaigns/c1/planning");
  });

  it("puts Planning above Prep in Running it, current for its History too (IS-346)", async () => {
    renderAt("/campaigns/c1/planning/history");
    expect(await screen.findByText("History page")).toBeInTheDocument();
    const link = await waitFor(() => within(rail()).getByRole("link", { name: "Planning" }));
    expect(link).toHaveAttribute("href", "/campaigns/c1/planning");
    expect(link).toHaveAttribute("aria-current", "page");
    const crumb = await crumbToCampaign();
    expect(within(crumb).getByRole("link", { name: "Planning" })).toHaveAttribute("href", "/campaigns/c1/planning");
    expect(within(crumb).getByText("History")).toHaveAttribute("aria-current", "page");
  });
});
