/**
 * Shown at the table (IS-017, #730), on its own: in the order shown, each at
 * its wall time in the reader's zone (Q-14), and Open shows what the table saw.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ShownAtTheTable from "./ShownAtTheTable.jsx";
import { REVEALS } from "./testData.js";

process.env.TZ = "America/Chicago";

it("lists what was shown oldest first, with the time in the reader's zone", () => {
  render(<ShownAtTheTable reveals={REVEALS} />);
  const rows = screen.getAllByRole("listitem");
  expect(rows[0]).toHaveTextContent("The ledger's coastal mapshown at 9:41 PM CDT to everyone");
  expect(rows[1]).toHaveTextContent("The Tidewatch wren-and-keyshown at 9:49 PM CDT to everyone");
});

it("says when it also went to Discord", () => {
  render(<ShownAtTheTable reveals={[{ ...REVEALS[1], targets: ["players", "discord"] }]} />);
  expect(screen.getByRole("listitem")).toHaveTextContent("to everyone, and in Discord");
});

it("says when it also went to Foundry, and where else it went", () => {
  render(<ShownAtTheTable reveals={[{ ...REVEALS[1], targets: ["players", "foundry"] }]} />);
  expect(screen.getByRole("listitem")).toHaveTextContent("shown at 9:41 PM CDT to everyone, and in Foundry");
});

it("says so, with both, when it went to Discord and Foundry", () => {
  render(<ShownAtTheTable reveals={[{ ...REVEALS[1], targets: ["players", "discord", "foundry"] }]} />);
  expect(screen.getByRole("listitem")).toHaveTextContent("to everyone, and in Discord and Foundry");
});

it("a handout the GM showed in Foundry reads 'shown in Foundry at', and opens with its text", async () => {
  const fromFoundry = { id: "r-9", session_id: "s-13", shelf_card_id: null, title: "The harbour master's warrant", player_text: "By order of the harbour.", targets: ["from_foundry"], revealed_at: "2026-09-08T02:55:00Z", revoked_at: null };
  render(<ShownAtTheTable reveals={[fromFoundry]} />);
  expect(screen.getByRole("listitem")).toHaveTextContent("shown in Foundry at 9:55 PM CDT to everyone");
  await userEvent.click(screen.getByRole("button", { name: "Open The harbour master's warrant" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("By order of the harbour.");
  expect(dialog).toHaveTextContent("Shown in Foundry at 9:55 PM CDT to everyone.");
});

it("opens what the table was shown, and closes again", async () => {
  render(<ShownAtTheTable reveals={REVEALS} />);
  await userEvent.click(screen.getByRole("button", { name: "Open The Tidewatch wren-and-key" }));
  const dialog = screen.getByRole("dialog", { name: "The Tidewatch wren-and-key" });
  expect(dialog).toHaveTextContent("A wren, and a key, pressed into the board.");
  await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
