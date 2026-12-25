/**
 * A recurring series (CAMP-4, #729, lane 3) — read, managed, stopped, and one
 * session taken out of it.
 *
 * The card is the GM's and lives above the sessions it made; the line under a
 * session's title is the other half of `IS-368`. Every state the drawing gives
 * it is here: the summary, a stopped rule still listed, the scope question
 * (`CA-154`), stopping with and without cancelling what it already made
 * (`CA-155`), and taking one out (`SE-024`).
 *
 * **Nothing reads the wall clock.** "Which sessions would this change?" is a
 * comparison against `now`, so the fixtures are pinned to a frozen one and the
 * component's own `useMinute` is stubbed to it (#755).
 *
 * The fiction is the prototype's: Dana Whitlock runs The Amberwake Accord,
 * which has met every other Monday since March.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SeriesManager, { TakeOut, useCampaignSeries } from "./SeriesManager.jsx";
import * as seriesApi from "../api/series.js";

vi.mock("../api/series.js", () => ({
  deactivateSeries: vi.fn(),
  detachSeriesFromSession: vi.fn(),
  fetchCampaignSeries: vi.fn(),
  fetchSeriesSessions: vi.fn(),
  updateSeries: vi.fn(),
}));

/* The one clock in the file. `useMinute` is a live interval in the app; here it
   is a constant, so "still to come" means the same thing on every run. */
const NOW = Date.parse("2026-09-23T12:00:00Z");
vi.mock("../utils/when.js", async () => {
  const actual = await vi.importActual("../utils/when.js");
  return { ...actual, useMinute: () => Date.parse("2026-09-23T12:00:00Z") };
});

process.env.TZ = "America/Chicago";

const SERIES = {
  id: "series-1",
  campaign_id: "campaign-1",
  cadence: "biweekly",
  weekday: 0,
  time_of_day: "20:00",
  start_date: "2026-09-21",
  until_date: null,
  count: null,
  default_duration_minutes: 180,
  title_template: null,
  active: true,
};

const occurrence = (o) => ({
  id: "s-x",
  title: null,
  status: "confirmed",
  confirmed_time: null,
  end_time: null,
  series_occurrence_date: null,
  rescheduled: false,
  ...o,
});

/** Played, so out of reach. */
const PLAYED = occurrence({
  id: "s-13",
  title: "The Drowned Halls",
  status: "completed",
  confirmed_time: "2026-09-08T01:00:00Z",
});
/** Still to come, still where the rule put it. */
const NEXT = occurrence({
  id: "s-15",
  title: "Ninety Miles of Fog",
  confirmed_time: "2026-10-06T01:00:00Z",
});
/** Still to come, but moved by hand — the one `future_all` will not touch. */
const MOVED = occurrence({
  id: "s-16",
  title: "A Bell, Slowly Rung",
  confirmed_time: "2026-10-21T01:00:00Z",
  rescheduled: true,
});

const MADE = [PLAYED, NEXT, MOVED];

/**
 * The card, wired to the hook exactly as the sessions list wires it — one read
 * of the rules and its occurrences, shared by the card and the rows.
 */
function Board({ campaignId = "campaign-1", timezone = "America/Chicago", openId }) {
  const state = useCampaignSeries(campaignId);
  return <SeriesManager state={state} timezone={timezone} openId={openId} />;
}

function setup({ series = [SERIES], made = MADE, ...rest } = {}) {
  seriesApi.fetchCampaignSeries.mockResolvedValue(series);
  seriesApi.fetchSeriesSessions.mockResolvedValue(made);
  return render(<Board {...rest} />);
}

const open = async (user) => {
  await user.click(await screen.findByRole("button", { name: "Manage the series" }));
};

afterEach(() => {
  vi.clearAllMocks();
});

/* ── Reading it (`CA-152`, `CA-153`) ──────────────────────────────────────── */

describe("the series card", () => {
  it("says what the rule does in one line", async () => {
    setup();

    expect(await screen.findByText(/Every other Monday ·/)).toHaveTextContent(
      /^Every other Monday · 8:00 PM CDT · 3 hours · from Mon (21 Sep|Sep 21), no end$/,
    );
  });

  it("names what its sessions are called, when the rule says", async () => {
    setup({ series: [{ ...SERIES, title_template: "Amberwake" }] });

    expect(await screen.findByText(/titled “Amberwake”/)).toBeInTheDocument();
  });

  it("says it is loading before it says anything else", () => {
    seriesApi.fetchCampaignSeries.mockImplementation(() => new Promise(() => {}));
    render(<Board />);

    expect(screen.getByText("Loading the series…")).toBeInTheDocument();
  });

  it("draws nothing at all for a campaign with no series (D20)", async () => {
    const { container } = setup({ series: [] });

    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("draws nothing when the rule would not load, rather than an error over a list", async () => {
    seriesApi.fetchCampaignSeries.mockRejectedValue(new Error("network down"));
    const { container } = render(<Board />);

    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("keeps a stopped series listed, and marked", async () => {
    setup({ series: [{ ...SERIES, active: false }] });

    expect(await screen.findByText("Stopped")).toBeInTheDocument();
    expect(screen.getByText(/Every other Monday ·/)).toBeInTheDocument();
  });

  it("still draws the rule when its sessions would not load", async () => {
    seriesApi.fetchCampaignSeries.mockResolvedValue([SERIES]);
    seriesApi.fetchSeriesSessions.mockRejectedValue(new Error("network down"));
    render(<Board />);

    expect(await screen.findByText(/Every other Monday ·/)).toBeInTheDocument();
  });

  it("leaves the zone off a campaign that has set none, rather than borrowing the reader's", async () => {
    setup({ timezone: null });

    const line = await screen.findByText(/Every other Monday ·/);
    expect(line).toHaveTextContent("8:00 PM");
    expect(line).not.toHaveTextContent(/CDT|CST/);
  });
});

/* ── Managing it (`CA-154`) ───────────────────────────────────────────────── */

describe("the series card · changing the rule", () => {
  it("opens on the fields the drawing gives it, and closes again", async () => {
    const user = userEvent.setup();
    setup();
    await open(user);

    expect(screen.getByLabelText("Time")).toHaveValue("20:00");
    expect(screen.getByLabelText("How long")).toHaveValue("180");
    expect(screen.getByRole("radio", { name: /Never/ })).toBeChecked();

    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByLabelText("Time")).not.toBeInTheDocument();
  });

  it("opens already unfolded when a session sent the reader here (IS-368)", async () => {
    setup({ openId: "series-1" });

    expect(await screen.findByLabelText("Time")).toBeInTheDocument();
  });

  it("says the rule's time is the campaign's own clock, whatever the clocks do (CA-137)", async () => {
    const user = userEvent.setup();
    setup();
    await open(user);

    expect(
      screen.getByText("In the campaign’s time, CDT, whatever the clocks do."),
    ).toBeInTheDocument();
  });

  it("names, in each choice, which sessions it would move", async () => {
    const user = userEvent.setup();
    setup();
    await open(user);

    // Neither choice reaches the one already played.
    const keep = screen.getByRole("radio", { name: /Only ones not made yet/ });
    expect(keep.closest("label")).toHaveTextContent(
      "Ninety Miles of Fog and A Bell, Slowly Rung stay as they are.",
    );
    const move = screen.getByRole("radio", { name: /Every upcoming one you haven’t changed by hand/ });
    expect(move.closest("label")).toHaveTextContent(
      "Ninety Miles of Fog moves too. A Bell, Slowly Rung stays as you left it.",
    );
    expect(screen.queryByText(/The Drowned Halls/)).not.toBeInTheDocument();
  });

  it("doesn’t say nothing would change when it couldn’t list the sessions (#1680)", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.fetchSeriesSessions.mockRejectedValue(new Error("network down"));
    await open(user);

    expect(screen.queryByText(/Nothing it has already made changes/)).toBeNull();
    expect(screen.getByText(/couldn’t list which those are/)).toBeInTheDocument();
  });

  it("copes with a rule that has nothing left to change", async () => {
    const user = userEvent.setup();
    setup({ made: [PLAYED] });
    await open(user);

    expect(screen.getByText("Nothing it has already made changes.")).toBeInTheDocument();
    expect(
      screen.getByText("Nothing upcoming is left to move."),
    ).toBeInTheDocument();
  });

  it("saves the change with the scope that was chosen, and says it is saving", async () => {
    const user = userEvent.setup();
    setup();
    let release;
    seriesApi.updateSeries.mockImplementation(() => new Promise((r) => { release = r; }));
    await open(user);

    await user.selectOptions(screen.getByLabelText("How long"), "240");
    await user.click(
      screen.getByRole("radio", { name: /Every upcoming one you haven’t changed by hand/ }),
    );
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("button", { name: "Saving…" })).toBeInTheDocument();
    expect(seriesApi.updateSeries).toHaveBeenCalledWith("series-1", {
      time_of_day: "20:00",
      default_duration_minutes: 240,
      until_date: null,
      count: null,
      scope: "future_all",
    });
    release(SERIES);
  });

  it("sends a wall clock, not an instant, when the time itself changes (CA-137)", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.updateSeries.mockResolvedValue(SERIES);
    await open(user);

    await user.clear(screen.getByLabelText("Time"));
    await user.type(screen.getByLabelText("Time"), "19:30");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(seriesApi.updateSeries).toHaveBeenCalled());
    const sent = seriesApi.updateSeries.mock.calls[0][1];
    expect(sent.time_of_day).toBe("19:30");
    // An instant would carry a date and a Z; a wall clock carries neither.
    expect(sent.time_of_day).not.toMatch(/Z|T|\d{4}-/);
  });

  it("asks for an end date only once an end date is what is wanted", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.updateSeries.mockResolvedValue(SERIES);
    await open(user);

    expect(screen.queryByLabelText("How many sessions")).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /After a number of sessions/ }));
    await user.clear(screen.getByLabelText("How many sessions"));
    await user.type(screen.getByLabelText("How many sessions"), "12");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() =>
      expect(seriesApi.updateSeries).toHaveBeenCalledWith(
        "series-1",
        expect.objectContaining({ count: 12, until_date: null }),
      ),
    );
  });

  it.each([
    ["On a date", "The last day it may fall on", "Choose the day it ends on."],
    ["After a number of sessions", "How many sessions", "Say how many sessions it runs for."],
  ])("won’t save “%s” with the box left empty (#1684)", async (mode, box, problem) => {
    const user = userEvent.setup();
    setup();
    await open(user);

    await user.click(screen.getByRole("radio", { name: new RegExp(mode) }));
    await user.clear(screen.getByLabelText(box));
    expect(screen.queryByText(problem)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    // The server reads an empty end as "never ends", so nothing is sent.
    expect(screen.getByLabelText(box)).toHaveAccessibleDescription(problem);
    expect(screen.getByLabelText(box)).toHaveFocus();
    expect(seriesApi.updateSeries).not.toHaveBeenCalled();
  });

  it("says the series is as it was when the change did not save", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.updateSeries.mockRejectedValue(new Error("network down"));
    await open(user);

    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(
      await screen.findByText(/Wayside Table didn’t save the change: the server didn’t answer\. The series is as it was\./),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Time")).toBeInTheDocument();
  });

  it("asks the server for nothing when the form is cancelled", async () => {
    const user = userEvent.setup();
    setup();
    await open(user);
    seriesApi.fetchCampaignSeries.mockClear();

    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(screen.queryByLabelText("Time")).not.toBeInTheDocument();
    expect(seriesApi.updateSeries).not.toHaveBeenCalled();
    expect(seriesApi.fetchCampaignSeries).not.toHaveBeenCalled();
    // Back to the button that opened it (#1686).
    await waitFor(() => expect(screen.getByRole("button", { name: "Manage the series" })).toHaveFocus());
  });

  it("goes back to the button that opened it after a save, too (#1686)", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.updateSeries.mockResolvedValue({});
    await open(user);
    await user.click(screen.getByRole("button", { name: /^Save/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Manage the series" })).toHaveFocus());
  });
});

/* ── Stopping it (`CA-155`) ───────────────────────────────────────────────── */

describe("the series card · stopping it", () => {
  const stopIt = async (user) => {
    await open(user);
    await user.click(screen.getByRole("button", { name: "Stop the series…" }));
    return screen.findByRole("dialog", { name: "Stop the series?" });
  };

  it("says what happens, and names the sessions it would cancel", async () => {
    const user = userEvent.setup();
    setup();

    const dialog = await stopIt(user);
    expect(dialog).toHaveTextContent(
      "The series won’t make any more sessions. The ones it already made stay, unless you say otherwise.",
    );
    expect(
      within(dialog).getByLabelText(
        "Also cancel the upcoming sessions it made (Ninety Miles of Fog and A Bell, Slowly Rung)",
      ),
    ).not.toBeChecked();
  });

  it("stops it and leaves what it made alone, by default", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.deactivateSeries.mockResolvedValue(null);

    const dialog = await stopIt(user);
    await user.click(within(dialog).getByRole("button", { name: "Stop the series" }));

    expect(seriesApi.deactivateSeries).toHaveBeenCalledWith("series-1", false);
  });

  it("cancels the sessions it made when asked to, and says it is stopping", async () => {
    const user = userEvent.setup();
    setup();
    let release;
    seriesApi.deactivateSeries.mockImplementation(() => new Promise((r) => { release = r; }));

    const dialog = await stopIt(user);
    await user.click(
      within(dialog).getByLabelText(
        "Also cancel the upcoming sessions it made (Ninety Miles of Fog and A Bell, Slowly Rung)",
      ),
    );
    await user.click(within(dialog).getByRole("button", { name: "Stop the series" }));

    expect(await screen.findByRole("button", { name: "Stopping…" })).toBeInTheDocument();
    expect(seriesApi.deactivateSeries).toHaveBeenCalledWith("series-1", true);
    release(null);
  });

  it("offers nothing to cancel when there is nothing upcoming", async () => {
    const user = userEvent.setup();
    setup({ made: [PLAYED] });

    const dialog = await stopIt(user);
    expect(within(dialog).queryByText(/Also cancel/)).not.toBeInTheDocument();
  });

  it("keeps it going when the question is declined", async () => {
    const user = userEvent.setup();
    setup();

    const dialog = await stopIt(user);
    await user.click(within(dialog).getByRole("button", { name: "Keep it going" }));

    expect(seriesApi.deactivateSeries).not.toHaveBeenCalled();
  });

  // #1680: a failed list read as "it has made nothing", so the choice was gone.
  it("still offers to cancel them when it couldn’t list them", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.fetchSeriesSessions.mockRejectedValue(new Error("network down"));
    seriesApi.deactivateSeries.mockResolvedValue(null);

    const dialog = await stopIt(user);
    await user.click(
      within(dialog).getByLabelText(
        "Also cancel the upcoming sessions it made. Wayside Table couldn’t list them.",
      ),
    );
    await user.click(within(dialog).getByRole("button", { name: "Stop the series" }));
    expect(seriesApi.deactivateSeries).toHaveBeenCalledWith("series-1", true);
  });

  it("says it is still running when it did not stop", async () => {
    const user = userEvent.setup();
    setup();
    seriesApi.deactivateSeries.mockRejectedValue(new Error("network down"));

    const dialog = await stopIt(user);
    await user.click(within(dialog).getByRole("button", { name: "Stop the series" }));

    expect(
      await screen.findByText(/Wayside Table didn’t stop the series: the server didn’t answer\. The series is still running\./),
    ).toBeInTheDocument();
  });
});

/* ── Taking one out (`SE-024`) — the session page's Manage ───────────────── */

describe("taking a session out of its series", () => {
  const SESSION = { id: "s-15", title: "Ninety Miles of Fog", campaign_id: "campaign-1", series_id: "series-1" };

  const takeOut = (props = {}) =>
    render(<TakeOut session={SESSION} onClose={vi.fn()} onDone={vi.fn()} {...props} />);

  it("asks, and says what stays (SE-024)", async () => {
    const user = userEvent.setup();
    const onDone = vi.fn();
    seriesApi.detachSeriesFromSession.mockResolvedValue({ detail: "ok" });
    takeOut({ onDone });

    const dialog = await screen.findByRole("dialog", {
      name: "Take Ninety Miles of Fog out of the series?",
    });
    expect(dialog).toHaveTextContent(
      "It stays on the calendar as it is, but the series will no longer move it, retitle it, or cancel it.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Take it out" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(seriesApi.detachSeriesFromSession).toHaveBeenCalledWith("s-15");
  });

  it("names the session as the page asks it to (D86)", async () => {
    takeOut({ name: "Session 15" });
    expect(await screen.findByRole("dialog", { name: "Take Session 15 out of the series?" })).toBeInTheDocument();
  });

  it("leaves it in the series when the question is declined", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    takeOut({ onClose });

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(onClose).toHaveBeenCalled();
    expect(seriesApi.detachSeriesFromSession).not.toHaveBeenCalled();
  });

  it("says it is still in the series when it was not taken out", async () => {
    const user = userEvent.setup();
    seriesApi.detachSeriesFromSession.mockRejectedValue(new Error("network down"));
    takeOut();

    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Take it out" }));

    expect(
      await screen.findByText(/Wayside Table didn’t take it out of the series: the server didn’t answer\. It’s still in the series\./),
    ).toBeInTheDocument();
  });
});

/* A guard on the fixtures rather than on the code: every "which sessions?"
   answer above is a comparison against this instant, and a fixture that drifted
   past it would quietly change what the tests assert. */
it("keeps its fixtures on the right side of the frozen clock", () => {
  expect(Date.parse(PLAYED.confirmed_time)).toBeLessThan(NOW);
  expect(Date.parse(NEXT.confirmed_time)).toBeGreaterThan(NOW);
  expect(Date.parse(MOVED.confirmed_time)).toBeGreaterThan(NOW);
});
