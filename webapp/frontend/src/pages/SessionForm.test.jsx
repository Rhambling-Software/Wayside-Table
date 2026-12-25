/**
 * The session form (CAMP-3, #729, lane 3) — a page at two addresses, and every
 * branch the drawing gives it: the three ways of deciding a time, the series
 * that removes "What it’s about", a campaign with no timezone, fewer than two
 * times, a creation that failed, and the same form editing one.
 *
 * **The clock is the thing to read carefully here.** The form *authors*
 * instants and displays none, so everything on it is a wall clock in the
 * campaign's zone; D17 — one time, the reader's own — is about printing a
 * session afterwards and is tested in `utils/when.test.js`. A recurrence rule
 * is not an instant at all (`CA-137`), and the two assertions below that pin
 * the wire format are the difference between a schedule and a timestamp.
 *
 * **Nothing depends on the wall clock.** Every date is a fixture; the only
 * "now" the page has is the one the picker is given.
 *
 * The fiction is the prototype's: Dana Whitlock runs The Amberwake Accord;
 * Priya Raghunathan plays Ossian Vale.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import SessionForm, { TOO_FEW_TIMES, offGridNote } from "./SessionForm.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as availabilityApi from "../api/availability.js";
import * as sessionsApi from "../api/sessions.js";
import * as seriesApi from "../api/series.js";
import { ApiError } from "../api/client.js";

const mockNavigate = vi.fn();
const { routeParams } = vi.hoisted(() => ({ routeParams: { value: { id: "campaign-1" } } }));

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => routeParams.value,
  };
});

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchSessionTitleSuggestions: vi.fn(),
  regenerateSessionTitleSuggestions: vi.fn(),
}));
vi.mock("../api/availability.js", () => ({ fetchCampaignAvailability: vi.fn() }));
vi.mock("../api/sessions.js", () => ({
  createSession: vi.fn(),
  fetchSession: vi.fn(),
  updateSession: vi.fn(),
}));
vi.mock("../api/series.js", () => ({ createSeries: vi.fn() }));

/* The times this page writes are the campaign's own clock, so the reader's is
   set explicitly — and deliberately set to a *different* one in one test, to
   show the value does not move with it. */
process.env.TZ = "America/Chicago";

const CAMPAIGN = {
  id: "campaign-1",
  name: "The Amberwake Accord",
  game_system: "Pathfinder 2e",
  timezone: "America/Chicago",
  default_scheduling_mode: null,
};

const IDEAS = [
  { title: "The Coast Road", description: "The fog road north, and a bell somewhere ahead of them." },
  { title: "What the Surveyors Want", description: "The Tidewatch wants its ledger back." },
];

const SESSION_14 = {
  id: "s-14",
  campaign_id: "campaign-1",
  title: "The Drowned Halls",
  description: "Flooded passage, an abandoned camp, and a ledger with a wren on it.",
  status: "completed",
  updated_at: "2026-09-16T12:00:00Z",
};

const CANCELLED = {
  id: "s-9",
  campaign_id: "campaign-1",
  title: "A Civil Matter",
  description: "The assayer is still waiting.",
  status: "cancelled",
};

function setup({
  role = "gm",
  campaign = CAMPAIGN,
  editing = false,
  session = SESSION_14,
  params = { id: "campaign-1" },
  entry = "/campaigns/campaign-1/sessions/new",
  suggestions = IDEAS,
} = {}) {
  routeParams.value = params;
  campaignsApi.fetchCampaigns.mockResolvedValue([{ ...campaign, my_role: role }]);
  campaignsApi.fetchCampaign.mockResolvedValue(campaign);
  campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions });
  availabilityApi.fetchCampaignAvailability.mockResolvedValue({ times: [], members: [] });
  sessionsApi.fetchSession.mockResolvedValue(session);
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <SessionForm editing={editing} />
    </MemoryRouter>,
  );
}

/** The picker for one row, by the name its label gives the group (CA-214). */
const picker = (name) => screen.getByRole("group", { name });
const setDay = (group, v) =>
  fireEvent.change(within(group).getByLabelText("Day"), { target: { value: v } });
const setHour = (group, v) =>
  userEvent.selectOptions(within(group).getByRole("combobox", { name: "Hour" }), v);

/** A whole time in one call: the day, then the hour, as a person would. */
async function setTime(name, day, hour) {
  const group = picker(name);
  setDay(group, day);
  await setHour(picker(name), hour);
}

const mode = (name) => screen.getByRole("radio", { name });

beforeEach(() => {
  mockNavigate.mockReset();
  routeParams.value = { id: "campaign-1" };
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── A page, not a dialog (`CA-123`) ──────────────────────────────────────── */

describe("the session form · a page of its own", () => {
  it("opens as a document, and Cancel is the way back", async () => {
    setup();

    expect(await screen.findByRole("heading", { name: "A new session", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("Sessions · New")).toBeInTheDocument();
    expect(
      screen.getByText("Pick a time yourself, or offer 2 to 5 and let the table choose."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/sessions",
    );
  });

  it("says it is fetching, and says so with a way on when it could not", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchCampaign.mockImplementation(() => new Promise(() => {}));
    campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "gm" }]);
    const { unmount } = render(
      <MemoryRouter>
        <SessionForm />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Loading the form…")).toBeInTheDocument();
    unmount();

    campaignsApi.fetchCampaign.mockRejectedValue(new Error("network down"));
    render(
      <MemoryRouter>
        <SessionForm />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Wayside Table couldn’t load this page.")).toBeInTheDocument();

    campaignsApi.fetchCampaign.mockResolvedValue(CAMPAIGN);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "A new session" })).toBeInTheDocument();
  });

  it("tries again with the read that failed, whichever it was (#1733)", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchCampaign.mockResolvedValue(CAMPAIGN);
    campaignsApi.fetchCampaigns.mockRejectedValue(new Error("network down"));
    render(
      <MemoryRouter>
        <SessionForm />
      </MemoryRouter>,
    );
    expect(await screen.findByText("Wayside Table couldn’t load this page.")).toBeInTheDocument();
    campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "gm" }]);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "A new session" })).toBeInTheDocument();
  });

  // D65: putting a session up is GM-gated on the server, so a player who
  // followed a link is told whose page it is rather than filling in a form
  // that will be refused.
  it("tells a player whose page this is", async () => {
    setup({ role: "player" });

    expect(await screen.findByText("This page is for the GM")).toBeInTheDocument();
    expect(
      screen.getByText("Creating a session is the GM’s job."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
  });
});

/* ── How the time gets picked (`CA-130`, `CA-131`) ────────────────────────── */

describe("the session form · how the time gets picked", () => {
  it("names the three by what the GM is deciding, and says what each means", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    expect(mode("Let them vote")).toHaveAttribute("aria-checked", "true");
    expect(
      screen.getByText(
        "2 to 5 options. Everyone picks what works, and the vote stays open until you confirm one.",
      ),
    ).toBeInTheDocument();

    await user.click(mode("I know the time"));
    expect(
      screen.getByText("Confirmed right away. Wayside Table asks everyone whether they’re in."),
    ).toBeInTheDocument();

    await user.click(mode("Pencil it in"));
    expect(
      screen.getByText(
        "A time that isn’t final. People’s availability may change, and Wayside Table won’t put the session on the calendar yet.",
      ),
    ).toBeInTheDocument();
  });

  it("offers the campaign's own preference first, when it has one (#727)", async () => {
    setup({ campaign: { ...CAMPAIGN, default_scheduling_mode: "tentative" } });

    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    expect(mode("Pencil it in")).toHaveAttribute("aria-checked", "true");
    // One row, not two: a pencilled-in session is one time.
    expect(screen.getAllByRole("group", { name: /When/ })).toHaveLength(1);
  });

  it("ignores a preference the form has no control for", async () => {
    setup({ campaign: { ...CAMPAIGN, default_scheduling_mode: "sortition" } });

    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    expect(mode("Let them vote")).toHaveAttribute("aria-checked", "true");
  });

  // `CA-131`. Today's form keeps a hidden flag that switching the mode clears
  // without saying so; here the switch is inside the mode it belongs to, so
  // leaving takes the whole block away in front of the GM.
  it("keeps the recurring switch inside the mode it applies to", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    expect(
      screen.queryByRole("switch", { name: "Make this a recurring series" }),
    ).not.toBeInTheDocument();

    await user.click(mode("I know the time"));
    const toggle = screen.getByRole("switch", { name: "Make this a recurring series" });
    await user.click(toggle);
    expect(screen.getByRole("radiogroup", { name: "How often" })).toBeInTheDocument();

    await user.click(mode("Let them vote"));
    expect(screen.queryByRole("radiogroup", { name: "How often" })).not.toBeInTheDocument();

    // And nothing was kept behind the GM's back: coming back, it is off.
    await user.click(mode("I know the time"));
    expect(screen.getByRole("switch", { name: "Make this a recurring series" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
  });
});

/* ── The times (`CA-214`, `CA-134`, `CA-133`, `CA-215`) ───────────────────── */

describe("the session form · the times", () => {
  it("is a day and three small choices, not a box to type a time into", async () => {
    setup();

    const group = await screen.findByRole("group", {
      name: "The times they choose between, number 1",
    });
    expect(within(group).getByLabelText("Day")).toHaveAttribute("type", "date");
    expect(within(group).getByRole("combobox", { name: "Hour" })).toBeInTheDocument();
    expect(within(group).getByRole("combobox", { name: "Minute" })).toBeInTheDocument();
    expect(within(group).getByRole("combobox", { name: "AM or PM" })).toBeInTheDocument();
  });

  it("starts a vote on two, adds up to five, and takes one back out (CA-134)", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    expect(screen.getAllByRole("group", { name: /The times they choose between/ })).toHaveLength(2);
    // Two is the fewest a vote can have, so neither can be removed yet.
    expect(screen.queryByRole("button", { name: "Remove the time" })).not.toBeInTheDocument();

    const add = screen.getByRole("button", { name: "+ Add another time (up to 5)" });
    await user.click(add);
    await user.click(add);
    await user.click(add);
    expect(screen.getAllByRole("group", { name: /The times they choose between/ })).toHaveLength(5);
    expect(screen.queryByRole("button", { name: /Add another time/ })).not.toBeInTheDocument();

    await user.click(screen.getAllByRole("button", { name: "Remove the time" })[0]);
    expect(screen.getAllByRole("group", { name: /The times they choose between/ })).toHaveLength(4);
  });

  it("warns who cannot make a time, and says the warning is a nudge (CA-133)", async () => {
    setup();
    availabilityApi.fetchCampaignAvailability.mockResolvedValue({
      times: ["2026-09-23T01:00:00.000Z"],
      members: [
        { user_id: "u-ade", display_name: "Ade", verdicts: ["unavailable"] },
        { user_id: "u-ines", display_name: "Ines", verdicts: ["absent"] },
        { user_id: "u-priya", display_name: "Priya", verdicts: ["available"] },
      ],
    });

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await setTime("The times they choose between, number 1", "2026-09-22", "8");

    expect(await screen.findByText("2 unavailable: Ade, Ines")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Warnings come from the availability people set on their profiles. They don’t stop you from picking a time.",
      ),
    ).toBeInTheDocument();
  });

  it("asks about the instant the campaign's clock means, not the reader's", async () => {
    setup();

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await setTime("The times they choose between, number 1", "2026-09-22", "8");

    await waitFor(() => expect(availabilityApi.fetchCampaignAvailability).toHaveBeenCalled());
    const [, times] = availabilityApi.fetchCampaignAvailability.mock.calls.at(-1);
    // 8pm on 22 September in Chicago is 01:00 UTC on the 23rd.
    expect(times).toEqual(["2026-09-23T01:00:00.000Z"]);
  });

  it("lets a warning go rather than the form, when it cannot be read", async () => {
    setup();
    availabilityApi.fetchCampaignAvailability.mockRejectedValue(new Error("network down"));

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await setTime("The times they choose between, number 1", "2026-09-22", "8");

    await waitFor(() => expect(availabilityApi.fetchCampaignAvailability).toHaveBeenCalled());
    expect(screen.queryByText(/unavailable —/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create the session" })).toBeInTheDocument();
  });

  it("says why a minute looks odd rather than moving it (CA-215)", () => {
    expect(offGridNote("2026-09-22T20:07")).toBe(
      "Kept at 8:07 PM, a time set before the picker offered quarter hours. Choose another minute to change it.",
    );
    expect(offGridNote("2026-09-22T20:15")).toBeNull();
    expect(offGridNote("2026-09-22")).toBeNull();
    expect(offGridNote(null)).toBeNull();
  });
});

/* ── The campaign has no timezone yet (`CA-132`) ──────────────────────────── */

describe("the session form · which clock these times are on", () => {
  it("names the campaign's own clock when it has one", async () => {
    setup();

    expect(
      await screen.findByText(/America\/Chicago, the campaign’s time zone/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/The campaign has no time zone yet/)).not.toBeInTheDocument();
  });

  it("says so, and offers the fix, when the campaign has none", async () => {
    setup({ campaign: { ...CAMPAIGN, timezone: null } });

    // It falls back to the reader's device, and says that is what it is doing:
    // without a campaign zone the form cannot mean anything by "8 PM".
    expect(await screen.findByText(/The campaign has no time zone yet/)).toHaveTextContent(
      "your device’s time zone, America/Chicago. The campaign has no time zone yet.",
    );
    expect(screen.getByRole("link", { name: "Set the campaign’s time zone" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/settings/general",
    );
    expect(
      screen.getByText(/so that a Monday is the same day to everyone\./),
    ).toBeInTheDocument();
  });
});

/* ── Creating (`CA-142`), and not (`CA-141`, `SE-019`) ────────────────────── */

describe("the session form · creating one", () => {
  it("sends the times as instants the campaign's clock means", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.createSession.mockResolvedValue({ id: "s-15" });

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await user.type(screen.getByLabelText("Title"), "Ninety Miles of Fog");
    await setTime("The times they choose between, number 1", "2026-09-22", "8");
    await setTime("The times they choose between, number 2", "2026-09-23", "7");
    await user.click(screen.getByRole("button", { name: "Create the session" }));

    await waitFor(() => expect(sessionsApi.createSession).toHaveBeenCalled());
    expect(sessionsApi.createSession).toHaveBeenCalledWith("campaign-1", {
      title: "Ninety Miles of Fog",
      description: null,
      scheduling_mode: "vote",
      proposed_times: ["2026-09-23T01:00:00.000Z", "2026-09-24T00:00:00.000Z"],
    });
    expect(mockNavigate).toHaveBeenCalledWith("/sessions/s-15");
  });

  it("does not move those times when the reader is somewhere else", async () => {
    const tz = process.env.TZ;
    process.env.TZ = "Pacific/Auckland";
    try {
      const user = userEvent.setup();
      setup();
      sessionsApi.createSession.mockResolvedValue({ id: "s-15" });

      await screen.findByRole("group", { name: "The times they choose between, number 1" });
      await setTime("The times they choose between, number 1", "2026-09-22", "8");
      await setTime("The times they choose between, number 2", "2026-09-23", "7");
      await user.click(screen.getByRole("button", { name: "Create the session" }));

      await waitFor(() => expect(sessionsApi.createSession).toHaveBeenCalled());
      // The same instants: eight o'clock at the table, wherever the GM is.
      expect(sessionsApi.createSession.mock.calls[0][1].proposed_times).toEqual([
        "2026-09-23T01:00:00.000Z",
        "2026-09-24T00:00:00.000Z",
      ]);
    } finally {
      process.env.TZ = tz;
    }
  });

  it("turns both buttons off while it is being made (CA-142)", async () => {
    const user = userEvent.setup();
    setup();
    let release;
    sessionsApi.createSession.mockImplementation(() => new Promise((r) => { release = r; }));

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await setTime("The times they choose between, number 1", "2026-09-22", "8");
    await setTime("The times they choose between, number 2", "2026-09-23", "7");
    await user.click(screen.getByRole("button", { name: "Create the session" }));

    const creating = await screen.findByRole("button", { name: /Creating…/ });
    expect(creating).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("link", { name: "Cancel" })).not.toHaveAttribute("href");
    release({ id: "s-15" });
  });

  it("asks for at least two times before it asks the server (SE-019)", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await setTime("The times they choose between, number 1", "2026-09-22", "8");
    await user.click(screen.getByRole("button", { name: "Create the session" }));

    expect(await screen.findByText(TOO_FEW_TIMES)).toBeInTheDocument();
    expect(sessionsApi.createSession).not.toHaveBeenCalled();
  });

  it("asks for one time before it confirms a session outright", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    await user.click(mode("I know the time"));
    await user.click(screen.getByRole("button", { name: "Create the session" }));

    expect(
      await screen.findByText("Choose a time, or let the table vote on a few."),
    ).toBeInTheDocument();
    expect(sessionsApi.createSession).not.toHaveBeenCalled();
  });

  it("says nothing was saved when it was not created (CA-141)", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.createSession.mockRejectedValue(new Error("the server didn’t answer"));

    await screen.findByRole("group", { name: "The times they choose between, number 1" });
    await setTime("The times they choose between, number 1", "2026-09-22", "8");
    await setTime("The times they choose between, number 2", "2026-09-23", "7");
    await user.click(screen.getByRole("button", { name: "Create the session" }));

    expect(
      await screen.findByText(
        /Wayside Table couldn’t create the session: the server didn’t answer\. Nothing was saved\. Try again\./,
      ),
    ).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});

/* ── Making it a series (`CA-129`, `CA-135`–`CA-140`, `CA-142`, `CA-124`) ── */

describe("the session form · making a series", () => {
  const openSeries = async (user) => {
    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    await user.click(mode("I know the time"));
    await user.click(screen.getByRole("switch", { name: "Make this a recurring series" }));
  };

  it("takes What it’s about away, because a template cannot describe fifty evenings (CA-129)", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByRole("radiogroup", { name: "How the time gets picked" });
    expect(screen.getByLabelText(/What it’s about/)).toBeInTheDocument();
    expect(screen.getByLabelText("Title")).toBeInTheDocument();

    await openSeries(user);

    expect(screen.queryByLabelText(/What it’s about/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Title template")).toBeInTheDocument();
    expect(screen.getByText(/^The series gives every session it makes this title\. Without one, Wayside Table names each by its number, like Session 16\.$/)).toBeInTheDocument();
  });

  it("offers the three cadences, the day, the length and the three ways of ending", async () => {
    const user = userEvent.setup();
    setup();
    await openSeries(user);

    const often = screen.getByRole("radiogroup", { name: "How often" });
    expect(within(often).getByRole("radio", { name: "Every week" })).toBeInTheDocument();
    expect(within(often).getByRole("radio", { name: "Every other week" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(
      within(often).getByRole("radio", { name: "Every month, same weekday" }),
    ).toBeInTheDocument();

    expect(screen.getByLabelText("Which day")).toBeInTheDocument();
    expect(screen.getByLabelText("How long")).toHaveValue("180");
    expect(screen.getByRole("radio", { name: /Never/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /On a date/ })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /After a number of sessions/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Make the series" })).toBeInTheDocument();
  });

  it("takes the weekday from the first evening, until the GM says otherwise", async () => {
    const user = userEvent.setup();
    setup();
    await openSeries(user);

    // 22 September 2026 is a Tuesday.
    await setTime("Starting", "2026-09-22", "8");
    expect(screen.getByLabelText("Which day")).toHaveValue("1");
    expect(screen.getByText("The first one. The rest follow every other Tuesday.")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Which day"), "0");
    expect(screen.getByText("The first one. The rest follow every other Monday.")).toBeInTheDocument();
  });

  // `CA-137`. A rule is a wall clock in a named zone, not a moment: a series
  // stored as an instant would drift an hour twice a year.
  it("says the rule keeps the campaign's clock whatever the clocks do", async () => {
    const user = userEvent.setup();
    setup();
    await openSeries(user);
    await setTime("Starting", "2026-09-21", "8");

    expect(
      screen.getByText("In the campaign’s time zone, CDT, even when the clocks change."),
    ).toBeInTheDocument();
  });

  it("sends the rule as a wall clock and a date, and never as an instant", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.createSeries.mockResolvedValue({ id: "series-1" });
    await openSeries(user);

    await user.type(screen.getByLabelText("Title template"), "Amberwake");
    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("button", { name: "Make the series" }));

    await waitFor(() => expect(seriesApi.createSeries).toHaveBeenCalled());
    expect(seriesApi.createSeries).toHaveBeenCalledWith("campaign-1", {
      cadence: "biweekly",
      weekday: 0,
      time_of_day: "20:00",
      start_date: "2026-09-21",
      until_date: null,
      count: null,
      default_duration_minutes: 180,
      title_template: "Amberwake",
    });
    const sent = seriesApi.createSeries.mock.calls[0][1];
    expect(sent.time_of_day).not.toMatch(/Z|\+/);
    expect(sent).not.toHaveProperty("proposed_times");
  });

  it("carries the count when the series ends after a number of sessions", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.createSeries.mockResolvedValue({ id: "series-1" });
    await openSeries(user);

    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("radio", { name: /After a number of sessions/ }));
    await user.clear(screen.getByLabelText("How many sessions"));
    await user.type(screen.getByLabelText("How many sessions"), "12");
    await user.click(screen.getByRole("button", { name: "Make the series" }));

    await waitFor(() =>
      expect(seriesApi.createSeries).toHaveBeenCalledWith(
        "campaign-1",
        expect.objectContaining({ count: 12, until_date: null }),
      ),
    );
  });

  it("carries the last day when the series ends on one", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.createSeries.mockResolvedValue({ id: "series-1" });
    await openSeries(user);

    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("radio", { name: /On a date/ }));
    fireEvent.change(screen.getByLabelText("The last day it may fall on"), {
      target: { value: "2027-06-01" },
    });
    await user.click(screen.getByRole("button", { name: "Make the series" }));

    await waitFor(() =>
      expect(seriesApi.createSeries).toHaveBeenCalledWith(
        "campaign-1",
        expect.objectContaining({ until_date: "2027-06-01", count: null }),
      ),
    );
  });

  it("won't make a series until the campaign has a time zone (#1731)", async () => {
    const user = userEvent.setup();
    setup({ campaign: { ...CAMPAIGN, timezone: null } });
    await openSeries(user);

    // This device's zone is what one session is read in, and never a series.
    expect(document.body.textContent).not.toMatch(/your device’s time zone/);
    expect(
      screen.getByText(/before you make a series\. Its sessions follow the campaign’s clock\./),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set the campaign’s time zone" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/settings/general",
    );

    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("button", { name: "Make the series" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Set the campaign’s time zone, then make the series.",
    );
    expect(seriesApi.createSeries).not.toHaveBeenCalled();
  });

  it("asks for the first evening, and for an end it was told to have", async () => {
    const user = userEvent.setup();
    setup();
    await openSeries(user);

    await user.click(screen.getByRole("button", { name: "Make the series" }));
    expect(
      await screen.findByText("Choose a day and a time for the first one."),
    ).toBeInTheDocument();

    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("radio", { name: /On a date/ }));
    await user.click(screen.getByRole("button", { name: "Make the series" }));
    expect(await screen.findByText("Choose the day it ends on.")).toBeInTheDocument();
    expect(seriesApi.createSeries).not.toHaveBeenCalled();
  });

  // `CA-124`. The confirmation belongs where the sessions will appear, and it
  // is carried in the navigation rather than the address: a thing said once.
  it("lands on the sessions list, saying the series was made", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.createSeries.mockResolvedValue({ id: "series-1" });
    await openSeries(user);

    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("button", { name: "Make the series" }));

    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1/sessions", {
        state: { seriesMade: "series-1" },
      }),
    );
  });

  it("says nothing was saved when the series was not made", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.createSeries.mockRejectedValue(new Error("the server didn’t answer"));
    await openSeries(user);

    await setTime("Starting", "2026-09-21", "8");
    await user.click(screen.getByRole("button", { name: "Make the series" }));

    expect(
      await screen.findByText(
        /Wayside Table couldn’t make the series: the server didn’t answer\. Nothing was saved\. Try again\./,
      ),
    ).toBeInTheDocument();
  });

  it("does not warn about who is free, because a rule is not one evening", async () => {
    const user = userEvent.setup();
    setup();
    await openSeries(user);

    await setTime("Starting", "2026-09-21", "8");
    await waitFor(() =>
      expect(availabilityApi.fetchCampaignAvailability).not.toHaveBeenCalled(),
    );
  });
});

/* ── Reused from a canceled session (`CA-148`) ───────────────────────────── */

describe("the session form · reused from a canceled session", () => {
  it("arrives with its title and description, and says where they came from", async () => {
    setup({ entry: "/campaigns/campaign-1/sessions/new?reuse=s-9", session: CANCELLED });

    expect(await screen.findByDisplayValue("A Civil Matter")).toBeInTheDocument();
    expect(screen.getByDisplayValue("The assayer is still waiting.")).toBeInTheDocument();
    expect(
      screen.getByText(/From A Civil Matter: its title and what it was about\./),
    ).toHaveTextContent("The time is yours to pick again.");
  });

  it("does not bring the cancelled session's time with it", async () => {
    setup({ entry: "/campaigns/campaign-1/sessions/new?reuse=s-9", session: CANCELLED });

    await screen.findByDisplayValue("A Civil Matter");
    const group = picker("The times they choose between, number 1");
    expect(within(group).getByLabelText("Day")).toHaveValue("");
  });
});

/* ── Editing one (`SE-011`, `SE-012`) ─────────────────────────────────────── */

describe("the session form · editing one", () => {
  const editing = {
    editing: true,
    params: { id: "s-14" },
    entry: "/sessions/s-14/edit",
  };

  it("is the same form, named for the session it is editing", async () => {
    setup(editing);

    expect(
      await screen.findByRole("heading", { name: "Edit The Drowned Halls", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Sessions · The Drowned Halls")).toBeInTheDocument();
    expect(screen.getByDisplayValue("The Drowned Halls")).toBeInTheDocument();
    expect(
      screen.getByText(
        "The title and what it’s about. You can change its time on the session page.",
      ),
    ).toBeInTheDocument();
  });

  it("offers the same title ideas a new session has (SE-012)", async () => {
    setup(editing);

    expect(await screen.findByRole("button", { name: "The Coast Road" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Regenerate/ })).toBeInTheDocument();
  });

  it("edits the title and what it is about, and nothing else", async () => {
    setup(editing);

    await screen.findByDisplayValue("The Drowned Halls");
    // Moving it is the session page's, and changing how it was scheduled is
    // not an edit at all.
    expect(
      screen.queryByRole("radiogroup", { name: "How the time gets picked" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: /When/ })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("switch", { name: "Make this a recurring series" }),
    ).not.toBeInTheDocument();
  });

  it("saves the edit against the version it loaded, and goes back to the session", async () => {
    const user = userEvent.setup();
    setup(editing);
    sessionsApi.updateSession.mockResolvedValue({ ...SESSION_14, title: "The Drowned Halls II" });

    const title = await screen.findByDisplayValue("The Drowned Halls");
    await user.clear(title);
    await user.type(title, "The Drowned Halls II");
    await user.click(screen.getByRole("button", { name: "Save the session" }));

    await waitFor(() => expect(sessionsApi.updateSession).toHaveBeenCalled());
    expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-14", {
      title: "The Drowned Halls II",
      description: SESSION_14.description,
      expected_updated_at: "2026-09-16T12:00:00Z",
    });
    expect(mockNavigate).toHaveBeenCalledWith("/sessions/s-14");
  });

  it("says nothing was saved when the edit did not go through", async () => {
    const user = userEvent.setup();
    setup(editing);
    sessionsApi.updateSession.mockRejectedValue(new Error("the server didn’t answer"));

    await screen.findByDisplayValue("The Drowned Halls");
    await user.click(screen.getByRole("button", { name: "Save the session" }));

    expect(
      await screen.findByText(
        /Wayside Table couldn’t save the session: the server didn’t answer\. Try again\./,
      ),
    ).toBeInTheDocument();
  });

  it("keeps what was typed when someone else changed the session, and the next save goes through (#1732)", async () => {
    const user = userEvent.setup();
    setup(editing);
    sessionsApi.updateSession.mockImplementation(async (_id, body) => {
      if (body.expected_updated_at !== "2026-09-16T13:00:00Z") {
        throw new ApiError("This session changed since you opened it.", 409);
      }
      return {};
    });
    const title = await screen.findByDisplayValue("The Drowned Halls");
    await user.type(title, " II");
    sessionsApi.fetchSession.mockResolvedValue({
      ...SESSION_14,
      title: "Another GM’s title",
      updated_at: "2026-09-16T13:00:00Z",
    });
    await user.click(screen.getByRole("button", { name: "Save the session" }));

    expect(await screen.findByText(/Someone else changed this session while you were editing/)).toBeInTheDocument();
    expect(title).toHaveValue("The Drowned Halls II");
    expect(mockNavigate).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Save the session" }));
    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith("/sessions/s-14"));
  });

  it("goes back to the session it is editing, not to the list", async () => {
    setup(editing);

    expect(await screen.findByRole("link", { name: "Cancel" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
  });

  it("names a session with no title by what it is, not by a number (#760)", async () => {
    setup({ ...editing, session: { ...SESSION_14, title: null } });

    expect(
      await screen.findByRole("heading", { name: "Edit this session", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Session 1\d/ })).not.toBeInTheDocument();
  });
});

/* ── The title ideas, in the form (`CA-125`, `CA-126`) ────────────────────── */

describe("the session form · the title ideas", () => {
  it("fills the title in, and the description only when it is empty", async () => {
    const user = userEvent.setup();
    setup();

    await user.click(await screen.findByRole("button", { name: "The Coast Road" }));
    expect(screen.getByLabelText("Title")).toHaveValue("The Coast Road");
    expect(screen.getByLabelText(/What it’s about/)).toHaveValue(
      "The fog road north, and a bell somewhere ahead of them.",
    );

    // An idea never overwrites something somebody wrote.
    await user.click(screen.getByRole("button", { name: "What the Surveyors Want" }));
    expect(screen.getByLabelText("Title")).toHaveValue("What the Surveyors Want");
    expect(screen.getByLabelText(/What it’s about/)).toHaveValue(
      "The fog road north, and a bell somewhere ahead of them.",
    );
  });
});
