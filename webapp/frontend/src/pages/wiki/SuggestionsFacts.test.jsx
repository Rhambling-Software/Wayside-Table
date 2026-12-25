/**
 * Suggested wiki updates — "Facts that may have changed" (#1280, lane 6j):
 * the card per page, the row per fact, Use it / Change it… / Not this one,
 * the receipt with Undo, and the session line's count.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Suggestions from "./Suggestions.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreProposals: vi.fn(),
  fetchLoreSuggestions: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
  fetchFactSuggestions: vi.fn(),
  applyFactSuggestion: vi.fn(),
  undoFactSuggestion: vi.fn(),
  dismissFactSuggestion: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn(), fetchSession: vi.fn() }));
vi.mock("../../api/sessions.js", () => sessionsApi);

const SESSION = { id: "s-12", number: 12, title: "The drowned bell" };
const YS = { id: "e-ys", title: "Ysolde Marr", entry_type: "npc", type_label: "NPC" };
const STATUS = {
  id: "fs-1",
  label: "Status",
  old_value: "Alive",
  value: "Dead",
  quote: "She went under with the bell.",
  speaker: "Wren",
  at_seconds: 3860,
  status: "pending",
  written: true,
  entry: YS,
  session: SESSION,
};
const ALLEG = {
  id: "fs-2",
  label: "Allegiances",
  old_value: "Tidewatch Company",
  value: "The Saltborn",
  quote: "Turns out she was Saltborn the whole time.",
  speaker: "Priya",
  at_seconds: 2885,
  status: "pending",
  written: false,
  entry: YS,
  session: SESSION,
};
const RULER = {
  id: "fs-3",
  label: "Ruler",
  old_value: null,
  value: "Harbourmaster Venn",
  quote: "Venn holds the keys to the bridge now.",
  speaker: null,
  at_seconds: null,
  status: "pending",
  written: false,
  entry: { id: "e-kb", title: "Kettlebridge", entry_type: "settlement", type_label: "Settlement" },
  session: SESSION,
};

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/campaigns/c1/wiki/proposals"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/proposals" element={<Suggestions />} />
      </Routes>
    </MemoryRouter>,
  );
}

const card = async (name) => (await screen.findByRole("link", { name })).closest("li.fsug-card");

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchMembers.mockResolvedValue([]);
  api.fetchLoreEntries.mockResolvedValue([]);
  api.fetchLoreProposals.mockResolvedValue([]);
  api.fetchLoreSuggestions.mockResolvedValue([]);
  api.fetchRelationshipProposals.mockResolvedValue([]);
  api.fetchFactSuggestions.mockResolvedValue({ suggestions: [STATUS, ALLEG, RULER] });
  sessionsApi.fetchSessions.mockResolvedValue([{ id: "s-12", number: 12, status: "completed", has_summary: true }]);
  sessionsApi.fetchSession.mockResolvedValue({
    id: "s-12",
    number: 12,
    status: "completed",
    summary: "x",
    lore_generation_status: "ready",
    wiki_suggestion_count: 0,
    fact_suggestions_waiting: 3,
  });
});

it("draws a group of cards, one per page, one row per change, and counts them", async () => {
  renderIt();
  expect(await screen.findByRole("heading", { name: "Facts that may have changed · 3" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 1, name: "Suggested wiki updates · 3" })).toBeInTheDocument();
  const ys = await card("Ysolde Marr");
  expect(within(ys).getByText("NPC")).toBeInTheDocument();
  expect(within(ys).getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByRole("link", { name: "Kettlebridge" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-kb");
});

it("says old to new, what the GM wrote, and quotes it in a blockquote with who, session and h:mm:ss", async () => {
  renderIt();
  const ys = await card("Ysolde Marr");
  const row = within(ys).getByText("Dead").closest("li");
  expect(row).toHaveTextContent("Alive");
  expect(within(row).getByText("You wrote “Alive”.")).toBeInTheDocument();
  const quote = within(row).getByText("“She went under with the bell.”").closest("blockquote");
  expect(quote).toHaveTextContent("— Wren, Session 12 at 1:04:20");
  expect(within(quote).getByRole("link", { name: "Session 12" })).toHaveAttribute("href", "/sessions/s-12");
  // Allegiances was not written by the GM.
  const other = within(ys).getByText("The Saltborn").closest("li");
  expect(within(other).queryByText(/You wrote/)).toBeNull();
  expect(other.querySelector("blockquote")).toHaveTextContent("— Priya, Session 12 at 0:48:05");
});

it("draws an empty old value as a dash, and leaves out a speaker and time it does not have", async () => {
  renderIt();
  const kb = await card("Kettlebridge");
  const row = within(kb).getByText("Harbourmaster Venn").closest("li");
  expect(within(row).getByLabelText("empty")).toHaveTextContent("—");
  expect(within(row).getByText("“Venn holds the keys to the bridge now.”").closest("blockquote")).toHaveTextContent("— Session 12");
  expect(row).not.toHaveTextContent(" at ");
});

it("names every button by what it does to which page", async () => {
  renderIt();
  expect(await screen.findByRole("button", { name: "Use it: Status Dead for Ysolde Marr" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Change it…: Status for Ysolde Marr" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Not this one: Status Dead for Ysolde Marr" })).toBeInTheDocument();
});

it("Use it writes the fact, leaves a receipt with Undo, and moves focus to Undo", async () => {
  api.applyFactSuggestion.mockResolvedValue({ suggestion: { ...STATUS, status: "used" }, sidebar_fields: [], version_id: "v2" });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Use it: Status Dead for Ysolde Marr" }));
  await waitFor(() => expect(api.applyFactSuggestion).toHaveBeenCalledWith("c1", "fs-1", undefined));
  expect(await screen.findByText("Dead", { selector: "b" })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Status is now Dead.");
  const undo = screen.getByRole("button", { name: "Undo: Status Dead for Ysolde Marr" });
  await waitFor(() => expect(undo).toHaveFocus());
  expect(screen.getByRole("heading", { level: 1, name: "Suggested wiki updates · 2" })).toBeInTheDocument();
});

it("Undo takes it back to the suggestion and focuses Use it", async () => {
  api.applyFactSuggestion.mockResolvedValue({ suggestion: STATUS, sidebar_fields: [], version_id: "v2" });
  api.undoFactSuggestion.mockResolvedValue({ ...STATUS, status: "pending" });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Use it: Status Dead for Ysolde Marr" }));
  await userEvent.click(await screen.findByRole("button", { name: "Undo: Status Dead for Ysolde Marr" }));
  await waitFor(() => expect(api.undoFactSuggestion).toHaveBeenCalledWith("c1", "fs-1"));
  const use = await screen.findByRole("button", { name: "Use it: Status Dead for Ysolde Marr" });
  await waitFor(() => expect(use).toHaveFocus());
});

it("says on the receipt when Undo is refused", async () => {
  api.applyFactSuggestion.mockResolvedValue({ suggestion: STATUS, sidebar_fields: [], version_id: "v2" });
  api.undoFactSuggestion.mockRejectedValue(Object.assign(new Error("That fact was edited since."), { status: 409 }));
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Use it: Status Dead for Ysolde Marr" }));
  await userEvent.click(await screen.findByRole("button", { name: "Undo: Status Dead for Ysolde Marr" }));
  expect(await screen.findByText("Wayside Table couldn’t undo it. Try again. (That fact was edited since.)")).toBeInTheDocument();
});

it("Change it… on Status offers the four values, prefilled, and sends the chosen one", async () => {
  api.applyFactSuggestion.mockResolvedValue({ suggestion: { ...STATUS, status: "changed" }, sidebar_fields: [], version_id: "v2" });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Change it…: Status for Ysolde Marr" }));
  const select = await screen.findByRole("combobox", { name: "Status" });
  await waitFor(() => expect(select).toHaveFocus());
  expect(within(select).getAllByRole("option").map((o) => o.textContent)).toEqual(["Alive", "Dead", "Missing", "Unknown"]);
  expect(select).toHaveValue("Dead");
  await userEvent.selectOptions(select, "Missing");
  await userEvent.click(screen.getByRole("button", { name: "Save: Status for Ysolde Marr" }));
  await waitFor(() => expect(api.applyFactSuggestion).toHaveBeenCalledWith("c1", "fs-1", "Missing"));
  expect(await screen.findByRole("status")).toHaveTextContent("Status is now Missing.");
});

it("Change it… on a free-text fact is a field with the suggestion in it; Cancel returns focus", async () => {
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Change it…: Allegiances for Ysolde Marr" }));
  const field = await screen.findByRole("textbox", { name: "Allegiances" });
  expect(field).toHaveValue("The Saltborn");
  await userEvent.click(screen.getByRole("button", { name: "Cancel: Allegiances for Ysolde Marr" }));
  const again = await screen.findByRole("button", { name: "Change it…: Allegiances for Ysolde Marr" });
  await waitFor(() => expect(again).toHaveFocus());
  expect(api.applyFactSuggestion).not.toHaveBeenCalled();
});

it("Not this one drops the row for good and moves focus to the next row's Use it", async () => {
  api.dismissFactSuggestion.mockResolvedValue({ ...STATUS, status: "rejected" });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Not this one: Status Dead for Ysolde Marr" }));
  await waitFor(() => expect(api.dismissFactSuggestion).toHaveBeenCalledWith("c1", "fs-1"));
  await waitFor(() => expect(screen.queryByText("Dead")).not.toBeInTheDocument());
  const next = screen.getByRole("button", { name: "Use it: Allegiances The Saltborn for Ysolde Marr" });
  await waitFor(() => expect(next).toHaveFocus());
  expect(screen.getByRole("heading", { name: "Facts that may have changed · 2" })).toBeInTheDocument();
});

it("says on the row that failed, and every other button waits meanwhile", async () => {
  let fail;
  api.applyFactSuggestion.mockReturnValue(new Promise((_, rej) => (fail = rej)));
  renderIt();
  const row = (await card("Ysolde Marr")).querySelector("li");
  await userEvent.click(within(row).getByRole("button", { name: /^Use it/ }));
  for (const b of screen.getAllByRole("button", { name: /^Not this one/ })) expect(b).toBeDisabled();
  fail(Object.assign(new Error("down"), { status: 500 }));
  expect(await within(row).findByText("Wayside Table couldn’t write it. The suggestion is still here. Try again.")).toBeInTheDocument();
  expect(within(row).getByRole("button", { name: /^Use it/ })).toBeEnabled();
});

it("adds how many facts may have changed to the session's line, with the plural right", async () => {
  renderIt();
  const stages = await screen.findByRole("list", { name: "Where each session’s suggestions stand" });
  expect(within(stages).getByText("3 facts may have changed")).toBeInTheDocument();
});

it("says '1 fact may have changed' for one", async () => {
  sessionsApi.fetchSession.mockResolvedValue({
    id: "s-12",
    number: 12,
    status: "completed",
    summary: "x",
    lore_generation_status: "ready",
    wiki_suggestion_count: 0,
    fact_suggestions_waiting: 1,
  });
  api.fetchFactSuggestions.mockResolvedValue({ suggestions: [RULER] });
  renderIt();
  const stages = await screen.findByRole("list", { name: "Where each session’s suggestions stand" });
  expect(within(stages).getByText("1 fact may have changed")).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Facts that may have changed · 1" })).toBeInTheDocument();
});

it("leaves the group out when there are none, and the line without a count", async () => {
  api.fetchFactSuggestions.mockResolvedValue({ suggestions: [] });
  sessionsApi.fetchSession.mockResolvedValue({
    id: "s-12",
    number: 12,
    status: "completed",
    summary: "x",
    lore_generation_status: "ready",
    wiki_suggestion_count: 0,
  });
  renderIt();
  expect(await screen.findByText(/Nothing suggested/)).toBeInTheDocument();
  expect(screen.queryByText(/Facts that may have changed/)).toBeNull();
  expect(screen.queryByText(/may have changed/)).toBeNull();
});

it("draws no empty quotation marks when a suggestion's quote has gone with its transcript", async () => {
  api.fetchFactSuggestions.mockResolvedValue({ suggestions: [{ ...RULER, quote: null }] });
  renderIt();
  const kb = await card("Kettlebridge");
  expect(within(kb).queryByText("“”")).toBeNull();
  expect(within(kb).getByRole("link", { name: "Session 12" })).toBeInTheDocument();
});

it("keeps the arrow with a long new value", async () => {
  renderIt();
  const kb = await card("Kettlebridge");
  const value = within(kb).getByText("Harbourmaster Venn");
  expect(value.closest(".fsug-row__to")).toHaveTextContent("→Harbourmaster Venn");
});
