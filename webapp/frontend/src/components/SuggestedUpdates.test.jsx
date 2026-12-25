/**
 * Suggested updates and the ledger's items on a sheet (#1464, D374): nothing
 * when there is nothing to decide, each kind's sentence and choices, what a
 * choice asks the server, and the reason the last ledger change didn't go.
 */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { LedgerItems, SAYS, SuggestedUpdates } from "./SuggestedUpdates.jsx";

const api = vi.hoisted(() => ({
  fetchFoundrySuggestions: vi.fn(),
  fetchPageFoundrySuggestions: vi.fn(),
  acceptFoundrySuggestion: vi.fn(),
  dismissFoundrySuggestion: vi.fn(),
  fetchPageLedgerItems: vi.fn(),
}));
vi.mock("../api/foundry.js", () => api);

const gained = { id: "s1", kind: "gained", character_name: "Wren", name: "Potion of Healing", qty: 2 };
const removed = { id: "s2", kind: "removed", character_name: "Wren", name: "Ring of Feather Falling", qty: 1 };
const moved = { id: "s3", kind: "moved", character_name: "Ossian", from_character_name: "Wren", name: "Rope", qty: 1 };

const click = (el) =>
  act(async () => {
    fireEvent.click(el);
  });

beforeEach(() => {
  vi.resetAllMocks();
  api.acceptFoundrySuggestion.mockResolvedValue({ status: "accepted" });
  api.dismissFoundrySuggestion.mockResolvedValue({ status: "dismissed" });
});

test("nothing is drawn when Foundry and the ledger agree", async () => {
  api.fetchFoundrySuggestions.mockResolvedValue([]);
  const { container } = render(<SuggestedUpdates campaignId="c1" />);
  await waitFor(() => expect(api.fetchFoundrySuggestions).toHaveBeenCalledWith("c1"));
  expect(container).toBeEmptyDOMElement();
});

test("each kind says what happened in Foundry, with its own choices", async () => {
  api.fetchFoundrySuggestions.mockResolvedValue([gained, removed, moved]);
  render(<SuggestedUpdates campaignId="c1" />);
  expect(await screen.findByText("Wren picked up Potion of Healing ×2 in Foundry.")).toBeInTheDocument();
  expect(screen.getByText("Foundry no longer has the ledger’s Ring of Feather Falling (Wren).")).toBeInTheDocument();
  expect(screen.getByText("Rope moved from Wren to Ossian in Foundry.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: SAYS.title })).toBeInTheDocument();
  for (const name of [SAYS.add, SAYS.notTreasure, SAYS.remove, SAYS.pool, SAYS.move]) {
    expect(screen.getAllByRole("button", { name }).length).toBeGreaterThan(0);
  }
});

test("Add to the ledger accepts; Not treasure dismisses; Give to the party says so", async () => {
  api.fetchFoundrySuggestions.mockResolvedValue([gained, removed]);
  render(<SuggestedUpdates campaignId="c1" />);
  await click(await screen.findByRole("button", { name: SAYS.add }));
  expect(api.acceptFoundrySuggestion).toHaveBeenCalledWith("c1", "s1", null);
  await waitFor(() => expect(screen.queryByText(/Potion of Healing/)).not.toBeInTheDocument());
  await click(screen.getByRole("button", { name: SAYS.pool }));
  expect(api.acceptFoundrySuggestion).toHaveBeenCalledWith("c1", "s2", "pool");
});

test("Not treasure dismisses the suggestion", async () => {
  api.fetchFoundrySuggestions.mockResolvedValue([gained]);
  render(<SuggestedUpdates campaignId="c1" />);
  await click(await screen.findByRole("button", { name: SAYS.notTreasure }));
  expect(api.dismissFoundrySuggestion).toHaveBeenCalledWith("c1", "s1");
});

test("on a sheet: that character's suggestions, and why the last change didn't go", async () => {
  api.fetchPageFoundrySuggestions.mockResolvedValue({ suggestions: [], problem: "Not enough coins." });
  render(<SuggestedUpdates campaignId="c1" entryId="e1" />);
  expect(await screen.findByText(SAYS.problem("Not enough coins."))).toBeInTheDocument();
  expect(api.fetchPageFoundrySuggestions).toHaveBeenCalledWith("c1", "e1");
});

test("a failed choice says so plainly", async () => {
  api.fetchFoundrySuggestions.mockResolvedValue([gained]);
  api.acceptFoundrySuggestion.mockRejectedValue(new Error("boom"));
  render(<SuggestedUpdates campaignId="c1" />);
  await click(await screen.findByRole("button", { name: SAYS.add }));
  expect(await screen.findByText(SAYS.failed)).toBeInTheDocument();
});

test("the ledger's items on a sheet, marked as edited on the ledger; nothing when it holds none", async () => {
  api.fetchPageLedgerItems.mockResolvedValue([{ id: "l1", name: "Rope", qty: 3, page: null }]);
  render(<LedgerItems campaignId="c1" entryId="e1" />);
  expect(await screen.findByText("Rope ×3")).toBeInTheDocument();
  expect(screen.getByText(SAYS.ledgerNote)).toBeInTheDocument();
  api.fetchPageLedgerItems.mockResolvedValue([]);
  const { container } = render(<LedgerItems campaignId="c1" entryId="e2" />);
  await waitFor(() => expect(api.fetchPageLedgerItems).toHaveBeenCalledWith("c1", "e2"));
  expect(container).toBeEmptyDOMElement();
});

test("a decision moves the focus to the next one, then to the section, and says how many are left (#1686)", async () => {
  api.fetchFoundrySuggestions.mockResolvedValue([gained, removed]);
  render(<SuggestedUpdates campaignId="c1" />);
  await click(await screen.findByRole("button", { name: SAYS.add }));
  const next = screen.getByText(/Ring of Feather Falling/).closest("li").querySelector("button");
  await waitFor(() => expect(next).toHaveFocus());
  expect(screen.getByRole("status")).toHaveTextContent(SAYS.left(1));

  await click(next);
  const section = screen.getByRole("heading", { name: SAYS.title }).closest("section");
  await waitFor(() => expect(section).toHaveFocus());
  expect(screen.getByRole("status")).toHaveTextContent(SAYS.left(0));
});

test("a read that failed says so and is asked again; a refusal draws nothing (#1687)", async () => {
  api.fetchFoundrySuggestions.mockRejectedValueOnce(Object.assign(new Error("x"), { status: 502 }));
  api.fetchFoundrySuggestions.mockResolvedValue([gained]);
  const { unmount } = render(<SuggestedUpdates campaignId="c1" />);
  expect(await screen.findByText("Wayside Table couldn’t load the suggested updates.")).toBeInTheDocument();
  await click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Wren picked up Potion of Healing ×2 in Foundry.")).toBeInTheDocument();
  expect(screen.queryByText("Wayside Table couldn’t load the suggested updates.")).toBeNull();
  unmount();
  api.fetchFoundrySuggestions.mockRejectedValue(Object.assign(new Error("x"), { status: 403 }));
  const { container } = render(<SuggestedUpdates campaignId="c2" />);
  await act(async () => {});
  expect(container).toBeEmptyDOMElement();
});
