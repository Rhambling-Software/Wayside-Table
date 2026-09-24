/**
 * The session page's head and Manage menu (#730; the drawing's `sessHead`
 * and `MANAGE`).
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ManageMenu, SessionHead } from "./SessionHead.jsx";

it("labels the session by its number and heads it by the number when it has no title", () => {
  render(
    <SessionHead
      session={{ number: 14, title: null, description: null }}
      chip={{ kind: "warn", word: "Finding a time" }}
      lead="No time yet."
    />,
  );
  expect(screen.getByRole("heading", { level: 1, name: "Session 14" })).toBeInTheDocument();
  // The chip is a word, whatever colour it also is.
  expect(screen.getByText("Finding a time")).toBeInTheDocument();
  expect(screen.getByText("No time yet.")).toBeInTheDocument();
});

it("heads a titled session by its title, and says what it is about", () => {
  render(
    <SessionHead
      session={{ number: 14, title: "The Coast Road", description: "Bring the ledger." }}
      chip={{ kind: "warn", word: "Pencilled in" }}
    />,
  );
  expect(screen.getByRole("heading", { level: 1, name: "The Coast Road" })).toBeInTheDocument();
  expect(screen.getByText("Session 14")).toBeInTheDocument();
  expect(screen.getByText("Bring the ledger.")).toBeInTheDocument();
  expect(screen.getByText("Pencilled in")).toBeInTheDocument();
});

it("opens Manage as a menu, and runs what is chosen", async () => {
  const edit = vi.fn();
  const cancel = vi.fn();
  render(
    <ManageMenu
      groups={[
        [{ label: "Edit the title and description", onSelect: edit }],
        [{ label: "Cancel the session", danger: true, onSelect: cancel }],
      ]}
    />,
  );
  const trigger = screen.getByRole("button", { name: /Manage/ });
  expect(trigger).toHaveAttribute("aria-haspopup", "menu");
  await userEvent.click(trigger);
  const menu = screen.getByRole("menu", { name: "Manage" });
  // Keyboard: the first item has focus, and Down moves to the next.
  expect(within(menu).getByRole("menuitem", { name: "Edit the title and description" })).toHaveFocus();
  await userEvent.keyboard("{ArrowDown}{Enter}");
  expect(cancel).toHaveBeenCalled();
  expect(edit).not.toHaveBeenCalled();
});
