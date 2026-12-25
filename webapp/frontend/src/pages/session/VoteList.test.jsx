/**
 * The vote on a phone (D29, #730): the same times, one per row, the reader's
 * answer inline and everyone else's as a tally.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import VoteList from "./VoteList.jsx";
import { readVote } from "./vote.js";
import { slotName } from "./sessionText.js";
import { MEMBERS, MON, TUE, VOTES, voteSession } from "./testData.js";

process.env.TZ = "America/Chicago";

function draw(o = {}) {
  const { session = voteSession(), me = "u-priya", saving = {}, failed = null, onPick = vi.fn() } = o;
  const vote = readVote({ session, members: MEMBERS, votes: VOTES, me });
  render(
    <VoteList
      vote={vote}
      clashes={{ "t-tue": ["Marcus", "Ade"] }}
      tableZone={session.campaign_timezone}
      me={me}
      saving={saving}
      failed={failed}
      onPick={onPick}
    />,
  );
  return { onPick };
}

const rows = () => screen.getAllByRole("listitem");

it("is one row per time, the leader with a chip that says so", () => {
  draw();
  expect(rows()).toHaveLength(4);
  expect(within(rows()[0]).getByText("Ahead so far")).toBeInTheDocument();
  expect(within(rows()[1]).queryByText("Ahead so far")).not.toBeInTheDocument();
});

it("collapses everyone else to a tally, with the words for a screen reader", () => {
  draw();
  expect(within(rows()[0]).getByText("3 yes, 1 maybe, 0 no")).toBeInTheDocument();
  expect(rows()[1]).toHaveTextContent("Marcus, Ade usually can’t");
});

it("puts the reader's own answer inline, pressed", async () => {
  const { onPick } = draw();
  const group = within(rows()[0]).getByRole("group", { name: `Your answer for ${slotName(MON)}` });
  expect(within(group).getByRole("button", { name: `Yes for ${slotName(MON)}` })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await userEvent.click(within(group).getByRole("button", { name: `No for ${slotName(MON)}` }));
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: "t-mon" }), "no");
});

it("takes an answer back when the pressed one is pressed again", async () => {
  const { onPick } = draw();
  await userEvent.click(screen.getByRole("button", { name: `Yes for ${slotName(MON)}` }));
  expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ id: "t-mon" }), null);
});

it("says on the row itself that an answer did not save", () => {
  draw({ failed: { slotId: "t-tue", next: "no" } });
  expect(within(rows()[1]).getByRole("alert")).toHaveTextContent(
    "Wayside Table couldn’t save your answer. It still shows what it was.",
  );
  // It still shows what it was: Tuesday is a yes.
  expect(screen.getByRole("button", { name: `Yes for ${slotName(TUE)}` })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

it("gives the GM the times and the tallies, and no answer to give", () => {
  draw({ me: "u-dana" });
  expect(screen.queryByRole("group")).not.toBeInTheDocument();
  expect(within(rows()[0]).getByText("3 yes, 1 maybe, 0 no")).toBeInTheDocument();
});
