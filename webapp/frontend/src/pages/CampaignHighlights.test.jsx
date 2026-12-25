/**
 * Highlights (CAMP-5), with the server stubbed.
 *
 * The page is a reading surface with one control on it, so most of what it
 * promises is about states nobody photographs: nothing yet, still loading, and
 * a read that failed. Those are the rows an audit finds missing, so they are
 * here first.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router";
import CampaignHighlights, { bySession } from "./CampaignHighlights.jsx";

const api = vi.hoisted(() => ({
  fetchCampaignQuotes: vi.fn(),
  fetchTimeline: vi.fn(),
  fetchCampaigns: vi.fn(),
}));

vi.mock("../api/highlights.js", () => ({ fetchCampaignQuotes: api.fetchCampaignQuotes }));
vi.mock("../api/campaigns.js", () => ({
  fetchTimeline: api.fetchTimeline,
  fetchCampaigns: api.fetchCampaigns,
}));

const CAMPAIGN = "c1";

const quote = (over = {}) => ({
  id: "q1",
  session_id: "s13",
  session_title: "The Drowned Halls",
  speaker: "Nix Tallow",
  text: "I’m not saying it’s a conspiracy. I’m saying it’s a filing system.",
  timestamp_ref: null,
  created_at: "2026-09-09T14:00:00Z",
  ...over,
});

const LINES = [
  quote(),
  quote({ id: "q2", speaker: "Ossian Vale", text: "The rope was my idea. The falling was collaborative." }),
  quote({
    id: "q3",
    session_id: "s12",
    session_title: "Low Tide at Sallow Reach",
    speaker: "Wren Halloway",
    text: "The water is not deep. The water is fast. Those are different problems.",
  }),
];

const SESSIONS = [
  { kind: "session", id: "s13", title: "The Drowned Halls", session_id: "s13", at: "2026-09-08T01:00:00Z" },
  { kind: "session", id: "s12", title: "Low Tide at Sallow Reach", session_id: "s12", at: "2026-08-25T01:00:00Z" },
];

/** The same words the page builds its dates from, so the test is not British. */
const day = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/highlights`]}>
      <Routes>
        <Route path="/campaigns/:id/highlights" element={<CampaignHighlights />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchCampaignQuotes.mockResolvedValue(LINES);
  api.fetchTimeline.mockResolvedValue(SESSIONS);
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Highlights · the lines (CA-229)", () => {
  it("groups them under the session they were said in, with its date and a way to it", async () => {
    renderPage();

    const head = await screen.findByRole("heading", { name: /Low Tide at Sallow Reach/ });
    const group = head.closest("section");
    expect(within(group).getByRole("link", { name: "Low Tide at Sallow Reach" })).toHaveAttribute(
      "href",
      "/sessions/s12",
    );
    expect(within(head).getByText(day("2026-08-25T01:00:00Z"))).toBeInTheDocument();

    const line = within(group).getByText(/The water is not deep/);
    expect(line.tagName).toBe("BLOCKQUOTE");
    expect(within(line).getByText("Wren Halloway")).toBeInTheDocument();
  });

  it("keeps the server's order, newest first", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /The Drowned Halls/ });
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings[0]).toMatch(/The Drowned Halls/);
    expect(headings[1]).toMatch(/Low Tide at Sallow Reach/);
  });

  it("reads a session with no title as one, rather than as nothing", async () => {
    api.fetchCampaignQuotes.mockResolvedValue([quote({ session_title: null })]);
    renderPage();
    expect(await screen.findByRole("link", { name: "A session" })).toBeInTheDocument();
  });

  it("says nothing about a date the timeline could not give it", async () => {
    api.fetchTimeline.mockRejectedValue(new Error("nope"));
    renderPage();
    // The lines are all there; only the dates are missing, and no banner says so.
    expect(await screen.findByText(/The water is not deep/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("gathers a session's lines together wherever they arrive (bySession)", () => {
    const groups = bySession([
      quote({ id: "a", session_id: "s1" }),
      quote({ id: "b", session_id: "s2" }),
      quote({ id: "c", session_id: "s1" }),
    ]);
    expect(groups.map((g) => g.sessionId)).toEqual(["s1", "s2"]);
    expect(groups[0].quotes).toHaveLength(2);
  });
});

describe("Highlights · said by (CA-228)", () => {
  it("offers every speaker in the whole list, and asks again when one is picked", async () => {
    const user = userEvent.setup();
    renderPage();

    const said = await screen.findByLabelText("Said by");
    expect(within(said).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Anyone",
      "Nix Tallow",
      "Ossian Vale",
      "Wren Halloway",
    ]);

    api.fetchCampaignQuotes.mockResolvedValue([LINES[0]]);
    await user.selectOptions(said, "Nix Tallow");

    await waitFor(() =>
      expect(api.fetchCampaignQuotes).toHaveBeenLastCalledWith(CAMPAIGN, { speaker: "Nix Tallow" }),
    );
    expect(await screen.findByText(/filing system/)).toBeInTheDocument();
  });

  it("does not shrink its own choices once one is picked", async () => {
    const user = userEvent.setup();
    renderPage();

    const said = await screen.findByLabelText("Said by");
    api.fetchCampaignQuotes.mockResolvedValue([LINES[0]]);
    await user.selectOptions(said, "Nix Tallow");
    await waitFor(() => expect(screen.queryByText(/The water is not deep/)).toBeNull());

    expect(within(screen.getByLabelText("Said by")).getAllByRole("option")).toHaveLength(4);
  });

  it("is not offered before there is anything to choose between", async () => {
    api.fetchCampaignQuotes.mockResolvedValue([]);
    renderPage();
    await screen.findByText(/No highlights yet/);
    expect(screen.queryByLabelText("Said by")).toBeNull();
  });
});

describe("Highlights · nothing, waiting, and a read that failed", () => {
  it("says where lines come from, to the person who can add them (CA-230)", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
    api.fetchCampaignQuotes.mockResolvedValue([]);
    renderPage();

    expect(
      await screen.findByText(
        /No highlights yet\. Lines are added from a session’s transcript, after it is played\./,
      ),
    ).toBeInTheDocument();
  });

  it("tells a player only that there are none", async () => {
    api.fetchCampaignQuotes.mockResolvedValue([]);
    renderPage();

    const empty = await screen.findByText(/No highlights yet/);
    expect(empty).toHaveTextContent(/^No highlights yet\.$/);
  });

  it("says what it is waiting for", async () => {
    api.fetchCampaignQuotes.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the highlights…")).toBeInTheDocument();
  });

  it("offers Try again rather than a way out when it will not load (CA-231, IS-370)", async () => {
    const user = userEvent.setup();
    api.fetchCampaignQuotes.mockRejectedValueOnce(new Error("500"));
    renderPage();

    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("Wayside Table couldn’t load the highlights");
    expect(banner).toHaveTextContent("Nothing is lost.");

    api.fetchCampaignQuotes.mockResolvedValue(LINES);
    await user.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/The water is not deep/)).toBeInTheDocument();
  });
});

describe("Highlights · the lines of the night (#1191)", () => {
  it("puts the line of the night first in its session, marked", async () => {
    api.fetchCampaignQuotes.mockResolvedValue([LINES[0], { ...LINES[1], is_best: true }, LINES[2]]);
    renderPage();
    const head = await screen.findByRole("heading", { name: /The Drowned Halls/ });
    const quotes = head.closest("section").querySelectorAll("blockquote");
    expect(quotes[0]).toHaveTextContent("The rope was my idea");
    expect(within(quotes[0]).getByText("Line of the night")).toBeInTheDocument();
    expect(within(quotes[1]).queryByText("Line of the night")).toBeNull();
  });

  it("filters to the lines of the night, and says so when there are none", async () => {
    const user = userEvent.setup();
    api.fetchCampaignQuotes.mockResolvedValue([{ ...LINES[1], is_best: true }, LINES[2]]);
    renderPage();
    const filter = await screen.findByRole("button", { name: "Lines of the night" });
    expect(filter).toHaveAttribute("aria-pressed", "false");
    api.fetchCampaignQuotes.mockResolvedValue([]);
    await user.click(filter);
    expect(await screen.findByText("No lines of the night yet.")).toBeInTheDocument();
    expect(api.fetchCampaignQuotes).toHaveBeenLastCalledWith(CAMPAIGN, { speaker: undefined, bestOnly: true });
    expect(screen.getByRole("button", { name: "Lines of the night" })).toHaveAttribute("aria-pressed", "true");
  });

  it("draws no filter until a line of the night exists", async () => {
    renderPage();
    await screen.findByText(/The water is not deep/);
    expect(screen.queryByRole("button", { name: "Lines of the night" })).toBeNull();
  });
});

it("reads the other campaign's when the address changes under it (#1687)", async () => {
  api.fetchCampaigns.mockResolvedValue([]);
  api.fetchTimeline.mockResolvedValue([]);
  api.fetchCampaignQuotes.mockResolvedValue(LINES);
  render(
    <MemoryRouter initialEntries={["/campaigns/c1/highlights"]}>
      <Link to="/campaigns/c2/highlights">The other</Link>
      <Routes>
        <Route path="/campaigns/:id/highlights" element={<CampaignHighlights />} />
      </Routes>
    </MemoryRouter>,
  );
  await waitFor(() => expect(api.fetchCampaignQuotes).toHaveBeenCalled());
  await userEvent.click(screen.getByRole("link", { name: "The other" }));
  await waitFor(() => expect(api.fetchCampaignQuotes.mock.lastCall[0]).toBe("c2"));
});
