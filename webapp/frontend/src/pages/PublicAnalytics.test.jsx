/**
 * The shared analytics page (PUB-4). The table is the risky part — it is the
 * one thing on any public page with a header, a row header and a sideways
 * scroll — so most of what is asserted here is about it: real scopes, a
 * reachable scroll, the fraction beside every percentage, and the cell nobody
 * has an answer for saying so in words.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import PublicAnalytics from "./PublicAnalytics.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ token: "share-token" }) };
});

vi.mock("../api/campaigns.js", () => ({ fetchPublicAnalytics: vi.fn() }));

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

const member = (name, over = {}) => ({
  user_id: name,
  display_name: name,
  role: "player",
  sessions_eligible: 13,
  sessions_attended: 13,
  attendance_rate: 1,
  vote_sessions_eligible: 13,
  vote_sessions_participated: 13,
  vote_participation_rate: 1,
  ...over,
});

/** The Amberwake Accord's numbers, as the drawing has them. */
const AMBERWAKE = {
  campaign_name: "The Amberwake Accord",
  total_sessions: 14,
  proposed_sessions: 0,
  confirmed_sessions: 1,
  completed_sessions: 13,
  cancelled_sessions: 0,
  average_gap_days: 13,
  sessions_last_30_days: 2,
  sessions_last_12_months: 13,
  members: [
    member("Dana", { role: "gm" }),
    member("Priya", { vote_sessions_participated: 12, vote_participation_rate: 0.92 }),
    member("Ines", {
      sessions_attended: 9,
      attendance_rate: 0.69,
      vote_sessions_participated: 6,
      vote_participation_rate: 0.46,
    }),
    member("Ade", {
      sessions_attended: 7,
      attendance_rate: 0.54,
      vote_sessions_eligible: 0,
      vote_sessions_participated: 0,
      vote_participation_rate: null,
    }),
  ],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/analytics/share/share-token"]}>
      <PublicAnalytics />
    </MemoryRouter>,
  );
}

describe("PublicAnalytics", () => {
  beforeEach(() => {
    campaignsApi.fetchPublicAnalytics.mockResolvedValue(AMBERWAKE);
    meta.fetchMeta.mockReturnValue(new Promise(() => {}));
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("says it is loading while it loads (SH-120)", () => {
    campaignsApi.fetchPublicAnalytics.mockReturnValue(new Promise(() => {}));

    renderPage();

    expect(screen.getByRole("status")).toHaveTextContent("Loading…");
    expect(screen.getByText("Campaign analytics")).toBeInTheDocument();
  });

  it("gives a failure somewhere to go (SH-121)", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchPublicAnalytics.mockRejectedValueOnce(new Error("Not Found"));
    campaignsApi.fetchPublicAnalytics.mockResolvedValueOnce(AMBERWAKE);

    renderPage();

    const said = await screen.findByRole("alert");
    expect(said).toHaveTextContent("It would not load");
    expect(said).toHaveTextContent("Ask whoever shared it");

    await user.click(within(said).getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("heading", { name: "The Amberwake Accord" }),
    ).toBeInTheDocument();
  });

  it("asks for the token in the address, without a session", async () => {
    renderPage();

    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    expect(campaignsApi.fetchPublicAnalytics).toHaveBeenCalledWith("share-token");
  });

  it("points its wordmark at the front door (SH-122)", async () => {
    renderPage();

    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    // Until this lane `/` was not a route: it bounced a stranger holding a
    // share link to a sign-in page for an account they have not got.
    expect(screen.getByRole("link", { name: "Quest Board, home" })).toHaveAttribute("href", "/");
  });

  it("counts the sessions four ways (SH-123)", async () => {
    renderPage();

    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    for (const [label, value] of [
      ["Sessions", "14"],
      ["Played", "13"],
      ["Ahead", "1"],
      ["Cancelled", "0"],
    ]) {
      expect(screen.getByText(label).closest(".stat")).toHaveTextContent(value);
    }
  });

  it("says how often they play, from what the server counts, over the last 12 months (D89, SH-124)", async () => {
    renderPage();

    await screen.findByRole("heading", { name: "How often they play" });
    expect(screen.getByText(/on average/)).toHaveTextContent(
      "Every 13 days on average · 13 sessions in the last 12 months.",
    );
    expect(screen.queryByText(/before an average means anything/)).not.toBeInTheDocument();
  });

  it("says when there are too few sessions for an average to mean anything (SH-124)", async () => {
    campaignsApi.fetchPublicAnalytics.mockResolvedValue({
      ...AMBERWAKE,
      completed_sessions: 1,
      average_gap_days: null,
      sessions_last_12_months: 1,
    });

    renderPage();

    expect(
      await screen.findByText(/Two played sessions are needed before an average means anything/),
    ).toBeInTheDocument();
    expect(screen.getByText(/This campaign has one/)).toBeInTheDocument();
    // No average to print, so the sentence does not pretend to one.
    expect(screen.queryByText(/on average/)).not.toBeInTheDocument();
    expect(screen.getByText(/in the last 12 months/)).toHaveTextContent(
      "1 session in the last 12 months.",
    );
  });

  it("names who was there, with the fraction beside every rate (SH-125)", async () => {
    renderPage();

    const table = await screen.findByRole("table");
    const dana = within(table).getByRole("rowheader", { name: /Dana/ }).closest("tr");
    expect(within(dana).getByText("GM")).toBeInTheDocument();
    expect(dana).toHaveTextContent("100% 13 of 13");

    const ines = within(table).getByRole("rowheader", { name: /Ines/ }).closest("tr");
    expect(ines).toHaveTextContent("69% 9 of 13");
    expect(ines).toHaveTextContent("46% 6 of 13");
  });

  it("says a rate nobody has in words, not as a grey dash (SH-126, IS-295)", async () => {
    renderPage();

    const table = await screen.findByRole("table");
    const ade = within(table).getByRole("rowheader", { name: /Ade/ }).closest("tr");
    // Never asked is not nought: Ade joined after the last vote.
    expect(ade).toHaveTextContent("never asked");
    expect(ade).not.toHaveTextContent("0%");
    // And the rate they do have still carries its number, so the colour band
    // is never the only thing saying it.
    expect(ade).toHaveTextContent("54% 7 of 13");
  });

  it("builds a table a screen reader can follow (SH-125, #367)", async () => {
    renderPage();

    const table = await screen.findByRole("table");
    const columns = within(table).getAllByRole("columnheader");
    expect(columns.map((c) => c.textContent)).toEqual(["Who", "Came to", "Voted"]);
    for (const c of columns) expect(c).toHaveAttribute("scope", "col");

    // Each person's name is the header of their own line, so a reader moving
    // across is told whose 92% they are on.
    const rows = within(table).getAllByRole("rowheader");
    expect(rows).toHaveLength(4);
    for (const r of rows) expect(r).toHaveAttribute("scope", "row");
  });

  it("lets a keyboard reach the columns past the edge (#367)", async () => {
    renderPage();

    await screen.findByRole("table");
    const region = screen.getByRole("region", { name: "Who was there" });
    expect(region).toHaveAttribute("tabindex", "0");
  });

  it("says so when nobody has been in a session yet (SH-125)", async () => {
    campaignsApi.fetchPublicAnalytics.mockResolvedValue({ ...AMBERWAKE, members: [] });

    renderPage();

    expect(await screen.findByText("Nobody has been in a session yet.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says what the rates are counted from (SH-127)", async () => {
    renderPage();

    await screen.findByRole("table");
    expect(
      screen.getByText(/Counted only from sessions made after each person joined/),
    ).toBeInTheDocument();
  });

  it("survives a server that answers without a member list", async () => {
    campaignsApi.fetchPublicAnalytics.mockResolvedValue({
      campaign_name: "The Amberwake Accord",
    });

    renderPage();

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "The Amberwake Accord" })).toBeInTheDocument(),
    );
    expect(screen.getByText("Nobody has been in a session yet.")).toBeInTheDocument();
  });
});
