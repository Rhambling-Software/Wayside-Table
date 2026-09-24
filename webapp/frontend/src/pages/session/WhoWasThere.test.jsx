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

it("says it is loading, and when it would not load", () => {
  const { rerender } = render(<WhoWasThere read={{ status: "busy" }} members={MEMBERS} />);
  expect(screen.getByText("Loading who was there…")).toBeInTheDocument();
  rerender(<WhoWasThere read={{ status: "failed", retry: () => {} }} members={MEMBERS} />);
  expect(screen.getByText("Who was there would not load")).toBeInTheDocument();
});
