/**
 * This week (CAMP-1). Every state the page has to survive, including the three
 * that are easiest to skip: the recap that wouldn’t load, the campaign that
 * has nothing scheduled, and the campaign that has been put away.
 *
 * The fiction is the prototype's: Dana Whitlock runs The Amberwake Accord;
 * Priya Raghunathan plays Ossian Vale.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import ThisWeek from "./ThisWeek.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";
import * as shelfApi from "../api/shelf.js";
import * as safetyApi from "../api/safety.js";

const mockNavigate = vi.fn();
let mockUser = { id: "u-dana", is_admin: false, display_name: "Dana Whitlock" };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));

/* A session's time is the reader's own (D17), and the reconciling line appears
   only when the reader's *day* is not the table's — so the file pins a zone
   instead of inheriting whatever the runner is in. The default is the table's
   own, which is the ordinary case; the tests that need a traveller flip it and
   put it back. */
process.env.TZ = "America/Chicago";

/** London's zone, as whatever locale data the runner has will name it. */
const ZONE_MARK = /BST|GMT\+1/;

vi.mock("../api/campaigns.js", () => ({
  acceptOwnershipOffer: vi.fn(),
  declineOwnershipOffer: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchCampaignLive: vi.fn(),
  fetchOwnershipOffer: vi.fn(),
  fetchThisWeek: vi.fn(),
  restoreCampaign: vi.fn(),
}));
vi.mock("../api/sessions.js", () => ({ setMyRsvp: vi.fn(), remindUnanswered: vi.fn() }));
vi.mock("../api/shelf.js", () => ({ fetchShelfColdOpen: vi.fn() }));
vi.mock("../api/safety.js", () => ({ sendToTheGms: vi.fn() }));

/* ── The campaign, and who is at the table ────────────────────────────────── */

const campaign = (o = {}) => ({
  id: "campaign-1",
  name: "The Amberwake Accord",
  game_system: "Pathfinder 2e",
  description: "A chartered company, a drowned road, and five people who should not have opened that ledger.",
  timezone: "America/Chicago",
  guild_id: "123456789012345678",
  notification_channel_id: "987654321098765432",
  is_archived: false,
  is_owner: true,
  has_gm: true,
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  discord_delivery_status: null,
  ...o,
});

const ROSTER = [
  {
    user_id: "u-dana",
    display_name: "Dana Whitlock",
    pronouns: "she/her",
    role: "gm",
    character_name: null,
    character_pronouns: null,
    status: "yes",
  },
  {
    user_id: "u-priya",
    display_name: "Priya Raghunathan",
    pronouns: "she/her",
    role: "player",
    character_name: "Ossian Vale",
    character_pronouns: "he/him",
    status: "yes",
  },
  {
    user_id: "u-marcus",
    display_name: "Marcus",
    pronouns: "he/him",
    role: "player",
    character_name: "Wren Halloway",
    character_pronouns: "she/her",
    status: "yes",
  },
  {
    user_id: "u-tomas",
    display_name: "Tomás",
    pronouns: "he/him",
    role: "player",
    character_name: "Bastian Crowe",
    character_pronouns: "he/him",
    status: null,
  },
  {
    user_id: "u-ines",
    display_name: "Ines",
    pronouns: "she/her",
    role: "player",
    character_name: "Nix Tallow",
    character_pronouns: "they/them",
    status: "maybe",
  },
  {
    user_id: "u-ade",
    display_name: "Ade",
    pronouns: "he/him",
    role: "player",
    character_name: "Sister Quill",
    character_pronouns: "she/her",
    status: "no",
  },
];

/** 2026-09-22T01:00:00Z is Monday 21 September, 8:00 PM CDT in Chicago. */
const MONDAY = "2026-09-22T01:00:00Z";

const session = (o = {}) => ({
  id: "s-14",
  number: 14,
  title: "The Coast Road",
  status: "confirmed",
  scheduling_mode: "direct",
  confirmed_time: MONDAY,
  end_time: null,
  timezone: "America/Chicago",
  live: false,
  vote: null,
  ...o,
});

const GM_BLOCK = {
  title_suggestions: 4,
  prep: { has_beat_notes: true, generation_results: 3, shelf_cards: 5 },
  has_any_session: true,
  rsvp_nudged_at: null,
  unanswered_players: 1,
};

const week = (o = {}) => ({
  session: session(),
  roster: ROSTER,
  at_risk: null,
  last_time: {
    session_id: "s-13",
    number: 13,
    title: "The Drowned Halls",
    recap_line: "Flooded passage, an abandoned camp, and a ledger with a wren on it.",
  },
  gm: GM_BLOCK,
  ...o,
});

const COLD_OPEN = {
  previously_on: {
    session_id: "s-13",
    title: "The Drowned Halls",
    confirmed_time: "2026-09-15T01:00:00Z",
    summary:
      "Sister Quill was not with them, which is the only reason nobody said the obvious thing out loud.",
    truncated: false,
  },
  open_loops: [],
  carried_count: 0,
};

function renderPage() {
  return render(
    <MemoryRouter>
      <ThisWeek />
    </MemoryRouter>,
  );
}

/** The page, as against anything the kit puts around it. */
const doc = () => document.querySelector(".qb-week");

beforeEach(() => {
  mockNavigate.mockReset();
  mockUser = { id: "u-dana", is_admin: false, display_name: "Dana Whitlock" };
  localStorage.clear();
  campaignsApi.fetchCampaign.mockResolvedValue(campaign());
  campaignsApi.fetchThisWeek.mockResolvedValue(week());
  // Nobody has offered this campaign to anybody: the ordinary case.
  campaignsApi.fetchOwnershipOffer.mockResolvedValue(null);
  campaignsApi.fetchCampaignLive.mockResolvedValue({
    session: null,
    recording: { state: "none" },
  });
  shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD_OPEN);
  sessionsApi.setMyRsvp.mockResolvedValue({ status: "maybe" });
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── When (D17) ───────────────────────────────────────────────────────────── */

describe("This week · when", () => {
  it("prints one time, in the reader's own zone, with the zone named (D17)", async () => {
    renderPage();

    const hero = await waitFor(() => {
      const el = doc().querySelector(".hero__when");
      expect(el).toBeTruthy();
      return el;
    });
    // This reader is in the table's zone, so their own reading of it is the
    // same one — and there is therefore nothing to reconcile.
    expect(hero).toHaveTextContent(/8:00\s?PM/);
    expect(hero).toHaveTextContent(/CDT/);
    expect(screen.queryByText(/The table calls this/)).not.toBeInTheDocument();
  });

  it("is the reader's clock, not the table's, when the two differ", async () => {
    // Ines in London: 8pm Central is 2am the next morning for her.
    const tz = process.env.TZ;
    process.env.TZ = "Europe/London";
    try {
      renderPage();
      const hero = await waitFor(() => {
        const el = doc().querySelector(".hero__when");
        expect(el.textContent).toMatch(/2:00\s?AM/);
        return el;
      });
      expect(hero).toHaveTextContent(/Tue/);
      expect(hero).not.toHaveTextContent(/CDT/);
      // A marker for the zone, always — which is the whole reason D17 keeps
      // it. Whether it reads "BST" or "GMT+1" is the reader's locale data's
      // business: CLDR has a short name for British Summer Time under en-GB
      // and not under en-US, and both say the same thing to a traveller.
      expect(hero).toHaveTextContent(ZONE_MARK);
    } finally {
      process.env.TZ = tz;
    }
  });

  it("reconciles to the table's day, and says how far off the reader is", async () => {
    const tz = process.env.TZ;
    process.env.TZ = "Europe/London";
    try {
      renderPage();
      const line = await screen.findByText(/The table calls this/);
      expect(line).toHaveTextContent("The table calls this Monday’s session");
      expect(line).toHaveTextContent("You’re 6 hours ahead");
    } finally {
      process.env.TZ = tz;
    }
  });

  it("draws no reconciling line when the reader's day is the table's", async () => {
    // Three hours apart, same date: there is nothing to reconcile, and a line
    // saying so on every visit is furniture.
    const tz = process.env.TZ;
    process.env.TZ = "America/New_York";
    try {
      renderPage();
      await waitFor(() => expect(doc().querySelector(".hero__when")).toBeTruthy());
      expect(screen.queryByText(/The table calls this/)).not.toBeInTheDocument();
    } finally {
      process.env.TZ = tz;
    }
  });

  it("still draws the time when the campaign has set no zone", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue(campaign({ timezone: null }));
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({ session: session({ timezone: null }) }),
    );
    renderPage();

    const hero = await waitFor(() => {
      const el = doc().querySelector(".hero__when");
      expect(el).toBeTruthy();
      return el;
    });
    expect(hero).toHaveTextContent(/8:00\s?PM/);
    expect(hero).toHaveTextContent(/CDT/);
    // Nothing to reconcile *to*, so no line — not a half-written one.
    expect(screen.queryByText(/The table calls this/)).not.toBeInTheDocument();
  });

  it("heads the page with the title, and puts the number above it (#760, D86)", async () => {
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "The Coast Road", level: 1 }),
    ).toBeInTheDocument();
    expect(within(doc()).getByText("This week · Session 14")).toHaveClass("label");
  });

  it("heads an untitled session by its number, and says once that it has none", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ session: session({ title: null }) }));
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Session 14", level: 1 }),
    ).toBeInTheDocument();
    // The label does not say the number twice.
    expect(within(doc()).getAllByText(/Session 14/)).toHaveLength(1);
    // The GM is told, once, where there is something to do about it.
    expect(screen.getAllByText(/no title yet/i)).toHaveLength(1);
    expect(screen.getByText("No title yet")).toBeInTheDocument();
    expect(screen.getByText("4 ideas are waiting")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Name the session" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
  });

  it("gives the GM a way to change the time and everybody the session", async () => {
    renderPage();

    expect(await screen.findByRole("link", { name: "Change the time" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
    expect(screen.getByRole("link", { name: "Open the session" })).toBeInTheDocument();
  });
});

/* ── Who is coming ────────────────────────────────────────────────────────── */

describe("This week · who is coming", () => {
  it("counts the answers rather than being told the tally", async () => {
    renderPage();

    // 4 of 5 players have answered; Tomás has not.
    expect(await screen.findByText("4 of 5 players have answered.")).toBeInTheDocument();
    expect(doc().querySelector(".doc__meta")).toHaveTextContent("3 in · 1 maybe · 1 out");
  });

  it("counts the players only: the GM's own answer is not one of them (#1202)", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({ roster: ROSTER.map((r) => (r.role === "gm" ? r : { ...r, status: null })) }),
    );
    renderPage();

    expect(await screen.findByText("No players have answered yet.")).toBeInTheDocument();
    expect(screen.queryByText(/of \d+ players have answered/)).not.toBeInTheDocument();
  });

  it("prints no count at a table with no players (#1202)", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ roster: [ROSTER[0]] }));
    renderPage();

    await screen.findAllByText(/Are you in\?/);
    expect(screen.queryByText(/have answered/)).not.toBeInTheDocument();
  });

  it("draws a character's pronouns for a player and a person's for the GM (IS-231)", async () => {
    renderPage();

    const ossian = (await screen.findByText("Ossian Vale")).closest("li");
    // Ossian is he/him; Priya is she/her, and the row names her underneath.
    expect(within(ossian).getByText("he/him")).toBeInTheDocument();
    expect(ossian).toHaveTextContent("Priya Raghunathan");

    const dana = screen.getByText("Dana Whitlock").closest("li");
    expect(within(dana).getByText("she/her")).toBeInTheDocument();
    expect(dana).toHaveTextContent("runs the table");
  });

  it("tells not answering apart from saying no", async () => {
    renderPage();

    const silent = (await screen.findByText("Bastian Crowe")).closest("li");
    expect(silent).toHaveTextContent("No answer");
    const out = screen.getByText("Sister Quill").closest("li");
    expect(out).toHaveTextContent("Out");
  });

  it("names who is still deciding, counting the silent with the maybes", async () => {
    renderPage();

    const row = (await screen.findByText("2 still deciding")).closest("li");
    expect(row).toHaveTextContent("Bastian Crowe hasn’t answered");
    expect(row).toHaveTextContent("Nix Tallow said maybe");
  });

  it("does not count the GM among those still deciding (GM only unanswered)", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({
        roster: ROSTER.map((r) =>
          r.role === "gm" ? { ...r, status: null } : { ...r, status: "yes" },
        ),
      }),
    );
    renderPage();

    await screen.findByText("5 of 5 players have answered.");
    expect(screen.queryByText(/still deciding/)).not.toBeInTheDocument();
  });

  it("counts players only when the GM and players are both undecided", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({
        roster: ROSTER.map((r) =>
          r.role === "gm"
            ? { ...r, status: null }
            : r.user_id === ROSTER.find((x) => x.role !== "gm").user_id
              ? { ...r, status: "maybe" }
              : { ...r, status: "yes" },
        ),
      }),
    );
    renderPage();

    const row = (await screen.findByText("1 still deciding")).closest("li");
    expect(row).not.toHaveTextContent(ROSTER.find((r) => r.role === "gm").display_name);
  });

  it("has no still-deciding row at a table with no players", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({ roster: [{ ...ROSTER[0], status: null }] }),
    );
    renderPage();

    await screen.findAllByText(/Are you in\?/);
    expect(screen.queryByText(/still deciding/)).not.toBeInTheDocument();
  });
});

/* ── Remind who hasn't answered (D302, SE-159) ────────────────────────────── */

describe("This week · remind who hasn't answered", () => {
  const BUTTON = { name: /Remind who hasn’t answered/ };

  it("is under Are you in? for a GM while a player is unanswered, and sends", async () => {
    const user = userEvent.setup();
    sessionsApi.remindUnanswered.mockResolvedValue({
      reminded: 1,
      via: "discord",
      at: "2026-09-20T01:02:00Z",
    });
    renderPage();

    await user.click(await screen.findByRole("button", BUTTON));

    expect(sessionsApi.remindUnanswered).toHaveBeenCalledWith("s-14");
    expect(await screen.findByText(/Reminded 1 person at /)).toBeInTheDocument();
    // The page is read again, so the button's 12-hour limit comes from the server.
    await waitFor(() => expect(campaignsApi.fetchThisWeek).toHaveBeenCalledTimes(2));
  });

  it("says nothing was posted when none of them has linked Discord", async () => {
    const user = userEvent.setup();
    sessionsApi.remindUnanswered.mockResolvedValue({
      reminded: 2,
      via: "app",
      at: "2026-09-20T01:02:00Z",
    });
    renderPage();

    await user.click(await screen.findByRole("button", BUTTON));

    expect(
      await screen.findByText(
        "None of them has linked Discord, so Wayside Table reminded them in the app.",
      ),
    ).toBeInTheDocument();
  });

  it("is disabled, with the reason, inside twelve hours of the last one", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({
        gm: { ...GM_BLOCK, rsvp_nudged_at: new Date(Date.now() - 3600 * 1000).toISOString() },
      }),
    );
    renderPage();

    const button = await screen.findByRole("button", BUTTON);
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleDescription(/You can remind them again after/);
  });

  it("is not there when nobody but the GM is unanswered", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({ gm: { ...GM_BLOCK, unanswered_players: 0 } }),
    );
    renderPage();

    await screen.findByText("The Coast Road");
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
  });

  it("is not there for a player", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ gm: null }));
    renderPage();

    await screen.findByRole("button", { name: "Yes" });
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
  });
});

/* ── Answering (SE-025) ───────────────────────────────────────────────────── */

describe("This week · answering", () => {
  const asPriya = () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ gm: null }));
  };

  it("shows the answer the server has, and saves a new one", async () => {
    const user = userEvent.setup();
    asPriya();
    renderPage();

    const yes = await screen.findByRole("button", { name: "Yes" });
    expect(yes).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/Saved\. You’re in\./)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Maybe" }));

    expect(sessionsApi.setMyRsvp).toHaveBeenCalledWith("s-14", "maybe");
    expect(await screen.findByText(/Saved\. You’re a maybe\./)).toBeInTheDocument();
  });

  it("says it is saving while it saves", async () => {
    const user = userEvent.setup();
    asPriya();
    let release;
    sessionsApi.setMyRsvp.mockImplementation(
      () => new Promise((resolve) => { release = resolve; }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "No" }));

    expect(await screen.findByText("Saving…")).toBeInTheDocument();
    release({});
  });

  it("keeps the page while it is read again, and says when it could not be (#1733)", async () => {
    const user = userEvent.setup();
    asPriya();
    renderPage();
    const maybe = await screen.findByRole("button", { name: "Maybe" });
    let fail;
    campaignsApi.fetchThisWeek.mockImplementation(() => new Promise((_, reject) => { fail = reject; }));
    await user.click(maybe);
    await waitFor(() => expect(fail).toBeTruthy());
    expect(screen.queryByText("Loading this week…")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Maybe" })).toBe(maybe);
    fail(new Error("network down"));
    expect(await screen.findByText("Wayside Table couldn’t read this page again")).toBeInTheDocument();

    campaignsApi.fetchThisWeek.mockResolvedValue(week());
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("Wayside Table couldn’t read this page again")).not.toBeInTheDocument());
  });

  it("says it did not save, and leaves the answer the server still has", async () => {
    const user = userEvent.setup();
    asPriya();
    sessionsApi.setMyRsvp.mockRejectedValue(new Error("network down"));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Maybe" }));

    expect(await screen.findByText("Wayside Table couldn’t save your answer")).toBeInTheDocument();
    expect(screen.getByText(/It still says what it said before\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("does not offer an answer where answering means nothing", async () => {
    // A vote-mode session: the vote *is* the RSVP, and the server refuses both.
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({
        session: session({
          status: "proposed",
          scheduling_mode: "vote",
          confirmed_time: null,
          vote: { options: 3, closes_at: null },
        }),
      }),
    );
    renderPage();

    expect(await screen.findByRole("heading", { name: "Are you in?" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Maybe" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Vote on a time" })).toBeInTheDocument();
    expect(screen.getByText(/voting on 3 times/i)).toBeInTheDocument();
  });
});

/* ── At risk (SE-017) ─────────────────────────────────────────────────────── */

describe("This week · at risk", () => {
  it("says nothing has been cancelled and nobody has to act", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({ at_risk: { likely_attendance: 3, quorum_min_players: 4 } }),
    );
    renderPage();

    const banner = await screen.findByText(/At risk: below the minimum you set/);
    expect(banner).toBeInTheDocument();
    expect(
      screen.getByText(/It hasn’t been canceled, and nobody needs to do anything yet\./),
    ).toBeInTheDocument();
  });

  it("says it in a player's words, not the GM's", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({ gm: null, at_risk: { likely_attendance: 3, quorum_min_players: 4 } }),
    );
    renderPage();

    expect(
      await screen.findByText(/At risk: below the minimum the campaign needs/),
    ).toBeInTheDocument();
  });

  it("is absent when the campaign has set no quorum", async () => {
    renderPage();

    await screen.findByText("4 of 5 players have answered.");
    expect(screen.queryByText(/At risk/)).not.toBeInTheDocument();
  });
});

/* ── Previously on (IS-006, SE-006) ───────────────────────────────────────── */

describe("This week · previously on", () => {
  it("reads the last session's recap, with a way to the whole of it", async () => {
    renderPage();

    expect(await screen.findByRole("heading", { name: /Previously on/ })).toBeInTheDocument();
    expect(screen.getByText(/Sister Quill was not with them/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Read the full recap" })).toHaveAttribute(
      "href",
      "/sessions/s-13",
    );
  });

  it("says so, with a retry, when it wouldn’t load — and the page carries on", async () => {
    shelfApi.fetchShelfColdOpen.mockRejectedValue(new Error("network down"));
    renderPage();

    expect(await screen.findByText("Last time’s recap wouldn’t load")).toBeInTheDocument();
    expect(screen.getByText("The rest of this page is fine.")).toBeInTheDocument();
    // No Hide on a failure: hiding an error is not hiding the recap.
    expect(screen.queryByRole("button", { name: "Hide the recap" })).not.toBeInTheDocument();
    expect(screen.getByText("4 of 5 players have answered.")).toBeInTheDocument();
  });

  it("is not there at all when there is nothing to recap", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue({
      previously_on: null,
      open_loops: [],
      carried_count: 0,
    });
    renderPage();

    await screen.findByText("4 of 5 players have answered.");
    expect(screen.queryByRole("heading", { name: /Previously on/ })).not.toBeInTheDocument();
  });

  it("stays hidden for that recap once it is hidden, and no other", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Hide the recap" }));

    expect(screen.queryByRole("heading", { name: /Previously on/ })).not.toBeInTheDocument();
    expect(localStorage.getItem("qb:thisweek:recapHidden:s-13")).toBe("1");
    expect(localStorage.getItem("qb:thisweek:recapHidden:s-14")).toBeNull();
  });
});

/* ── The right-hand column ────────────────────────────────────────────────── */

describe("This week · the doing", () => {
  it("gives the GM the state of the prep sheet, and one way into it", async () => {
    renderPage();

    const prep = (await screen.findByText("Prep sheet in progress")).closest("li");
    expect(prep).toHaveTextContent("beat notes written · 3 generated · 5 cards on the shelf");
    expect(within(prep).getByRole("link", { name: "Continue prep" })).toHaveAttribute(
      "href",
      "/sessions/s-14/prep",
    );
    // One way in, not two: the drawing's second "Open the prep sheet" card
    // carried a line about the session that no endpoint has.
    expect(
      doc().querySelectorAll('a[href$="/prep"]'),
    ).toHaveLength(1);
    expect(screen.getByRole("link", { name: /Open the table/ })).toHaveAttribute(
      "href",
      "/sessions/s-14/table",
    );
  });

  it("says when the prep sheet has nothing on it yet", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({
        gm: {
          title_suggestions: 0,
          prep: { has_beat_notes: false, generation_results: 0, shelf_cards: 0 },
          has_any_session: true,
        },
      }),
    );
    renderPage();

    const prep = (await screen.findByText("Nothing prepped yet")).closest("li");
    expect(prep).toHaveTextContent("The sheet is empty");
    expect(within(prep).getByRole("link", { name: "Start prep" })).toBeInTheDocument();
  });

  it("counts down beside the chip rather than under the time", async () => {
    campaignsApi.fetchThisWeek.mockResolvedValue(
      week({
        session: session({
          confirmed_time: new Date(Date.now() + 5 * 86400_000 + 3600_000).toISOString(),
        }),
      }),
    );
    renderPage();

    const meta = await waitFor(() => {
      const el = doc().querySelector(".doc__meta");
      expect(el.textContent).toMatch(/in 5 days/);
      return el;
    });
    expect(meta).toHaveTextContent("3 in · 1 maybe · 1 out");
    // …and not a second time, under the hero's one time.
    expect(doc().querySelector(".hero").textContent).not.toMatch(/5 days/);
  });

  it("gives a player none of the GM's half of it", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ gm: null }));
    renderPage();

    await screen.findByText("4 of 5 players have answered.");
    expect(screen.queryByText("Prep sheet in progress")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Name the session" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Change the time" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /prep/i })).not.toBeInTheDocument();
    // Everything else is the same page, which is the point.
    expect(screen.getByText("2 still deciding")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the table/ })).toBeInTheDocument();
  });

  it("offers both calendars, and no note about either (D20)", async () => {
    renderPage();

    const google = await screen.findByRole("link", { name: "Google Calendar" });
    expect(google.getAttribute("href")).toMatch(/^https:\/\/calendar\.google\.com/);
    expect(screen.getByRole("link", { name: "Download .ics" })).toHaveAttribute(
      "href",
      "/api/sessions/s-14/calendar.ics",
    );
    expect(screen.queryByText(/Apple Calendar/)).not.toBeInTheDocument();
  });

  it("reads the campaign to every member, at the foot of the column (D45)", async () => {
    renderPage();

    const about = await waitFor(() => {
      const el = doc().querySelector(".about");
      expect(el).toBeTruthy();
      return el;
    });
    expect(about).toHaveTextContent("The Amberwake Accord");
    expect(about).toHaveTextContent("Pathfinder 2e · run by Dana Whitlock · 6 at the table");
    expect(about).toHaveTextContent(/A chartered company, a drowned road/);
  });

  it("says where the story has got to, in one line with the moons, once a session is dated (#126)", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue(
      campaign({
        world_today: {
          label: "5 Mirtul, 1492 DR",
          date: { y: 1492, m: 3, d: 5, precision: "day", about: false },
          moons: [{ name: "Selûne", phase: "full", fraction: 0.5 }],
          session_number: 13,
        },
      }),
    );
    renderPage();

    const about = await waitFor(() => {
      const el = doc().querySelector(".about");
      expect(el).toBeTruthy();
      return el;
    });
    expect(about).toHaveTextContent("In the story: 5 Mirtul, 1492 DR · Selûne full");
  });

  it("says nothing of the story when no session is dated (#126)", async () => {
    renderPage();
    const about = await waitFor(() => {
      const el = doc().querySelector(".about");
      expect(el).toBeTruthy();
      return el;
    });
    expect(about).not.toHaveTextContent("In the story");
  });

  it("points at the last session's recap", async () => {
    renderPage();

    // By number and title both, as the drawing's Last time has it (D86).
    const last = (await screen.findByText("Session 13 · The Drowned Halls.")).closest("div");
    expect(last).toHaveTextContent("Flooded passage, an abandoned camp");
    expect(within(last).getByRole("link", { name: /Read the recap/ })).toHaveAttribute(
      "href",
      "/sessions/s-13",
    );
  });
});

/* ── Monday night ─────────────────────────────────────────────────────────── */

describe("This week · being played now", () => {
  const live = () =>
    campaignsApi.fetchThisWeek.mockResolvedValue({
      ...week(),
      session: session({ status: "in_progress", live: true }),
    });

  it("drops the answer buttons, the prep card and the calendar", async () => {
    live();
    renderPage();

    expect(await screen.findByText("Being played now")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Are you in?" })).not.toBeInTheDocument();
    expect(screen.queryByText("2 still deciding")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Google Calendar" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Continue/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to the table/ })).toHaveAttribute(
      "href",
      "/sessions/s-14/table",
    );
  });

  it("says it is being recorded only when the bot says so (IS-306)", async () => {
    live();
    campaignsApi.fetchCampaignLive.mockResolvedValue({
      session: { id: "s-14", status: "in_progress" },
      recording: { state: "recording", since: MONDAY },
    });
    renderPage();

    expect(
      await screen.findByText("The bot is recording Session 14."),
    ).toBeInTheDocument();
  });

  it("says when a microphone in the room is recording it (#1757)", async () => {
    live();
    campaignsApi.fetchCampaignLive.mockResolvedValue({
      session: { id: "s-14", status: "in_progress" },
      recording: { state: "mic", since: MONDAY },
    });
    renderPage();

    expect(await screen.findByText("A microphone in the room is recording Session 14.")).toBeInTheDocument();
  });

  it("does not claim a recording when there is none", async () => {
    live();
    renderPage();

    expect(
      await screen.findByText("Session 14 is in progress. The bot isn’t recording."),
    ).toBeInTheDocument();
  });
});

/* ── A campaign with nothing scheduled (CA-010 … CA-015) ──────────────────── */

describe("This week · nothing scheduled", () => {
  const fresh = (o = {}) =>
    campaignsApi.fetchThisWeek.mockResolvedValue({
      session: null,
      roster: [ROSTER[0]],
      at_risk: null,
      last_time: null,
      gm: { title_suggestions: 0, prep: null, has_any_session: false },
      ...o,
    });

  it("becomes the checklist, with what is left on it", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue(
      campaign({ timezone: null, guild_id: null, notification_channel_id: null }),
    );
    fresh();
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Nothing scheduled yet", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Setting up this campaign/ })).toHaveTextContent(
      "4 left",
    );
    expect(screen.getByRole("link", { name: "Set the time zone" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/settings/general",
    );
    // Each goes to its own Settings section now, not to a panel on the old page.
    expect(screen.getByRole("link", { name: "Get the invite link" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/settings/invites",
    );
    expect(screen.getByRole("link", { name: "Connect Discord" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/settings/discord",
    );
    // Two ways to the same place: the checklist item and the section below it.
    // The form is a page of its own now (CAMP-3, `CA-123`), so both go to it
    // rather than to a panel on the old campaign page.
    expect(screen.getAllByRole("link", { name: /New session/ })[0]).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/sessions/new",
    );
    // It cannot promise a day, because nothing is scheduled.
    expect(screen.getByText(/Once there’s a session/)).toBeInTheDocument();
    expect(doc().textContent).not.toMatch(/before Monday/);
  });

  it("ticks off what the campaign already has", async () => {
    fresh();
    renderPage();

    // The zone and Discord are set on the fixture; two of the four remain.
    expect(
      await screen.findByRole("heading", { name: /Setting up this campaign/ }),
    ).toHaveTextContent("2 left");
    expect(screen.queryByRole("link", { name: "Set the time zone" })).not.toBeInTheDocument();
    expect(screen.getAllByText("Done")).toHaveLength(2);
  });

  it("goes when it is hidden, and stays gone", async () => {
    const user = userEvent.setup();
    fresh();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Hide the checklist" }));

    expect(
      screen.queryByRole("heading", { name: /Setting up this campaign/ }),
    ).not.toBeInTheDocument();
    expect(localStorage.getItem("qb:firstRunDismissed:campaign-1")).toBe("1");
    // The page says what it will become either way.
    expect(screen.getByRole("heading", { name: /Your first session/ })).toBeInTheDocument();
  });

  it("is not shown to a player, who has nothing on it to do", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    fresh({ gm: null });
    renderPage();

    await screen.findByRole("heading", { name: "Nothing scheduled yet", level: 1 });
    expect(
      screen.queryByRole("heading", { name: /Setting up this campaign/ }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /New session/ })).not.toBeInTheDocument();
  });
});

/* ── Put away ─────────────────────────────────────────────────────────────── */

describe("This week · an archived campaign", () => {
  beforeEach(() => {
    campaignsApi.fetchCampaign.mockResolvedValue(campaign({ is_archived: true }));
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ session: null, gm: null }));
  });

  it("keeps its page: what happened last, and what the campaign is", async () => {
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Nothing this week", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/No one can schedule sessions\. What happened/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /The last session/ })).toBeInTheDocument();
    expect(screen.getByText("Session 13 · The Drowned Halls.")).toBeInTheDocument();
    expect(doc().querySelector(".about")).toHaveTextContent("The Amberwake Accord");
    // Nothing to answer, nothing to prep, no checklist.
    expect(screen.queryByRole("heading", { name: "Are you in?" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: /Setting up this campaign/ }),
    ).not.toBeInTheDocument();
  });

  it("says why, and gives the owner the way back", async () => {
    const user = userEvent.setup();
    campaignsApi.restoreCampaign.mockResolvedValue({});
    renderPage();

    expect(await screen.findByText("This campaign is archived")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Restore campaign" }));
    expect(campaignsApi.restoreCampaign).toHaveBeenCalledWith("campaign-1");
  });

  it("says so when it could not be restored (#1733)", async () => {
    const user = userEvent.setup();
    campaignsApi.restoreCampaign.mockRejectedValue(new Error("network down"));
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Restore campaign" }));
    expect(await screen.findByText(/Wayside Table couldn’t restore it\. Nothing has changed\./)).toBeInTheDocument();
  });

  it("names who can undo it, for everybody who cannot", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchCampaign.mockResolvedValue(
      campaign({ is_archived: true, is_owner: false }),
    );
    renderPage();

    expect(await screen.findByText(/Only Dana Whitlock or an instance administrator can restore it/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore campaign" })).not.toBeInTheDocument();
  });
});

/* ── When the page itself cannot be drawn ─────────────────────────────────── */

describe("This week · when it will not load", () => {
  it("says so and offers a way to try again", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchThisWeek.mockRejectedValue(new Error("network down"));
    renderPage();

    expect(await screen.findByText("Wayside Table couldn’t load this campaign")).toBeInTheDocument();
    expect(screen.getByText("Nothing in it has changed.")).toBeInTheDocument();

    campaignsApi.fetchThisWeek.mockResolvedValue(week());
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("4 of 5 players have answered.")).toBeInTheDocument();
  });

  it("says what it is doing while it does it", async () => {
    campaignsApi.fetchThisWeek.mockImplementation(() => new Promise(() => {}));
    renderPage();

    expect(await screen.findByText("Loading this week…")).toBeInTheDocument();
  });

  it("says when a campaign has no GM, to everybody", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue(campaign({ has_gm: false }));
    renderPage();

    expect(await screen.findByText("Nobody is GM")).toBeInTheDocument();
  });

  it("says when Discord has stopped delivering, to everybody", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue(
      campaign({
        discord_delivery_status: { state: "failing", message: "Unknown channel." },
      }),
    );
    renderPage();

    expect(await screen.findByText("Discord isn’t receiving notices")).toBeInTheDocument();
    expect(screen.getByText("Unknown channel.")).toBeInTheDocument();
  });
});

/* -- An ownership offer to the reader ---------------------------------------- */

describe("This week - an ownership offer addressed to you", () => {
  const OFFER = {
    id: "offer-1",
    campaign_id: "campaign-1",
    from_user: { id: "u-dana", display_name: "Dana Whitlock" },
    to_user: { id: "u-priya", display_name: "Priya Raghunathan" },
    created_at: "2026-09-20T12:00:00Z",
    expires_at: "2026-10-04T12:00:00Z",
  };

  /** The page has drawn, and the offer request has answered and been drawn. */
  async function settled() {
    await waitFor(() => expect(doc().querySelector(".hero__when")).toBeTruthy());
    await waitFor(() => expect(campaignsApi.fetchOwnershipOffer).toHaveBeenCalledWith("campaign-1"));
    await new Promise((r) => setTimeout(r, 0));
  }

  it("says so, and answers right on the banner", async () => {
    // The bell's "has offered you this campaign" links to this page, and a
    // player has no other door to the page that can accept it. Before this
    // banner an offer made to a player could not be answered at all (#729).
    // Accept and Decline are re-homed here from the old `OwnershipNotices`
    // (#734), rather than a link to the old `/manage` page.
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchOwnershipOffer.mockResolvedValue(OFFER);
    campaignsApi.acceptOwnershipOffer.mockResolvedValue({});
    renderPage();

    expect(
      await screen.findByText("Dana Whitlock has offered you this campaign"),
    ).toBeInTheDocument();

    const accept = screen.getByRole("button", { name: "Accept the campaign" });
    expect(screen.getByRole("button", { name: "Decline the campaign" })).toBeInTheDocument();
    await userEvent.click(accept);

    await waitFor(() => expect(campaignsApi.acceptOwnershipOffer).toHaveBeenCalledWith("campaign-1"));
  });

  it("declines right on the banner too", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchOwnershipOffer.mockResolvedValue(OFFER);
    campaignsApi.declineOwnershipOffer.mockResolvedValue(undefined);
    renderPage();

    const decline = await screen.findByRole("button", { name: "Decline the campaign" });
    await userEvent.click(decline);

    await waitFor(() =>
      expect(campaignsApi.declineOwnershipOffer).toHaveBeenCalledWith("campaign-1"),
    );
  });

  it("is not shown to anybody but the person it is addressed to", async () => {
    mockUser = { id: "u-marcus", is_admin: false, display_name: "Marcus" };
    campaignsApi.fetchOwnershipOffer.mockResolvedValue(OFFER);
    renderPage();
    await settled();

    expect(screen.queryByText(/has offered you this campaign/)).not.toBeInTheDocument();
  });

  it("costs nothing when the offer cannot be read", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchOwnershipOffer.mockRejectedValue(new Error("Failed to fetch"));
    renderPage();
    await settled();

    expect(screen.queryByText(/has offered you this campaign/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Failed to fetch/)).not.toBeInTheDocument();
    expect(doc().querySelector(".hero__when")).toBeTruthy();
  });
});

/* ── Table rules & safety (IS-205, lane 7) ───────────────────────────────── */

describe("This week · Table rules & safety", () => {
  it("gives a player the card and its flag, about no session in particular (T2(a))", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ gm: null }));
    safetyApi.sendToTheGms.mockResolvedValue({ sent: true });
    renderPage();

    // D20's own exception: the sentence is why somebody presses the button.
    expect(
      await screen.findByText(
        "Lines and veils this table has agreed. Anything you raise here is anonymous: Wayside Table never stores a name.",
      ),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Flag a concern" }));
    const dialog = screen.getByRole("dialog", { name: "Flag something to the GM" });
    expect(dialog).toHaveTextContent(/^Flag something to the GMNo name is stored with it\./);
    const box = within(dialog).getByRole("textbox", { name: "What you want to flag" });
    expect(box).toHaveFocus();
    await userEvent.type(box, "The bell scene, please not again.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send it" }));
    await waitFor(() =>
      expect(safetyApi.sendToTheGms).toHaveBeenCalledWith("campaign-1", {
        kind: "concern",
        text: "The bell scene, please not again.",
        sessionId: null,
      }),
    );
    const sent = await screen.findByRole("dialog", { name: "Sent" });
    await waitFor(() => expect(within(sent).getByRole("button", { name: "Close" })).toHaveFocus());
    await userEvent.click(within(sent).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Flag a concern" })).toHaveFocus();
  });

  it("keeps a failed flag's words, and says what happened", async () => {
    mockUser = { id: "u-priya", is_admin: false, display_name: "Priya Raghunathan" };
    campaignsApi.fetchThisWeek.mockResolvedValue(week({ gm: null }));
    safetyApi.sendToTheGms.mockRejectedValue(new Error("Failed to fetch"));
    renderPage();

    await userEvent.click(await screen.findByRole("button", { name: "Flag a concern" }));
    const dialog = screen.getByRole("dialog", { name: "Flag something to the GM" });
    await userEvent.type(within(dialog).getByRole("textbox"), "Something");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send it" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Wayside Table couldn’t send it. Nothing was stored. Try again.",
    );
    expect(within(dialog).getByRole("textbox")).toHaveValue("Something");
  });

  it("is not on the GM's page: a flag goes to the GMs", async () => {
    renderPage();
    await screen.findByText(/Read the recap/);
    expect(screen.queryByRole("button", { name: "Flag a concern" })).not.toBeInTheDocument();
  });
});

describe("This week · a one-shot's premise leads (#1519)", () => {
  const PREMISE = "Five bears, one honey vault, and a heist that cannot possibly go wrong.";

  it("puts About the campaign at the top of a one-shot's page, above the session", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue(campaign({ is_one_shot: true, description: PREMISE }));
    renderPage();
    const premise = await screen.findByText(PREMISE);
    const top = premise.closest(".qb-week__premise");
    expect(top).toBeInTheDocument();
    // Above the two columns, so a phone reads it before the time and the RSVP.
    expect(top.compareDocumentPosition(doc().querySelector(".doc__grid")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getAllByText(PREMISE)).toHaveLength(1);
  });

  it("keeps it at the foot for a long campaign", async () => {
    renderPage();
    const about = await screen.findByText(/A chartered company, a drowned road/);
    expect(about.closest(".qb-week__premise")).toBeNull();
    expect(about.closest("aside")).toBeInTheDocument();
  });
});
