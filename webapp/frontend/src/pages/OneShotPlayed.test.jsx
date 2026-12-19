/**
 * This week for a played one-shot (#1529, D381): the line of the night leads,
 * then the recap, every highlight and who played; one line per session when
 * there are several (Q291); and nothing held back is shown before approval.
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import OneShotPlayed from "./OneShotPlayed.jsx";

const routed = (to) => ({ href: to, onClick: () => {} });
const CAMPAIGN = { id: "c-1", name: "Low Tide", description: "One locked customs house." };
const ROSTER = [
  { user_id: "u-gm", role: "gm", display_name: "Dana", character_name: null },
  { user_id: "u-1", role: "player", display_name: "Ines", character_name: "Nix Tallow" },
  { user_id: "u-2", role: "player", display_name: "Priya", character_name: "Ossian Vale" },
];
const played = (over = {}) => ({
  session_id: "s-1",
  number: 1,
  title: "Low Tide",
  played_at: "2026-12-15T02:00:00Z",
  approved: true,
  has_summary: true,
  recap_line: "In through the tide gate, out through the roof.",
  line_of_the_night: { kind: "quote", speaker: "Nix Tallow", text: "It's a filing system." },
  highlights: [
    { kind: "quote", speaker: "Ossian Vale", text: "The rope was my idea." },
    { kind: "moment", speaker: null, text: "The bell rang on its own.", timestamp_ref: "1:12" },
  ],
  ...over,
});
const page = (one, { isGm = true } = {}) =>
  render(
    <MemoryRouter>
      <OneShotPlayed one={one} roster={ROSTER} campaign={CAMPAIGN} gmName="Dana" isGm={isGm} routed={routed} />
    </MemoryRouter>,
  );

describe("one session, approved", () => {
  it("leads with the line of the night, then the recap and every highlight", () => {
    page({ sessions: [played()], played_by: null });
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent.trim());
    expect(headings.slice(0, 3)).toEqual(["Line of the night", "How it went", "Highlights"]);
    expect(screen.getByText("“It's a filing system.”", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("In through the tide gate, out through the roof.")).toBeInTheDocument();
    expect(screen.getByText("The bell rang on its own.", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("About the one-shot")).toBeInTheDocument();
    expect(screen.getByText("Played")).toBeInTheDocument();
  });

  it("names who played, character first, and says how many", () => {
    page({ sessions: [played()], played_by: ["u-1"] });
    expect(screen.getByText("Nix Tallow", { selector: ".list__title" })).toBeInTheDocument();
    expect(screen.queryByText("Ossian Vale", { selector: ".list__title" })).not.toBeInTheDocument();
    expect(screen.getByText("one at the table")).toBeInTheDocument();
  });

  it("offers the GM “Run the one-shot again”, and a player nothing to do", () => {
    const { unmount } = page({ sessions: [played()], played_by: null });
    expect(screen.getByRole("link", { name: /Run the one-shot again/ })).toBeInTheDocument();
    unmount();
    page({ sessions: [played()], played_by: null }, { isGm: false });
    expect(screen.queryByRole("link", { name: /Run the one-shot again/ })).not.toBeInTheDocument();
  });
});

describe("before the GM approves", () => {
  const waiting = played({ approved: false, recap_line: null, line_of_the_night: null, highlights: [] });

  it("tells a player the recap is on its way", () => {
    page({ sessions: [waiting], played_by: null }, { isGm: false });
    expect(screen.getByText("The recap isn’t ready yet. Dana is reviewing it.")).toBeInTheDocument();
    expect(screen.queryByText("Line of the night")).not.toBeInTheDocument();
  });

  it("sends the GM to the review", () => {
    page({ sessions: [waiting], played_by: null });
    expect(screen.getByText("Quest Board has transcribed the recording, and the summary is ready for you.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Review the session/ })).toBeInTheDocument();
  });
});

describe("several sessions", () => {
  it("shows each session's line of the night, in order, and how many it took", () => {
    const sessions = [
      played({ session_id: "s-1", number: 1, title: "The Tide Gate", played_at: "2026-12-01T02:00:00Z",
        line_of_the_night: { kind: "quote", speaker: "Ossian Vale", text: "Eels." }, highlights: [] }),
      played({ session_id: "s-2", number: 2, title: "The Roof", highlights: [] }),
    ];
    page({ sessions, played_by: null });
    expect(screen.getByText("Lines of the night")).toBeInTheDocument();
    const quotes = screen.getAllByRole("blockquote").map((q) => q.textContent);
    expect(quotes[0]).toContain("Eels.");
    expect(quotes[1]).toContain("It's a filing system.");
    expect(screen.getByText(/^over two sessions, /)).toBeInTheDocument();
    expect(screen.getByText("Session 1 · The Tide Gate")).toBeInTheDocument();
  });
});
