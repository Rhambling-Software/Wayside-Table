/**
 * Suggestions — Suggested wiki updates, the GM's whole queue (WIKI-10, lane 8
 * PR P4). Ported from `WikiProposals.test.jsx`'s #385 rules: the destination
 * is named before the click, approving leaves a receipt, one action runs at a
 * time, and a failure is said on its own row.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Suggestions, { stageOf } from "./Suggestions.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreProposals: vi.fn(),
  fetchLoreSuggestions: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
  fetchFactSuggestions: vi.fn(),
  approveLoreEntry: vi.fn(),
  deleteLoreEntry: vi.fn(),
  updateLoreEntry: vi.fn(),
  startLoreDraft: vi.fn(),
  approveRelationship: vi.fn(),
  deleteRelationship: vi.fn(),
  discardLoreDraft: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn(), fetchSession: vi.fn() }));
vi.mock("../../api/sessions.js", () => sessionsApi);

const NEW_PAGE = { id: "p-1", entry_type: "npc", title: "Hollow Tom", text: "The ferry’s cook.", linked_session_id: "s-13", created_by: null };
const UPDATE = {
  id: "p-2",
  entry_type: "geography",
  title: "The Drowned Halls",
  text: "The lower gallery floods on a turning tide.",
  proposed_for_entry_id: "e-halls",
  linked_session_id: "s-13",
  created_by: null,
};
const PRIYAS = {
  id: "sg-1",
  lore_entry_id: "e-kettle",
  entry_title: "Kettlebridge",
  entry_type: "settlement",
  suggested_by: { user_id: "u-priya", name: "Priya" },
  page_changed_since: false,
  updated_at: "2026-09-22T10:00:00Z",
};
const REL = {
  id: "r-1",
  from_entry_id: "e-odile",
  from_entry_title: "Odile Marsh",
  to_entry_id: "e-crane",
  to_entry_title: "Halvard Crane",
  relation_label: "reports to",
  inverse_label: "has reporting to him",
};

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/campaigns/c1/wiki/proposals"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/proposals" element={<Suggestions />} />
        <Route path="/campaigns/:id/wiki/:entryId/draft" element={<p>The draft page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchMembers.mockResolvedValue([{ user_id: "u-dana", role: "gm", display_name: "Dana Whitlock" }]);
  api.fetchLoreEntries.mockResolvedValue([
    { id: "e-halls", title: "The Drowned Halls" },
    { id: "e-kettle", title: "Kettlebridge" },
    { id: "e-odile", title: "Odile Marsh" },
    { id: "e-crane", title: "Halvard Crane" },
  ]);
  api.fetchLoreProposals.mockResolvedValue([NEW_PAGE, UPDATE]);
  api.fetchLoreSuggestions.mockResolvedValue([PRIYAS]);
  api.fetchRelationshipProposals.mockResolvedValue([REL]);
  api.fetchFactSuggestions.mockResolvedValue({ suggestions: [] });
  sessionsApi.fetchSessions.mockResolvedValue([
    { id: "s-12", number: 12, status: "completed", has_summary: true },
    { id: "s-13", number: 13, status: "completed", has_summary: true },
    { id: "s-14", number: 14, status: "confirmed", has_summary: false },
  ]);
  sessionsApi.fetchSession.mockImplementation(async (id) =>
    id === "s-13"
      ? { id, number: 13, status: "completed", summary: "x", lore_generation_status: "ready", wiki_suggestion_count: 2 }
      : { id, number: 12, status: "completed", summary: "x", lore_generation_status: "ready", wiki_suggestion_count: 0 },
  );
});

it("turns a player away without reading the queue (WK-181)", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  renderIt();
  expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
  expect(api.fetchLoreProposals).not.toHaveBeenCalled();
  expect(api.fetchLoreSuggestions).not.toHaveBeenCalled();
  expect(api.fetchRelationshipProposals).not.toHaveBeenCalled();
});

it("counts the whole queue, and says where each session's suggestions stand (IS-002, IS-203)", async () => {
  renderIt();
  expect(await screen.findByRole("heading", { level: 1, name: "Suggested wiki updates · 4" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Pages · 3" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Relationships · 1" })).toBeInTheDocument();
  const stages = await screen.findByRole("list", { name: "Where each session’s suggestions stand" });
  expect(within(stages).getByText("Ready · 2")).toBeInTheDocument();
  expect(within(stages).getByText("All reviewed")).toBeInTheDocument();
  expect(within(stages).getByText("Not yet: it hasn’t been played")).toBeInTheDocument();
});

it("names where each button goes before it is pressed (#385)", async () => {
  renderIt();
  const newRow = (await screen.findByText("Hollow Tom")).closest("li");
  expect(within(newRow).getByRole("button", { name: "Add it" })).toBeInTheDocument();
  expect(within(newRow).getByText("Session 13")).toBeInTheDocument();

  const updateRow = screen.getByText("The lower gallery floods on a turning tide.").closest("li");
  expect(within(updateRow).getByText("Update")).toBeInTheDocument();
  expect(within(updateRow).getByRole("link", { name: "The Drowned Halls" })).toBeInTheDocument();
  expect(within(updateRow).getByRole("button", { name: "Review the merge…" })).toBeInTheDocument();

  const priyaRow = screen.getByText("Priya suggests").closest("li");
  expect(within(priyaRow).getByRole("link", { name: "Review the merge…" })).toHaveAttribute(
    "href",
    "/campaigns/c1/wiki/e-kettle/draft?suggestion=sg-1",
  );
});

it("adds a new page in place and leaves a receipt with a way to it (WK-185)", async () => {
  api.approveLoreEntry.mockResolvedValue({ id: "e-tom", title: "Hollow Tom", entry_type: "npc" });
  renderIt();
  const row = (await screen.findByText("Hollow Tom")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Add it" }));
  expect(await screen.findByText("Hollow Tom is in the wiki")).toBeInTheDocument();
  expect(screen.getByText("Added to People.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-tom");
  expect(screen.getByRole("heading", { level: 1, name: "Suggested wiki updates · 3" })).toBeInTheDocument();
});

it("starts a merge draft for an update and opens it", async () => {
  api.startLoreDraft.mockResolvedValue({ id: "d-1" });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Review the merge…" }));
  await waitFor(() => expect(api.startLoreDraft).toHaveBeenCalledWith("c1", "e-halls", { sourceProposalId: "p-2" }));
  expect(await screen.findByText("The draft page")).toBeInTheDocument();
});

it("runs one action at a time, and every other button waits (WK-196)", async () => {
  let finish;
  api.approveLoreEntry.mockReturnValue(new Promise((r) => (finish = r)));
  renderIt();
  const row = (await screen.findByText("Hollow Tom")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Add it" }));
  expect(await within(row).findByRole("button", { name: "Adding…" })).toBeInTheDocument();
  for (const b of screen.getAllByRole("button", { name: "Review the merge…" })) expect(b).toBeDisabled();
  for (const b of screen.getAllByRole("button", { name: "Discard" })) expect(b).toBeDisabled();
  finish({ id: "e-tom", title: "Hollow Tom", entry_type: "npc" });
  expect(await screen.findByText("Hollow Tom is in the wiki")).toBeInTheDocument();
});

it("says on the row that failed that it was not added (WK-195)", async () => {
  api.approveLoreEntry.mockRejectedValue(Object.assign(new Error("down"), { status: 500 }));
  renderIt();
  const row = (await screen.findByText("Hollow Tom")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Add it" }));
  expect(await within(row).findByText("Wayside Table couldn’t add it. The suggestion is still here. Try again.")).toBeInTheDocument();
  expect(screen.getByText("Hollow Tom")).toBeInTheDocument();
});

it("asks before discarding, then it is gone (D12)", async () => {
  api.deleteLoreEntry.mockResolvedValue(null);
  renderIt();
  const row = (await screen.findByText("Hollow Tom")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Discard" }));
  expect(screen.getByText("“Hollow Tom” moves to the trash, where you can restore it.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Discard it" }));
  await waitFor(() => expect(api.deleteLoreEntry).toHaveBeenCalledWith("c1", "p-1"));
  await waitFor(() => expect(screen.queryByText("Hollow Tom")).not.toBeInTheDocument());
});

it("discards a player's suggestion through its draft", async () => {
  api.discardLoreDraft.mockResolvedValue(null);
  renderIt();
  const row = (await screen.findByText("Priya suggests")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Discard" }));
  await userEvent.click(screen.getByRole("button", { name: "Discard it" }));
  await waitFor(() => expect(api.discardLoreDraft).toHaveBeenCalledWith("c1", "e-kettle", "sg-1"));
});

it("edits one first, sending the text it was given (WK-193)", async () => {
  api.updateLoreEntry.mockImplementation(async (_c, _id, body) => ({ ...NEW_PAGE, ...body }));
  renderIt();
  const row = (await screen.findByText("Hollow Tom")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Edit first" }));
  const name = within(row).getByLabelText(/^Name/);
  await userEvent.clear(name);
  await userEvent.type(name, "Tom Hollow");
  await userEvent.click(within(row).getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(api.updateLoreEntry).toHaveBeenCalledWith("c1", "p-1", expect.objectContaining({ title: "Tom Hollow", text: "The ferry’s cook." })),
  );
  expect(await screen.findByText("Tom Hollow")).toBeInTheDocument();
});

it("says so when the edits were not saved", async () => {
  api.updateLoreEntry.mockRejectedValue(Object.assign(new Error("down"), { status: 500 }));
  renderIt();
  const row = (await screen.findByText("Hollow Tom")).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Edit first" }));
  await userEvent.click(within(row).getByRole("button", { name: "Save" }));
  expect(await within(row).findByText("Wayside Table couldn’t save your changes. Try again.")).toBeInTheDocument();
});

it("adds a relationship", async () => {
  api.approveRelationship.mockResolvedValue({});
  renderIt();
  const row = (await screen.findByText(/the other way: has reporting to him/)).closest("li");
  await userEvent.click(within(row).getByRole("button", { name: "Add it" }));
  await waitFor(() => expect(api.approveRelationship).toHaveBeenCalledWith("c1", "r-1"));
  await waitFor(() => expect(screen.queryByText("Relationships · 1")).not.toBeInTheDocument());
});

it("says nothing is waiting (WK-186)", async () => {
  api.fetchLoreProposals.mockResolvedValue([]);
  api.fetchLoreSuggestions.mockResolvedValue([]);
  api.fetchRelationshipProposals.mockResolvedValue([]);
  renderIt();
  expect(await screen.findByText(/Nothing suggested\./)).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 1, name: "Suggested wiki updates · 0" })).toBeInTheDocument();
});

it("says the suggestions did not load, and tries again (WK-180)", async () => {
  api.fetchLoreProposals.mockRejectedValueOnce(new Error("down"));
  renderIt();
  expect(await screen.findByText("The suggestions didn’t load")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Hollow Tom")).toBeInTheDocument();
});

describe("stageOf", () => {
  it.each([
    [{ status: "confirmed", has_summary: false }, "Not yet: it hasn’t been played"],
    [{ status: "completed", summary: "x", lore_generation_status: "extracting" }, "Being read"],
    [{ status: "completed", summary: "x", lore_generation_status: "failed" }, "It didn’t finish"],
    [{ status: "completed", summary: "x", lore_generation_status: "ready", wiki_suggestion_count: 0 }, "All reviewed"],
    [{ status: "completed", summary: "x", lore_generation_status: null }, "Not looked for yet"],
  ])("%o reads %s", (session, text) => {
    expect(stageOf(session).text).toBe(text);
  });
});

it("says so when the reader's role could not be read, and tries again (#1722)", async () => {
  api.fetchCampaigns.mockReset();
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  renderIt();
  expect(await screen.findByText("The suggestions didn’t load")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Hollow Tom")).toBeInTheDocument();
});

it("says when a player's change carries facts or timeline events (#1717)", async () => {
  api.fetchLoreSuggestions.mockResolvedValue([
    PRIYAS,
    {
      ...PRIYAS,
      id: "sg-2",
      suggested_by: { user_id: "u-marcus", name: "Marcus" },
      current_sidebar_fields: [{ id: "f1", label: "Size", value: "Town" }],
      current_timeline_events: [{ id: "t1", title: "The flood" }],
    },
  ]);
  renderIt();
  const marcus = (await screen.findByText("Marcus suggests")).closest("li");
  expect(marcus).toHaveTextContent("It includes changes to the facts and timeline.");
  expect(screen.getByText("Priya suggests").closest("li")).not.toHaveTextContent("It includes");
});
