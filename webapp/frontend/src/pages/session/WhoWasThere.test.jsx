/**
 * Who was there (SE-145, #730), on its own: attendance drawn as the roster
 * draws people, a word beside every dot, and no "not there" for attendance
 * nobody took.
 */

import { render, screen, within } from "@testing-library/react";
import WhoWasThere from "./WhoWasThere.jsx";
import { ATTENDANCE, MEMBERS, NO_ATTENDANCE } from "./testData.js";

const done = (result) => ({ status: "done", result });

it("leads with the GM, who ran it, then each character there or not", () => {
  render(<WhoWasThere read={done(ATTENDANCE)} members={MEMBERS} />);
  const rows = screen.getAllByRole("listitem");
  expect(rows[0]).toHaveTextContent("Dana Whitlock she/herran itThere");
  expect(rows[1]).toHaveTextContent("Ossian Vale he/himPriya RaghunathanThere");
  expect(within(rows[5]).getByText("Not there")).toBeInTheDocument();
});

it("says attendance was never taken rather than calling everybody not there", () => {
  render(<WhoWasThere read={done(NO_ATTENDANCE)} members={MEMBERS} />);
  expect(screen.getByText("Nobody has said who was there yet.")).toBeInTheDocument();
  expect(screen.queryByText("Not there")).not.toBeInTheDocument();
  expect(screen.queryByText("There")).not.toBeInTheDocument();
});

// R1-6: the owner saw the sentence *and* every member listed under it, which
// reads as "these people were there" beneath "nobody has said". Until
// somebody marks it there is no list to draw.
it("lists nobody under the sentence when attendance was never taken (R1-6)", () => {
  render(<WhoWasThere read={done(NO_ATTENDANCE)} members={MEMBERS} />);
  expect(screen.getByText("Nobody has said who was there yet.")).toBeInTheDocument();
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
  expect(screen.queryByText("Dana Whitlock", { exact: false })).not.toBeInTheDocument();
});

it("draws the list, and not the sentence, once anybody is marked there", () => {
  render(<WhoWasThere read={done(ATTENDANCE)} members={MEMBERS} />);
  expect(screen.queryByText("Nobody has said who was there yet.")).not.toBeInTheDocument();
  expect(screen.getByRole("list")).toBeInTheDocument();
});

it("says it is loading, and when it wouldn’t load", () => {
  const { rerender } = render(<WhoWasThere read={{ status: "busy" }} members={MEMBERS} />);
  expect(screen.getByText("Loading who was there…")).toBeInTheDocument();
  rerender(<WhoWasThere read={{ status: "failed", retry: () => {} }} members={MEMBERS} />);
  expect(screen.getByText("Wayside Table couldn’t load who was there")).toBeInTheDocument();
});
