/**
 * The vote on a desktop (SESS-1, #730): the grid's own states, drawn from a
 * vote read the way the page reads it.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import VoteGrid, { Legend } from "./VoteGrid.jsx";
import { readVote } from "./vote.js";
import { slotName } from "./sessionText.js";
import { MEMBERS, MON, SAT, VOTES, votesFrom, voteSession } from "./testData.js";

process.env.TZ = "America/Chicago";

function draw(o = {}) {
  const {
    session = voteSession(),
    votes = VOTES,
    me = "u-priya",
    isGm = false,
    saving = {},
    failed = null,
    clashes = {},
    onCycle = vi.fn(),
    onRemove = vi.fn(),
  } = o;
  const vote = readVote({ session, members: MEMBERS, votes, me });
  render(
    <>
      <VoteGrid
        vote={vote}
        me={me}
        isGm={isGm}
        clashes={clashes}
        tableZone={session.campaign_timezone}
        saving={saving}
        failed={failed}
        onCycle={onCycle}
        onRemove={onRemove}
      />
      <Legend anyAhead={vote.ahead.size > 0} mine={vote.mine} />
    </>,
  );
  return { onCycle, onRemove };
}

const table = () => screen.getByRole("table");
const heads = () => within(table()).getAllByRole("columnheader").slice(1);
const rowOf = (name) => within(table()).getByRole("row", { name: new RegExp(name) });

it("is a table: times across, people down, the reader's row first and marked", () => {
  draw();
  expect(heads()).toHaveLength(4);
  const rows = within(table()).getAllByRole("row").slice(1);
  expect(rows[0]).toHaveTextContent("Priya Raghunathan (you)");
  // The GM put the times up and is not asked.
  expect(within(table()).queryByRole("rowheader", { name: /Dana/ })).not.toBeInTheDocument();
});

it("gives only the reader's row buttons, each named for its answer and its time", () => {
  draw();
  const mine = rowOf("Priya");
  expect(within(mine).getByRole("button", { name: `Yes for ${slotName(MON)}` })).toBeInTheDocument();
  expect(within(mine).getByRole("button", { name: `No for ${slotName(SAT)}` })).toBeInTheDocument();
  expect(within(rowOf("Marcus")).queryByRole("button")).not.toBeInTheDocument();
});

it("says everyone else's answers in words, and silence as not answered", () => {
  draw();
  const marcus = within(rowOf("Marcus")).getAllByRole("cell");
  expect(marcus.map((c) => c.textContent)).toEqual(["Yes", "No", "Yes", "No"]);
  const ade = within(rowOf("Ade")).getAllByRole("cell");
  expect(ade[0]).toHaveTextContent("Not answered");
});

it("scores each time in points, and says what a point is", () => {
  draw();
  expect(heads()[0]).toHaveTextContent("7 pts");
  expect(within(heads()[0]).getByTitle("two for a yes, one for a maybe")).toHaveTextContent("pts");
});

it("stars the time ahead so far, and says so in words", () => {
  draw();
  expect(within(heads()[0]).getByText("Ahead so far")).toBeInTheDocument();
  expect(within(heads()[1]).queryByText("Ahead so far")).not.toBeInTheDocument();
  expect(screen.getByText("ahead so far")).toBeInTheDocument();
});

it("stars every time tied for the top", () => {
  draw({ votes: votesFrom({ "t-mon": { "u-marcus": "yes" }, "t-tue": { "u-ines": "yes" } }) });
  expect(within(heads()[0]).getByText("Ahead so far")).toBeInTheDocument();
  expect(within(heads()[1]).getByText("Ahead so far")).toBeInTheDocument();
  expect(within(heads()[2]).queryByText("Ahead so far")).not.toBeInTheDocument();
});

it("stars nothing while nothing is ahead, and the key says when one appears", () => {
  draw({ votes: votesFrom({ "t-mon": { "u-marcus": "no" } }) });
  expect(screen.queryByText("Ahead so far")).not.toBeInTheDocument();
  expect(screen.getByText("appears once a time is ahead")).toBeInTheDocument();
});

it("writes out who usually can't make a time", () => {
  draw({ clashes: { "t-tue": ["Marcus", "Ade"] } });
  expect(heads()[1]).toHaveTextContent("Marcus, Ade usually can’t");
  expect(heads()[0]).not.toHaveTextContent("usually can’t");
});

it("cycles the reader's own answer on a press", async () => {
  const { onCycle } = draw();
  await userEvent.click(screen.getByRole("button", { name: `Yes for ${slotName(MON)}` }));
  expect(onCycle).toHaveBeenCalledWith(expect.objectContaining({ id: "t-mon" }), "yes");
});

it("says Saving on the one cell that is saving, and leaves the rest of the row alone", () => {
  draw({ saving: { "t-mon": "maybe" } });
  const saving = screen.getByRole("button", { name: `Saving your answer for ${slotName(MON)}` });
  expect(saving).toHaveTextContent("Saving");
  expect(saving).toHaveAttribute("aria-busy", "true");
  expect(screen.getByRole("button", { name: `No for ${slotName(SAT)}` })).not.toHaveAttribute(
    "aria-busy",
  );
});

it("marks a cell whose answer did not save, keeping the answer it had", () => {
  draw({ failed: { slotId: "t-mon", next: "maybe" } });
  const cell = screen.getByRole("button", { name: `Yes for ${slotName(MON)}` }).closest("td");
  expect(within(cell).getByText("Not saved")).toBeInTheDocument();
});

it("offers the GM Remove under each time while more than two are left", async () => {
  const { onRemove } = draw({ isGm: true, me: "u-dana" });
  const removes = screen.getAllByRole("button", { name: /^Remove / });
  expect(removes).toHaveLength(4);
  await userEvent.click(screen.getByRole("button", { name: `Remove ${slotName(SAT)}` }));
  expect(onRemove).toHaveBeenCalledWith(expect.objectContaining({ id: "t-sat" }));
});

it("offers no Remove with two times left", () => {
  draw({ isGm: true, me: "u-dana", session: voteSession({ time_slots: voteSession().time_slots.slice(0, 2) }) });
  expect(screen.queryByRole("button", { name: /^Remove / })).not.toBeInTheDocument();
});

it("leaves the GM without a row of their own, and the key without “your row”", () => {
  draw({ isGm: true, me: "u-dana" });
  expect(screen.queryByText("(you)")).not.toBeInTheDocument();
  expect(screen.queryByText(/your row: tap a cell/)).not.toBeInTheDocument();
});

describe("a traveller (D17)", () => {
  it("prints every time in the reader's zone, and the table's day only where it differs", () => {
    // The *table* is in London; the reader is where they always are. Monday
    // at 8 PM in Chicago is 2 AM Tuesday there.
    draw({ session: voteSession({ campaign_timezone: "Europe/London" }) });
    expect(heads()[0]).toHaveTextContent("Tuesday for the table");
    expect(heads()[3]).not.toHaveTextContent("for the table");
    // A zone marker is there, and it is not the table's: CLDR spells London
    // "GMT+1" in en-US, so no literal is asserted.
    expect(heads()[0].textContent).toMatch(/8:00\s?PM\s\S+/);
    expect(heads()[0].textContent).not.toMatch(/BST|GMT\+1/);
  });

  it("says nothing about the table's day when there is nothing to reconcile", () => {
    draw();
    expect(table()).not.toHaveTextContent("for the table");
  });
});
