/**
 * Are you in? (#730; from This week): the same control on both pages, counted
 * the way each page's drawing counts.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AreYouIn from "./AreYouIn.jsx";
import * as sessionsApi from "../../api/sessions.js";

vi.mock("../../api/sessions.js", () => ({ setMyRsvp: vi.fn() }));

const ROSTER = [
  { user_id: "u-dana", display_name: "Dana Whitlock", pronouns: "she/her", role: "gm", character_name: null, character_pronouns: null, status: "yes" },
  { user_id: "u-priya", display_name: "Priya Raghunathan", pronouns: "she/her", role: "player", character_name: "Ossian Vale", character_pronouns: "he/him", status: null },
  { user_id: "u-marcus", display_name: "Marcus", pronouns: "he/him", role: "player", character_name: "Wren Halloway", character_pronouns: "she/her", status: "no" },
];

const confirmed = { id: "s-14", status: "confirmed" };

beforeEach(() => vi.clearAllMocks());

it("counts the players inline too, as This week does (#1202)", () => {
  render(<AreYouIn session={confirmed} roster={ROSTER} me="u-priya" />);
  expect(screen.getByText(/Nobody has heard from you yet\./)).toBeInTheDocument();
  expect(screen.getByText("1 of 2 players have answered.")).toBeInTheDocument();
});

it("says no player has answered when only the GM has, inline (#1202)", () => {
  const gmOnly = ROSTER.map((r) => (r.role === "gm" ? r : { ...r, status: null }));
  render(<AreYouIn session={confirmed} roster={gmOnly} me="u-dana" />);
  expect(screen.getByText("No players have answered yet.")).toBeInTheDocument();
});

it("says nothing of a count inline when there are no players (#1202)", () => {
  const gm = ROSTER.filter((r) => r.role === "gm");
  render(<AreYouIn session={confirmed} roster={gm} me="u-dana" />);
  expect(screen.queryByText(/answered/)).not.toBeInTheDocument();
});

it("counts the players over the roster, as the session page does", () => {
  render(<AreYouIn session={confirmed} roster={ROSTER} me="u-priya" layout="table" />);
  expect(screen.getByText("Open the table")).toBeInTheDocument();
  expect(screen.getByText("1 of 2 players have answered")).toBeInTheDocument();
});

it("says nothing of a count when there are no players", () => {
  const gm = ROSTER.filter((r) => r.role === "gm");
  render(<AreYouIn session={confirmed} roster={gm} me={gm[0].user_id} layout="table" />);
  expect(screen.getByText("Open the table")).toBeInTheDocument();
  expect(screen.queryByText(/have answered/)).not.toBeInTheDocument();
});

it("says what was saved, in words, and asks the page to read the roster again", async () => {
  sessionsApi.setMyRsvp.mockResolvedValue({});
  const onSaved = vi.fn();
  render(<AreYouIn session={confirmed} roster={ROSTER} me="u-priya" onSaved={onSaved} layout="table" />);
  const group = screen.getByRole("group", { name: "Are you in?" });
  await userEvent.click(within(group).getByRole("button", { name: "No" }));
  expect(await screen.findByText("Saved. You’re out.")).toBeInTheDocument();
  expect(within(group).getByRole("button", { name: "No" })).toHaveAttribute("aria-pressed", "true");
  expect(onSaved).toHaveBeenCalled();
});

it("asks nothing where answers are not open, and says why", () => {
  render(
    <AreYouIn session={{ id: "s-14", status: "proposed", scheduling_mode: "vote", vote: {} }} roster={ROSTER} me="u-priya" />,
  );
  expect(screen.queryByRole("group", { name: "Are you in?" })).not.toBeInTheDocument();
  expect(screen.getByText(/You answer in the vote on a time\./)).toBeInTheDocument();
});
