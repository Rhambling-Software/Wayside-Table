/**
 * Loot & XP (SE-133, #730), on its own: three read-only tables with row
 * headers, signs as words, and a failure that leaves the page alone.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Ledger from "./Ledger.jsx";
import { GOLD, LOOT, MEMBERS, XP } from "./testData.js";

const routed = (href) => ({ href });
const done = (result) => ({ status: "done", result });

it("draws each table with its row headers", () => {
  render(<Ledger read={done({ loot: LOOT, xp: XP, gold: GOLD })} members={MEMBERS} campaignId="c-1" routed={routed} />);
  const tables = screen.getAllByRole("table");
  expect(tables).toHaveLength(3);
  expect(within(tables[0]).getByRole("rowheader", { name: "Brass split-key" })).toBeInTheDocument();
  expect(within(tables[0]).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
    "Loot",
    "How many",
    "Worth",
    "Who has it",
  ]);
  // Nothing worth given is said, not left blank.
  expect(within(tables[0]).getByRole("row", { name: /Brass split-key/ })).toHaveTextContent("not given");
});

it("says each amount's sign in words as well as colour", () => {
  render(<Ledger read={done({ loot: [], xp: [], gold: GOLD })} members={MEMBERS} campaignId="c-1" routed={routed} />);
  expect(screen.getByText("+1,250 sp")).toHaveClass("amt--plus");
  expect(screen.getByText("−12 sp")).toHaveClass("amt--minus");
  expect(screen.getByText("0 sp")).not.toHaveClass("amt--plus");
});

it("draws only the tables that have something in them", () => {
  render(<Ledger read={done({ loot: [], xp: XP, gold: [] })} members={MEMBERS} campaignId="c-1" routed={routed} />);
  expect(screen.getAllByRole("table")).toHaveLength(1);
});

it("says when it wouldn’t load, and tries again", async () => {
  const retry = vi.fn();
  render(<Ledger read={{ status: "failed", retry }} members={MEMBERS} campaignId="c-1" routed={routed} />);
  expect(screen.getByText("Wayside Table couldn’t load loot and XP")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalled();
});
