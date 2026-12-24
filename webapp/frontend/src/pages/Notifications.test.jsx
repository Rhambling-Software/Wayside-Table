/**
 * The notification grid as a page of its own (`/profile/notifications`), which
 * is the same component Profile's `#p-notify` section renders.
 *
 * What is worth testing here is D48's one rule — **a column appears only where
 * it can work** — and that the two places the grid appears cannot drift, which
 * is why Profile's copy is asserted through the same route table.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Outlet } from "react-router";
import { RouterProvider } from "react-router/dom";
import { routes } from "../App.jsx";
// Side effect only — see Profile.test.jsx: the route-split page's own module
// graph is transformed with this file rather than inside the first test.
import "./Profile.jsx";
import "./Notifications.jsx";

const api = vi.hoisted(() => ({
  fetchNotificationSettings: vi.fn(),
  saveNotificationSettings: vi.fn(),
  muteCampaign: vi.fn(),
  unmuteCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: { id: "u1", display_name: "Dana" }, loading: false, refreshUser: vi.fn() }),
}));
vi.mock("../hooks/useTheme.jsx", () => ({ ThemeProvider: ({ children }) => children }));
vi.mock("../components/AuthGuard.jsx", () => ({ default: ({ children }) => children }));
vi.mock("../shell/AppFrame.jsx", () => ({ default: () => <Outlet /> }));

vi.mock("../api/notifications.js", () => ({
  fetchNotificationSettings: api.fetchNotificationSettings,
  saveNotificationSettings: api.saveNotificationSettings,
  muteCampaign: api.muteCampaign,
  unmuteCampaign: api.unmuteCampaign,
}));
vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  exportCampaign: vi.fn(),
}));

const RUNS = { id: "c1", name: "The Amberwake Accord", my_role: "gm" };
const PLAYS = { id: "c2", name: "Hollow & Ash", my_role: "player" };

const GRID = {
  sessions: { email: true, discord_dm: false },
  session_feedback: { email: false, discord_dm: false },
  recaps: { email: true, discord_dm: false },
  discussions: { email: false, discord_dm: false },
  wiki: { email: false, discord_dm: false },
  gm_tasks: { email: false, discord_dm: false },
};

/** What the server actually says today: nothing can send a Discord DM. */
const NOT_YET = "Discord DMs arrive with a later release.";

/**
 * A settings payload.
 *
 * `dm` defaults to **false**, because that is the only answer the server gives
 * until lane 10 (#736) builds the bot's DM path — D36 says a switch exists
 * only when it can work. `dmWhy` is which unavailable this is, and the page
 * is written against `why` rather than against any one of them.
 */
function settings({
  email = true,
  dm = false,
  dmWhy = NOT_YET,
  dmWarning = null,
  calendar = { email: false },
  digest = { email: false },
  digestWeekday = 0,
  mutes = [],
} = {}) {
  return {
    categories: Object.keys(GRID),
    channels: [
      { id: "email", available: email, why: email ? null : "No mail server is configured" },
      {
        id: "discord_dm",
        available: dm,
        why: dm ? null : dmWhy,
        warning: dm ? dmWarning : null,
        warning_kind: dm && dmWarning ? "closed" : null,
        warning_at: dm && dmWarning ? "2026-09-23T18:00:00Z" : null,
      },
    ],
    grid: structuredClone(GRID),
    calendar_invites: email ? calendar : null,
    digest: email ? digest : null,
    digest_weekday: digestWeekday,
    mutes,
  };
}

/**
 * Mount the page and wait until its settings have arrived.
 *
 * The page's title is on its first paint; the grid waits for
 * `fetchNotificationSettings`, which `useAsync`'s `immediate` starts a tick
 * after that paint, behind a Busy line. So waiting for `.doc`, or for the
 * "Notifications" heading, and then reading the grid raced the request. Wait
 * until nothing on the page is still loading.
 */
async function open(path = "/profile/notifications") {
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
  api.fetchCampaigns.mockResolvedValue([RUNS, PLAYS]);
  api.fetchNotificationSettings.mockResolvedValue(settings());
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Notifications, as a page", () => {
  it("is titled Notifications and draws the grid's eight rows", async () => {
    await open();

    expect(
      await screen.findByRole("heading", { name: "Notifications", level: 1 }),
    ).toBeInTheDocument();
    for (const name of [
      "Sessions",
      "One star, one wish",
      "Session recaps",
      "Discussions",
      "Wiki",
      "GM tasks",
      "Calendar invites",
      "Weekly digest",
    ]) {
      expect(screen.getByRole("rowheader", { name: new RegExp(`^${name}`) })).toBeInTheDocument();
    }
    // In-app is not a column of switches: the bell is the record. Five of the
    // six rows come to it; the star and wish is Home's own ask (D225), so its
    // cell says where rather than joining the "Always" count.
    expect(screen.getAllByText("Always").length).toBe(5);
    const feedback = screen.getByRole("row", { name: /One star, one wish/ });
    expect(within(feedback).getByText("On Home")).toBeInTheDocument();
  });

  it("draws no Discord DM column while nothing can send one (D36)", async () => {
    // The default payload, because it is the only one the server gives until
    // lane 10 (#736). A switch that does nothing reads as a setting somebody
    // made, so there is no switch — and the line says why in the server's own
    // words rather than guessing at a reason.
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.queryByRole("columnheader", { name: "Discord DM" })).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.getByText(NOT_YET)).toBeInTheDocument();
  });

  it("keeps the kit's fuller sentence for the one reason it was drawn for", async () => {
    // SH-157's words name where on Profile it is fixed, which "Link your
    // Discord under Connected accounts" does not; that is the one `why` the
    // component's own default beats.
    api.fetchNotificationSettings.mockResolvedValue(
      settings({ dmWhy: "Link your Discord under Connected accounts" }),
    );
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(
      screen.getByText(/Discord DMs become a choice here once your Discord is linked/),
    ).toBeInTheDocument();
  });

  it("says a bot that is not configured is the reason, when it is", async () => {
    api.fetchNotificationSettings.mockResolvedValue(
      settings({ dmWhy: "The bot is not configured" }),
    );
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.getByText("The bot is not configured")).toBeInTheDocument();
  });

  it("draws the column the day the server says it works", async () => {
    // The path lane 10 turns on, asserted now so it is not a surprise: the
    // page reads `available` and nothing else.
    api.fetchNotificationSettings.mockResolvedValue(settings({ dm: true }));
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.getByRole("columnheader", { name: "Discord DM" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Sessions Discord DM" })).toBeInTheDocument();
    expect(screen.queryByText(NOT_YET)).toBeNull();
  });

  it("says Discord can't reach you when the last DM failed (HOME-6)", async () => {
    const warning =
      "Discord couldn't deliver your last message: allow DMs from the server's members, or rejoin it.";
    api.fetchNotificationSettings.mockResolvedValue(settings({ dm: true, dmWarning: warning }));
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    // The column still works — it is a warning beside it, not a reason to
    // hide it (D36 is about whether the column exists at all).
    expect(screen.getByRole("columnheader", { name: "Discord DM" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Sessions Discord DM" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Discord can’t reach you");
    expect(screen.getByRole("alert")).toHaveTextContent(warning);
    // The drawing's warning icon sits before the column's name, which is
    // still just "Discord DM" to a screen reader.
    const header = screen.getByRole("columnheader", { name: "Discord DM" });
    expect(header.querySelector("svg")).not.toBeNull();
  });

  it("says nothing extra once Discord can reach you again", async () => {
    api.fetchNotificationSettings.mockResolvedValue(settings({ dm: true, dmWarning: null }));
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.queryByText("Discord can’t reach you")).toBeNull();
  });

  it("drops the calendar-invites row with the email column, because it is email's alone", async () => {
    // SH-133: no mail, no emailed invites, and nothing left of the row.
    api.fetchNotificationSettings.mockResolvedValue(settings({ email: false }));
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.queryByRole("columnheader", { name: "Email" })).toBeNull();
    expect(screen.queryByRole("rowheader", { name: /Calendar invites/ })).toBeNull();
  });

  it("drops the weekly-digest row with the email column, because it is email's alone", async () => {
    api.fetchNotificationSettings.mockResolvedValue(settings({ email: false }));
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.queryByRole("rowheader", { name: /Weekly digest/ })).toBeNull();
  });

  it("draws the weekly digest off, and saves it when switched on", async () => {
    api.fetchNotificationSettings.mockResolvedValue(settings());
    api.saveNotificationSettings.mockImplementation(async (body) => ({
      ...settings(),
      digest: body.digest,
    }));
    const user = userEvent.setup();
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    const select = screen.getByRole("combobox", { name: "Weekly digest Email" });
    expect(select).toHaveValue("off");
    await user.selectOptions(select, "each");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.saveNotificationSettings).toHaveBeenCalledOnce());
    expect(api.saveNotificationSettings.mock.calls[0][0].digest).toEqual({ email: true });
  });

  it("shows the digest's day only while the digest is on, and saves the chosen day", async () => {
    api.fetchNotificationSettings.mockResolvedValue(settings());
    api.saveNotificationSettings.mockImplementation(async (body) => ({
      ...settings(),
      digest: body.digest,
      digest_weekday: body.digest_weekday,
    }));
    const user = userEvent.setup();
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.queryByRole("combobox", { name: "Weekly digest day" })).toBeNull();
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Weekly digest Email" }),
      "each",
    );
    const day = screen.getByRole("combobox", { name: "Weekly digest day" });
    expect(day).toHaveValue("0");
    expect(within(day).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Monday",
      "Tuesday",
      "Wednesday",
      "Thursday",
      "Friday",
      "Saturday",
      "Sunday",
    ]);
    await user.selectOptions(day, "Friday");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.saveNotificationSettings).toHaveBeenCalledOnce());
    const body = api.saveNotificationSettings.mock.calls[0][0];
    expect(body.digest).toEqual({ email: true });
    expect(body.digest_weekday).toBe(4);
  });

  it("draws the saved digest day", async () => {
    api.fetchNotificationSettings.mockResolvedValue(
      settings({ digest: { email: true }, digestWeekday: 6 }),
    );
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.getByRole("combobox", { name: "Weekly digest day" })).toHaveValue("6");
  });

  it("sends the grid and the calendar invites in one save", async () => {
    // `dm: true` on purpose: the switch is the only control on this page that
    // writes a `discord_dm` cell, and the save has to carry it when there is
    // one. It is the path lane 10 (#736) turns on.
    api.fetchNotificationSettings.mockResolvedValue(settings({ dm: true }));
    api.saveNotificationSettings.mockImplementation(async (body) => ({
      ...settings({ dm: true }),
      grid: { ...GRID, ...body.grid },
      calendar_invites: body.calendar_invites ?? { email: false },
    }));
    const user = userEvent.setup();
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    await user.selectOptions(screen.getByRole("combobox", { name: "Wiki Email" }), "each");
    await user.click(screen.getByRole("switch", { name: "Sessions Discord DM" }));
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Calendar invites Email" }),
      "each",
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.saveNotificationSettings).toHaveBeenCalledOnce());
    const body = api.saveNotificationSettings.mock.calls[0][0];
    expect(body.grid.wiki.email).toBe(true);
    expect(body.grid.sessions.discord_dm).toBe(true);
    expect(body.calendar_invites).toEqual({ email: true });
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("mutes a campaign at once, and says since when", async () => {
    // IS-165. A mute is a thing you do, not a preference you are drafting, so
    // it does not wait for Save.
    api.muteCampaign.mockResolvedValue(null);
    const user = userEvent.setup();
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    expect(screen.getAllByText("As above")).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: "Mute Hollow & Ash" }));

    await waitFor(() => expect(api.muteCampaign).toHaveBeenCalledWith("c2"));
    expect(await screen.findByText(/^Muted since .*: only the bell$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unmute Hollow & Ash" })).toBeInTheDocument();
    expect(api.saveNotificationSettings).not.toHaveBeenCalled();
  });

  it("unmutes one the server already had muted", async () => {
    api.fetchNotificationSettings.mockResolvedValue(
      settings({
        mutes: [
          { campaign_id: "c2", campaign_name: "Hollow & Ash", muted_at: "2026-09-18T10:00:00Z" },
        ],
      }),
    );
    api.unmuteCampaign.mockResolvedValue(null);
    const user = userEvent.setup();
    await open();
    await screen.findByRole("heading", { name: "Notifications", level: 1 });

    await user.click(await screen.findByRole("button", { name: "Unmute Hollow & Ash" }));
    await waitFor(() => expect(api.unmuteCampaign).toHaveBeenCalledWith("c2"));
    expect(await screen.findByRole("button", { name: "Mute Hollow & Ash" })).toBeInTheDocument();
  });

  it("does not say you are in no campaign when the list failed to load (#1680)", async () => {
    api.fetchCampaigns.mockRejectedValueOnce(new Error("Failed to fetch"));
    const user = userEvent.setup();
    await open();

    expect(screen.getByText(/couldn’t load your campaigns/)).toBeInTheDocument();
    expect(screen.queryByText(/not in a campaign yet/)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Mute Hollow & Ash" })).toBeInTheDocument();
  });

  it("keeps both of two campaigns muted in quick succession (#1682)", async () => {
    const land = {};
    api.muteCampaign.mockImplementation((id) => new Promise((r) => (land[id] = () => r(null))));
    const user = userEvent.setup();
    await open();
    await user.click(screen.getByRole("button", { name: "Mute Hollow & Ash" }));
    await user.click(screen.getByRole("button", { name: `Mute ${RUNS.name}` }));
    await act(async () => land.c2());
    await act(async () => land[RUNS.id]());

    expect(screen.getByRole("button", { name: "Unmute Hollow & Ash" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Unmute ${RUNS.name}` })).toBeInTheDocument();
  });

  it("keeps a switch changed while the save was on its way, still unsaved (#1682)", async () => {
    let land;
    api.saveNotificationSettings.mockReturnValue(new Promise((r) => (land = r)));
    const user = userEvent.setup();
    await open();
    const digest = () => screen.getByRole("combobox", { name: "Weekly digest Email" });
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Calendar invites Email" }),
      "each",
    );
    await user.click(screen.getByRole("button", { name: /^Save/ }));
    await user.selectOptions(digest(), "each");
    await act(async () => land(settings({ calendar: { email: true } })));

    expect(digest()).toHaveValue("each");
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("says it could not be loaded, with a way to try again", async () => {
    api.fetchNotificationSettings.mockRejectedValue(new Error("nope"));
    await open();

    expect(
      await screen.findByText("Your notification settings could not be loaded"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("the same grid inside Profile", () => {
  it("is the Notifications section of the page, not a second copy of it", async () => {
    vi.doMock("../api/auth.js", () => ({ updateMe: vi.fn(), deleteMe: vi.fn() }));
    await open("/profile");

    const section = document.getElementById("p-notify");
    expect(section).not.toBeNull();
    expect(
      await within(section).findByRole("rowheader", { name: /^Session recaps/ }),
    ).toBeInTheDocument();
    // And only one of it on the page.
    expect(screen.getAllByRole("rowheader", { name: /^Session recaps/ })).toHaveLength(1);
  });
});
