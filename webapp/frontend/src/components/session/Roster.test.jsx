/**
 * The roster and its readings, shared by This week and the session page
 * (#730). The fiction is the prototype's: Dana Whitlock runs The Amberwake
 * Accord; Priya Raghunathan plays Ossian Vale.
 */

import { render, screen, within } from "@testing-library/react";
import Roster from "./Roster.jsx";
import { rsvpOpen, tallyOf } from "./roster.js";

const ROSTER = [
  { user_id: "u-priya", display_name: "Priya Raghunathan", pronouns: "she/her", role: "player", character_name: "Ossian Vale", character_pronouns: "he/him", status: "yes" },
  { user_id: "u-dana", display_name: "Dana Whitlock", pronouns: "she/her", role: "gm", character_name: null, character_pronouns: null, status: "yes" },
  { user_id: "u-marcus", display_name: "Marcus", pronouns: "he/him", role: "player", character_name: null, character_pronouns: null, status: null },
];

describe("tallyOf", () => {
  it("counts each answer, and who has said anything at all", () => {
    expect(tallyOf(ROSTER)).toEqual({ yes: 2, maybe: 0, no: 0, answered: 2, of: 3 });
  });
});

describe("rsvpOpen", () => {
  it("is open on a confirmed session and a pencilled-in one, and never on a vote", () => {
    expect(rsvpOpen({ status: "confirmed", scheduling_mode: "direct" })).toBe(true);
    expect(rsvpOpen({ status: "proposed", scheduling_mode: "tentative" })).toBe(true);
    expect(rsvpOpen({ status: "proposed", scheduling_mode: "vote" })).toBe(false);
  });
});

describe("Roster", () => {
  it("puts whoever runs the table first, and names each row by the noun on it", () => {
    render(<Roster roster={ROSTER} />);
    const rows = screen.getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Dana Whitlock");
    expect(rows[0]).toHaveTextContent("runs the table");
    // A player's row is their character, with the character's pronouns — and
    // the person under it. Priya's own pronouns are not Ossian's.
    expect(rows[1]).toHaveTextContent("Ossian Vale he/him");
    expect(rows[1]).toHaveTextContent("Priya Raghunathan");
    expect(rows[1]).not.toHaveTextContent("she/her");
  });

  it("says every answer in words, and silence as its own word", () => {
    render(<Roster roster={ROSTER} />);
    const rows = screen.getAllByRole("listitem");
    expect(within(rows[1]).getByText("In")).toBeInTheDocument();
    expect(within(rows[2]).getByText("No answer")).toBeInTheDocument();
  });

  it("lets a caller say something else at a row's end, or nothing", () => {
    render(
      <Roster
        roster={ROSTER}
        end={(row) => (row.role === "gm" ? null : row.status ? "Answered" : undefined)}
      />,
    );
    const rows = screen.getAllByRole("listitem");
    expect(rows[0]).not.toHaveTextContent("In");
    expect(rows[1]).toHaveTextContent("Answered");
    // `undefined` keeps the usual answer.
    expect(rows[2]).toHaveTextContent("No answer");
  });
});
