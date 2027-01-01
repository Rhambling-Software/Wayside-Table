/**
 * Profile, mounted the way the app mounts it: the real route table under a
 * memory router, with the server stubbed and nothing else.
 *
 * The frame is stubbed down to its Outlet — what the chrome draws around this
 * page is `src/shell/AppFrame.test.jsx`'s subject, and rendering it here would
 * only mean two copies of every name on the screen.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import { routes } from "../App.jsx";
// Imported for its side effect only: every page under the frame is
// route-split, and the first `import()` of this one pulls in the whole design
// system. Doing it here puts that work in the test file's own module graph,
// where vitest transforms it with everything else; left to `lazy()` it happens
// inside the first test and, on a loaded machine, takes longer than a hook is
// allowed. `vi.mock` is hoisted above this, so the mocks are already in place.
import "./Profile.jsx";

const api = vi.hoisted(() => ({
  user: { value: null },
  refreshUser: vi.fn(),
  updateMe: vi.fn(),
  deleteMe: vi.fn(),
  signOutAndLeave: vi.fn(),
  fetchPlatformLinks: vi.fn(),
  removePlatformLink: vi.fn(),
  fetchCampaigns: vi.fn(),
  exportCampaign: vi.fn(),
  fetchMyCalendarFeed: vi.fn(),
  generateMyCalendarFeed: vi.fn(),
  revokeMyCalendarFeed: vi.fn(),
  fetchMyAvailability: vi.fn(),
  replaceMyAvailability: vi.fn(),
  fetchMyAbsences: vi.fn(),
  createMyAbsence: vi.fn(),
  deleteMyAbsence: vi.fn(),
  fetchNotificationSettings: vi.fn(),
  saveNotificationSettings: vi.fn(),
  muteCampaign: vi.fn(),
  unmuteCampaign: vi.fn(),
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: api.user.value, loading: false, refreshUser: api.refreshUser }),
}));
vi.mock("../hooks/useTheme.jsx", () => ({ ThemeProvider: ({ children }) => children }));
// This device's recorder (#1726): what a test says it is doing, else nothing.
const recorder = vi.hoisted(() => ({ status: null }));
vi.mock("./session/recorderContext.js", async (importOriginal) => {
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
vi.mock("../shell/AppFrame.jsx", () => ({ default: () => <Outlet /> }));

vi.mock("../api/auth.js", () => ({
  updateMe: api.updateMe,
  deleteMe: api.deleteMe,
  signOutAndLeave: api.signOutAndLeave,
  fetchWays: async () => ({ email: false, provider: true, provider_name: "" }),
}));
// Its own tests are SigningIn.test.jsx's.
vi.mock("../api/signIn.js", () => ({
  fetchHowISignIn: async () => ({
    email: null,
    confirmed_at: null,
    provider: true,
    provider_used_at: null,
  }),
}));
vi.mock("../api/users.js", () => ({
  fetchPlatformLinks: api.fetchPlatformLinks,
  removePlatformLink: api.removePlatformLink,
}));
vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  exportCampaign: api.exportCampaign,
}));
vi.mock("../api/calendar.js", () => ({
  fetchMyCalendarFeed: api.fetchMyCalendarFeed,
  generateMyCalendarFeed: api.generateMyCalendarFeed,
  revokeMyCalendarFeed: api.revokeMyCalendarFeed,
}));
vi.mock("../api/availability.js", () => ({
  fetchMyAvailability: api.fetchMyAvailability,
  replaceMyAvailability: api.replaceMyAvailability,
  fetchMyAbsences: api.fetchMyAbsences,
  createMyAbsence: api.createMyAbsence,
  deleteMyAbsence: api.deleteMyAbsence,
}));
vi.mock("../api/notifications.js", () => ({
  fetchNotificationSettings: api.fetchNotificationSettings,
  saveNotificationSettings: api.saveNotificationSettings,
  muteCampaign: api.muteCampaign,
  unmuteCampaign: api.unmuteCampaign,
}));

const RUNS = { id: "c1", name: "The Amberwake Accord", my_role: "gm" };
const PLAYS = { id: "c2", name: "Hollow & Ash", my_role: "player" };

const channels = (email, dm) => [
  { id: "email", available: email, why: email ? null : "No mail server is configured" },
  {
    id: "discord_dm",
    available: dm,
    why: dm ? null : "Link your Discord under Connected accounts",
  },
];

const GRID = {
  sessions: { email: false, discord_dm: false },
  session_feedback: { email: false, discord_dm: false },
  recaps: { email: true, discord_dm: false },
  discussions: { email: false, discord_dm: false },
  wiki: { email: false, discord_dm: false },
  gm_tasks: { email: false, discord_dm: false },
};

function settings({ email = true, dm = false, calendar = { email: false }, mutes = [] } = {}) {
  return {
    categories: Object.keys(GRID),
    channels: channels(email, dm),
    grid: structuredClone(GRID),
    calendar_invites: email ? calendar : null,
    mutes,
  };
}

/**
 * Mount the route table at an address and wait for the page itself.
 *
 * The wait is not politeness: every page under the frame is route-split, so
 * the first render is Suspense's fallback and the chunk arrives a tick (or,
 * the first time a module is transformed, rather more than a tick) later.
 * Waiting here rather than in each test keeps the timeout in one place.
 *
 * And wait for the sections, not only the page. `.doc` is there on the page's
 * first paint, but When you can play, Connected accounts and Calendar each
 * read their own data after mounting and show a Busy line until it lands, a
 * render or more later. Tests read those sections straight after `open()`, so
 * a wait that ended at `.doc` raced every one of those reads.
 */
async function open(path = "/profile") {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  await act(async () => {
    render(<RouterProvider router={router} />);
  });
  await waitFor(
    () => {
      expect(document.querySelector(".doc")).not.toBeNull();
      expect(document.querySelector(".doc .busy")).toBeNull();
    },
    { timeout: 5000 },
  );
  return router;
}

beforeEach(() => {
  api.user.value = {
    id: "u1",
    display_name: "Dana Whitlock",
    effective_display_name: "Dana",
    display_name_override: "Dana",
    pronouns: null,
    timezone: null,
  };
  api.fetchPlatformLinks.mockResolvedValue([]);
  api.fetchCampaigns.mockResolvedValue([RUNS, PLAYS]);
  api.fetchMyCalendarFeed.mockResolvedValue({ token: null, feed_url: null });
  api.fetchMyAvailability.mockResolvedValue({ windows: [] });
  api.fetchMyAbsences.mockResolvedValue([]);
  api.fetchNotificationSettings.mockResolvedValue(settings());
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The page, and its six sections ───────────────────────────────────────── */

describe("Profile", () => {
  it("is one document of six sections, each with the id its Contents entry points at", async () => {
    await open();

    expect(await screen.findByRole("heading", { name: "Profile", level: 1 })).toBeInTheDocument();
    for (const [id, title] of [
      ["p-you", "You"],
      ["p-when", "When you can play"],
      ["p-notify", "Notifications"],
      ["p-signin", "Signing in"],
      ["p-accounts", "Connected accounts"],
      ["p-cal", "Calendar"],
      ["p-data", "Your data and leaving"],
    ]) {
      const section = document.getElementById(id);
      expect(section, id).not.toBeNull();
      expect(within(section).getByRole("heading", { level: 2, name: title })).toBeInTheDocument();
    }
  });

  it("has no header of its own: the app bar is the same bar as everywhere else", async () => {
    // SH-128. The old page drew "Back to Dashboard" above itself, the only
    // page in the app that did.
    await open();
    await screen.findByRole("heading", { name: "Profile", level: 1 });

    expect(screen.queryByRole("link", { name: /back to dashboard/i })).toBeNull();
    expect(document.querySelector(".doc")).toHaveClass("qb");
  });

  it("says the page worked when Discord has just been linked", async () => {
    // EX-049, SH-154: the address Discord sends you back to.
    await open("/profile?linked=discord");

    expect(await screen.findByText("Discord linked")).toBeInTheDocument();
    expect(screen.getByText("The bot knows it’s you now.")).toBeInTheDocument();
  });
});

/* ── You ──────────────────────────────────────────────────────────────────── */

describe("You", () => {
  it("names the sign-in name, and what a blank display name falls back to", async () => {
    await open();

    const section = document.getElementById("p-you");
    expect(within(section).getByText(/Signed in as/)).toHaveTextContent(
      "Signed in as Dana Whitlock.",
    );
    expect(within(section).getByLabelText("Display name")).toHaveAttribute(
      "placeholder",
      "Dana Whitlock",
    );
    expect(within(section).getByText("Blank uses your sign-in name.")).toBeInTheDocument();
  });

  it("fills the pronouns field from a chip, and saves it", async () => {
    // IS-229: suggestions, not a list to pick from — the field is the answer.
    api.updateMe.mockResolvedValue({});
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-you");
    await user.click(within(section).getByRole("button", { name: "they/them" }));
    expect(within(section).getByLabelText("Pronouns")).toHaveValue("they/them");

    await user.click(within(section).getByRole("button", { name: "Save profile" }));
    await waitFor(() =>
      expect(api.updateMe).toHaveBeenCalledWith(
        expect.objectContaining({ pronouns: "they/them" }),
      ),
    );
    expect(await within(section).findByText("Saved")).toBeInTheDocument();
  });

  it("offers the browser's own zone first, and sends null for it", async () => {
    api.updateMe.mockResolvedValue({});
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-you");
    const zone = within(section).getByLabelText("Time zone");
    expect(zone.options[0].text).toMatch(/^My browser’s: /);

    await user.click(within(section).getByRole("button", { name: "Save profile" }));
    await waitFor(() =>
      expect(api.updateMe).toHaveBeenCalledWith(expect.objectContaining({ timezone: null })),
    );
  });

  it("says, before saving, that a new name replaces the old one everywhere (#1377)", async () => {
    const user = userEvent.setup();
    await open();
    const section = document.getElementById("p-you");
    expect(within(section).queryByText(/replaces the old one everywhere/)).not.toBeInTheDocument();
    const name = within(section).getByLabelText("Display name");
    await user.clear(name);
    await user.type(name, "Dana W");
    expect(within(section).getByText(/replaces the old one everywhere/)).toBeInTheDocument();
    expect(within(section).getByText(/emails already sent keep the old name/)).toBeInTheDocument();
  });

  it("says the server did not answer, and keeps what was typed", async () => {
    // SH-134, and deliberately not `SaveState`'s own failure wording: that one
    // promises the text is kept on this device, which this page does not do.
    api.updateMe.mockRejectedValue(new Error("nope"));
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-you");
    const name = within(section).getByLabelText("Display name");
    await user.clear(name);
    await user.type(name, "Dana W");
    await user.click(within(section).getByRole("button", { name: "Save profile" }));

    expect(
      await within(section).findByText(/Wayside Table didn’t answer, so it didn’t save/),
    ).toBeInTheDocument();
    expect(within(section).getByText(/Your changes are still here/)).toBeInTheDocument();
    expect(name).toHaveValue("Dana W");
  });
});

/* ── When you can play ────────────────────────────────────────────────────── */

describe("When you can play", () => {
  it("says what is empty, in its own words", async () => {
    await open();
    const section = document.getElementById("p-when");

    expect(within(section).getByText("No weekly times set.")).toBeInTheDocument();
    expect(within(section).getByText("No time away recorded.")).toBeInTheDocument();
  });

  it("moves to the next Remove when a time goes, then to “Add a time” (#1686)", async () => {
    const user = userEvent.setup();
    await open();
    const section = within(document.getElementById("p-when"));
    const add = section.getByRole("button", { name: "Add a time" });
    await user.click(add);
    await user.click(add);

    await user.click(section.getByRole("button", { name: "Remove time 2" }));
    await waitFor(() => expect(section.getByRole("button", { name: "Remove time 1" })).toHaveFocus());
    await user.click(section.getByRole("button", { name: "Remove time 1" }));
    await waitFor(() => expect(add).toHaveFocus());
  });

  it("saves the times on their own, and says so where it happened", async () => {
    // SH-139. The three saves are independent (D22): this one must not touch
    // the section above it.
    api.replaceMyAvailability.mockResolvedValue({
      windows: [{ weekday: 0, start_time: "18:00", end_time: "22:00" }],
    });
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-when");
    await user.click(within(section).getByRole("button", { name: "Add a time" }));
    await user.click(within(section).getByRole("button", { name: "Save times" }));

    await waitFor(() => expect(api.replaceMyAvailability).toHaveBeenCalledOnce());
    expect(await within(section).findByText("Saved")).toBeInTheDocument();
    // Nothing was said in the section above.
    expect(within(document.getElementById("p-you")).queryByText("Saved")).toBeNull();
  });

  it("refuses an absence whose end is before its start, without asking the server", async () => {
    // SH-142. The answer is already known here.
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-when");
    await user.type(within(section).getByLabelText("From"), "2026-10-19");
    await user.type(within(section).getByLabelText("Until"), "2026-10-11");
    await user.click(within(section).getByRole("button", { name: "Add dates" }));

    expect(await within(section).findByText("The Until date is before the From date. Choose a later Until date.")).toBeInTheDocument();
    expect(api.createMyAbsence).not.toHaveBeenCalled();
  });

  it("adds an absence and lists it", async () => {
    api.createMyAbsence.mockResolvedValue({
      id: "a1",
      start_date: "2026-10-11",
      end_date: "2026-10-19",
      note: "Lisbon",
    });
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-when");
    await user.type(within(section).getByLabelText("From"), "2026-10-11");
    await user.type(within(section).getByLabelText("Until"), "2026-10-19");
    await user.type(within(section).getByLabelText("A note"), "Lisbon");
    await user.click(within(section).getByRole("button", { name: "Add dates" }));

    expect(await within(section).findByText("2026-10-11 – 2026-10-19")).toBeInTheDocument();
    expect(within(section).getByText("Lisbon")).toBeInTheDocument();
  });
});

/* ── Connected accounts ───────────────────────────────────────────────────── */

describe("When you can play, when something fails (#1680, #1681, #1682)", () => {
  const FRIDAY = { weekday: 4, start_time: "19:00:00", end_time: "23:00:00" };
  const when = () => within(document.getElementById("p-when"));

  it("offers nothing to save while the stored times could not be read", async () => {
    api.fetchMyAvailability.mockRejectedValueOnce(new Error("Failed to fetch"));
    api.fetchMyAvailability.mockResolvedValue({ windows: [FRIDAY] });
    const user = userEvent.setup();
    await open();

    expect(when().getByText(/couldn’t load your weekly times/)).toBeInTheDocument();
    expect(when().queryByText("No weekly times set.")).toBeNull();
    expect(when().queryByRole("button", { name: "Save times" })).toBeNull();
    // The other list is its own request, and is still there.
    expect(when().getByText("No time away recorded.")).toBeInTheDocument();

    await user.click(when().getByRole("button", { name: "Try again" }));
    expect(await when().findByLabelText("From, time 1")).toHaveValue("19:00");
  });

  it("keeps a time added while the save was on its way, and does not call it saved", async () => {
    let land;
    api.fetchMyAvailability.mockResolvedValue({ windows: [FRIDAY] });
    api.replaceMyAvailability.mockReturnValue(new Promise((r) => (land = r)));
    const user = userEvent.setup();
    await open();

    await user.click(when().getByRole("button", { name: "Save times" }));
    await user.click(when().getByRole("button", { name: "Add a time" }));
    await act(async () => land({ windows: [FRIDAY] }));

    expect(when().getByLabelText("From, time 2")).toBeInTheDocument();
    expect(when().queryByText(/^Saved/)).toBeNull();
  });

  it("saves a time that runs past midnight, and says it ends the next day (#1643)", async () => {
    const LATE = { weekday: 5, start_time: "20:00:00", end_time: "01:00:00" };
    api.replaceMyAvailability.mockClear();
    api.replaceMyAvailability.mockResolvedValue({ windows: [LATE] });
    api.fetchMyAvailability.mockResolvedValue({ windows: [FRIDAY, LATE] });
    const user = userEvent.setup();
    await open();
    expect(when().getAllByText("the next day")).toHaveLength(1);
    await user.click(when().getByRole("button", { name: "Save times" }));

    expect(api.replaceMyAvailability).toHaveBeenCalledWith([FRIDAY, LATE]);
  });

  it("says a time that starts and ends at the same time is wrong, without sending it", async () => {
    api.replaceMyAvailability.mockClear();
    api.fetchMyAvailability.mockResolvedValue({
      windows: [{ weekday: 5, start_time: "20:00:00", end_time: "20:00:00" }],
    });
    const user = userEvent.setup();
    await open();
    await user.click(when().getByRole("button", { name: "Save times" }));

    expect(when().getByLabelText("Until, time 1")).toHaveAccessibleDescription(/are the same/);
    expect(api.replaceMyAvailability).not.toHaveBeenCalled();
  });

  it("says why dates could not be added, and keeps them", async () => {
    api.createMyAbsence.mockRejectedValueOnce(new Error("Failed to fetch"));
    const user = userEvent.setup();
    await open();
    fireEvent.change(when().getByLabelText("From"), { target: { value: "2027-01-02" } });
    fireEvent.change(when().getByLabelText("Until"), { target: { value: "2027-01-05" } });
    await user.click(when().getByRole("button", { name: "Add dates" }));

    expect(await when().findByText(/didn’t add your dates\. They’re still here\./)).toBeInTheDocument();
    expect(when().getByLabelText("From")).toHaveValue("2027-01-02");
  });
});

describe("Connected accounts", () => {
  it("says Discord is not linked, and how to link it", async () => {
    // SH-157: an ID cannot be typed in by hand, so the words have to name the
    // command that starts it.
    api.fetchPlatformLinks.mockResolvedValue([]);
    await open();

    const section = document.getElementById("p-accounts");
    expect(await within(section).findByText("not linked")).toBeInTheDocument();
    expect(within(section).getByText("/link")).toBeInTheDocument();
  });

  it("says when it is linked but not verified, and what that costs", async () => {
    // SH-156, SH-157: the middle of the three states, which is the one people
    // get stuck in.
    api.fetchPlatformLinks.mockResolvedValue([
      { platform: "discord", platform_user_id: "184552903117440512", verified_at: null },
    ]);
    await open();

    const section = document.getElementById("p-accounts");
    expect(await within(section).findByText("not verified yet")).toBeInTheDocument();
    expect(within(section).getByText("184552903117440512")).toBeInTheDocument();
    expect(
      within(section).getByText(/Bot features stay off until the bot has confirmed it’s you/),
    ).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Unlink Discord" })).toBeInTheDocument();
  });

  it("says when it is verified", async () => {
    api.fetchPlatformLinks.mockResolvedValue([
      {
        platform: "discord",
        platform_user_id: "184552903117440512",
        verified_at: "2026-09-01T00:00:00Z",
      },
    ]);
    await open();

    const section = document.getElementById("p-accounts");
    expect(await within(section).findByText("verified")).toBeInTheDocument();
    expect(
      within(section).getByText(/Linked and verified through the Discord bot/),
    ).toBeInTheDocument();
  });

  it("offers no Matrix form, and still unlinks one linked before (RV8, #440)", async () => {
    api.fetchPlatformLinks.mockResolvedValue([
      { platform: "matrix", platform_user_id: "@dana:amberwake.chat", verified_at: null },
    ]);
    api.removePlatformLink.mockResolvedValue(null);
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-accounts");
    expect(within(section).queryByRole("button", { name: "Link account" })).toBeNull();
    expect(within(section).getByText("Other accounts")).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: /unlink/i }));

    expect(api.removePlatformLink).toHaveBeenCalledWith("matrix");
    await waitFor(() => expect(within(section).queryByText("Other accounts")).toBeNull());
  });

  it("says when the accounts could not be loaded, and tries again (#1680)", async () => {
    api.fetchPlatformLinks.mockRejectedValueOnce(new Error("Failed to fetch"));
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-accounts");
    expect(within(section).getByText(/couldn’t load your accounts/)).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(within(section).queryByText(/couldn’t load/)).toBeNull());
  });
});

/* ── Calendar ─────────────────────────────────────────────────────────────── */

describe("Calendar", () => {
  it("offers to make a link when there is none (EX-046)", async () => {
    await open();
    const section = document.getElementById("p-cal");

    expect(
      await within(section).findByRole("button", { name: "Make a calendar link" }),
    ).toBeInTheDocument();
  });

  it("does not offer to make a link when it could not tell whether there is one (#1680)", async () => {
    api.fetchMyCalendarFeed.mockRejectedValueOnce(new Error("Failed to fetch"));
    api.fetchMyCalendarFeed.mockResolvedValue({ token: "t", feed_url: "https://qb.test/feed/t.ics" });
    const user = userEvent.setup();
    await open();

    const section = within(document.getElementById("p-cal"));
    expect(section.getByText(/couldn’t load your calendar link/)).toBeInTheDocument();
    expect(section.queryByRole("button", { name: "Make a calendar link" })).toBeNull();
    await user.click(section.getByRole("button", { name: "Try again" }));
    expect(await section.findByRole("button", { name: "Make a new link" })).toBeInTheDocument();
  });

  it("says inside the question when the link could not be turned off (#1681)", async () => {
    api.fetchMyCalendarFeed.mockResolvedValue({ token: "t", feed_url: "https://qb.test/feed/t.ics" });
    api.revokeMyCalendarFeed.mockRejectedValueOnce(new Error("Failed to fetch"));
    const user = userEvent.setup();
    await open();

    const section = within(document.getElementById("p-cal"));
    await user.click(section.getByRole("button", { name: /turn (it )?off/i }));
    const ask = await screen.findByRole("dialog");
    await user.click(within(ask).getByRole("button", { name: "Turn it off" }));
    expect(await within(ask).findByText(/The link still works\./)).toBeInTheDocument();
  });

  it("asks before replacing the link, saying what it costs", async () => {
    // SH-165: D12's confirm tier, because the old link stops at once.
    api.fetchMyCalendarFeed.mockResolvedValue({ feed_url: "https://qb.example/cal/abc.ics" });
    api.generateMyCalendarFeed.mockResolvedValue({ feed_url: "https://qb.example/cal/def.ics" });
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-cal");
    await user.click(within(section).getByRole("button", { name: "Make a new link" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/The old link stops working at once/)).toBeInTheDocument();
    expect(api.generateMyCalendarFeed).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole("button", { name: "Make a new link" }));
    await waitFor(() => expect(api.generateMyCalendarFeed).toHaveBeenCalledOnce());
  });

  it("asks before turning the link off (SH-166)", async () => {
    api.fetchMyCalendarFeed.mockResolvedValue({ feed_url: "https://qb.example/cal/abc.ics" });
    api.revokeMyCalendarFeed.mockResolvedValue(null);
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-cal");
    await user.click(within(section).getByRole("button", { name: "Turn it off" }));

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(/Calendars using it stop updating at once/),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Turn it off" }));
    await waitFor(() => expect(api.revokeMyCalendarFeed).toHaveBeenCalledOnce());
  });

  it("says the old link still works when a new one could not be made", async () => {
    // SH-167.
    api.fetchMyCalendarFeed.mockResolvedValue({ feed_url: "https://qb.example/cal/abc.ics" });
    api.generateMyCalendarFeed.mockRejectedValue(new Error("nope"));
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-cal");
    await user.click(within(section).getByRole("button", { name: "Make a new link" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Make a new link" }));

    expect(await within(section).findByText("Wayside Table couldn’t make a new link.")).toBeInTheDocument();
    expect(within(section).getByText(/The old one still works/)).toBeInTheDocument();
  });

  it("points at the grid for emailed invites, or says there is no mail at all", async () => {
    // SH-133: the toggle moved into the grid (D48), so what is left here is
    // the sentence saying where it went — or, with no mail, why there is none.
    await open();
    expect(
      await within(document.getElementById("p-cal")).findByText(
        /are under Notifications/,
      ),
    ).toBeInTheDocument();

    vi.clearAllMocks();
    api.fetchPlatformLinks.mockResolvedValue([]);
    api.fetchCampaigns.mockResolvedValue([]);
    api.fetchMyCalendarFeed.mockResolvedValue({ feed_url: null });
    api.fetchMyAvailability.mockResolvedValue({ windows: [] });
    api.fetchMyAbsences.mockResolvedValue([]);
    api.fetchNotificationSettings.mockResolvedValue(settings({ email: false }));
    await open();
    expect(
      await screen.findByText(
        "This server sends no email; use the link above.",
      ),
    ).toBeInTheDocument();
  });
});

/* ── Your data and leaving ────────────────────────────────────────────────── */

describe("Your data and leaving", () => {
  it("offers an export of each campaign you run, first (SH-144)", async () => {
    const user = userEvent.setup();
    await open();

    const section = document.getElementById("p-data");
    expect(
      await within(section).findByRole("heading", { name: "Download your data first" }),
    ).toBeInTheDocument();
    await user.click(within(section).getByRole("button", { name: "Export The Amberwake Accord" }));
    expect(api.exportCampaign).toHaveBeenCalledWith("c1", "The Amberwake Accord");
  });

  it("waits for the display name to be typed before it will delete", async () => {
    // SH-147, SH-151: D12's typed tier, and the consequence counts the
    // campaigns being left.
    const user = userEvent.setup();
    await open();

    await user.click(
      await screen.findByRole("button", { name: "Delete my account…" }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText("This takes you out of both your campaigns and can’t be undone."),
    ).toBeInTheDocument();

    const confirm = within(dialog).getByRole("button", { name: "Delete my account" });
    await user.click(confirm);
    expect(api.deleteMe).not.toHaveBeenCalled();

    await user.type(within(dialog).getByLabelText(/Type .*Dana.* to confirm/), "Dana");
    await user.click(within(dialog).getByRole("button", { name: "Delete my account" }));
    await waitFor(() => expect(api.deleteMe).toHaveBeenCalledOnce());
    // The session is ended by a POST (#1163), not by navigating to a GET.
    await waitFor(() => expect(api.signOutAndLeave).toHaveBeenCalledOnce());
  });

  it("won’t delete the account while this device is recording (#1726)", async () => {
    recorder.status = { sessionId: "s14", label: "Session 14", status: "recording" };
    try {
      await open();
      const button = await screen.findByRole("button", { name: /Delete my account…/ });
      expect(button).toHaveAccessibleDescription("Stop the recording on this device first.");
      await userEvent.click(button);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    } finally {
      recorder.status = null;
    }
  });

  describe("while they own campaigns (#644, #1872)", () => {
    const conflict = (...campaigns) =>
      Object.assign(new Error("You own one or more campaigns."), {
        status: 409,
        body: { campaigns, trash_days: 30 },
      });
    const AMBERWAKE = { id: "c1", name: "The Amberwake Accord", other_members: 4, in_trash: false };
    const LOW_ROAD = { id: "c2", name: "The Low Road", other_members: 0, in_trash: true };

    async function confirmOnce(user) {
      await open();
      await user.click(await screen.findByRole("button", { name: "Delete my account…" }));
      const dialog = await screen.findByRole("dialog");
      await user.type(within(dialog).getByLabelText(/Type .*Dana.* to confirm/), "Dana");
      await user.click(within(dialog).getByRole("button", { name: "Delete my account" }));
    }

    it("names each, who else loses it, and where to transfer it", async () => {
      api.deleteMe.mockRejectedValue(conflict(AMBERWAKE, LOW_ROAD));
      await confirmOnce(userEvent.setup());

      await screen.findByRole("heading", { name: "Delete your campaigns too?" });
      const dialog = screen.getByRole("dialog");
      expect(dialog).toHaveTextContent("deleted for good after 30 days");
      expect(within(dialog).getByText("4 other members lose it too")).toBeInTheDocument();
      expect(within(dialog).getByText("Already in the trash")).toBeInTheDocument();
      expect(
        within(dialog).getByRole("link", { name: "Open ownership settings for The Amberwake Accord" }),
      ).toHaveAttribute("href", "/campaigns/c1");
      expect(within(dialog).getAllByRole("link")).toHaveLength(1);
    });

    it("deletes them with the account, once the name is typed again", async () => {
      api.deleteMe.mockRejectedValueOnce(conflict(AMBERWAKE, LOW_ROAD)).mockResolvedValueOnce(undefined);
      const user = userEvent.setup();
      await confirmOnce(user);

      await screen.findByRole("heading", { name: "Delete your campaigns too?" });
      const dialog = screen.getByRole("dialog");
      const go = () => within(dialog).getByRole("button", { name: "Delete my account and campaigns" });
      await user.click(go());
      expect(api.deleteMe).toHaveBeenCalledOnce();
      await user.type(within(dialog).getByLabelText(/Type .*Dana.* to confirm/), "Dana");
      await user.click(go());
      await waitFor(() => expect(api.deleteMe).toHaveBeenLastCalledWith(["c1", "c2"]));
      await waitFor(() => expect(api.signOutAndLeave).toHaveBeenCalledOnce());
    });

    it("shows the list again when there is another by then", async () => {
      api.deleteMe
        .mockRejectedValueOnce(conflict(AMBERWAKE))
        .mockRejectedValueOnce(conflict(AMBERWAKE, { ...LOW_ROAD, in_trash: false }));
      const user = userEvent.setup();
      await confirmOnce(user);

      await screen.findByRole("heading", { name: "Delete your campaign too?" });
      const dialog = screen.getByRole("dialog");
      await user.type(within(dialog).getByLabelText(/Type .*Dana.* to confirm/), "Dana");
      await user.click(within(dialog).getByRole("button", { name: "Delete my account and campaign" }));
      expect(await screen.findByRole("heading", { name: "Delete your campaigns too?" })).toBeInTheDocument();
      // And the name is asked for again: they agreed to one.
      expect(screen.getByLabelText(/Type .*Dana.* to confirm/)).toHaveValue("");
      expect(screen.getByText("No other members")).toBeInTheDocument();
      expect(api.signOutAndLeave).not.toHaveBeenCalled();
    });
  });

  it("says nothing has changed when it failed for another reason (SH-149)", async () => {
    api.deleteMe.mockRejectedValue(new Error("boom"));
    const user = userEvent.setup();
    await open();

    await user.click(await screen.findByRole("button", { name: "Delete my account…" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Type .*Dana.* to confirm/), "Dana");
    await user.click(within(dialog).getByRole("button", { name: "Delete my account" }));

    expect(
      await within(dialog).findByText("Wayside Table couldn’t delete your account"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("Something went wrong on our side. Nothing has changed."),
    ).toBeInTheDocument();
  });
});
