/**
 * A quest page's facts and the GM's editor (#925, D242).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import QuestFacts from "./QuestFacts.jsx";

const api = vi.hoisted(() => ({
  fetchQuestDetails: vi.fn(),
  updateQuestDetails: vi.fn(),
  fetchLoreEntries: vi.fn(),
}));
vi.mock("../../api/planning.js", () => ({
  fetchQuestDetails: api.fetchQuestDetails,
  updateQuestDetails: api.updateQuestDetails,
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), fetchLoreEntries: api.fetchLoreEntries }));

const SESSIONS = [{ id: "s-13", number: 13, title: "The Drowned Road" }];
const DETAILS = {
  lore_entry_id: "q-1",
  status: "active",
  main: true,
  giver: { id: "e-quill", title: "Sister Quill" },
  giver_note: "Over the ledger",
  reward: "Passage home",
  started_session_id: "s-13",
  ended_session_id: null,
  objectives: [
    { id: "o-1", text: "Find the missing pages", done_session_id: "s-13", note: null, audience: { kind: "table" } },
    { id: "o-2", text: "The pages are in the bell", done_session_id: null, note: null, audience: { kind: "gm" } },
  ],
};

const renderFacts = (props) =>
  render(
    <MemoryRouter>
      <QuestFacts campaignId="c-1" entryId="q-1" sessions={SESSIONS} {...props} />
    </MemoryRouter>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchQuestDetails.mockResolvedValue(DETAILS);
  api.fetchLoreEntries.mockResolvedValue([{ id: "e-quill", title: "Sister Quill", entry_type: "npc" }]);
});

it("reads status, main, giver, reward, sessions and objectives", async () => {
  renderFacts({ isGm: false });
  const box = await screen.findByRole("region", { name: "The quest" });
  expect(within(box).getByText("Active")).toBeInTheDocument();
  expect(within(box).getByText("A main quest")).toBeInTheDocument();
  expect(within(box).getByRole("link", { name: "Sister Quill" })).toHaveAttribute("href", "/campaigns/c-1/wiki/e-quill");
  expect(within(box).getByText("Passage home")).toBeInTheDocument();
  expect(within(box).getByText("Find the missing pages")).toBeInTheDocument();
  expect(within(box).getByText(/done in Session 13/)).toBeInTheDocument();
  expect(within(box).queryByRole("button", { name: "Edit the quest" })).not.toBeInTheDocument();
});

it("a GM edits the quest: status, and an objective kept for the GMs", async () => {
  api.updateQuestDetails.mockResolvedValue({ ...DETAILS, status: "completed" });
  const onChanged = vi.fn();
  renderFacts({ isGm: true, onChanged });
  await userEvent.click(await screen.findByRole("button", { name: "Edit the quest" }));
  const dialog = await screen.findByRole("dialog", { name: "Edit the quest" });
  await userEvent.selectOptions(within(dialog).getByLabelText("Status"), "completed");
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove objective 1" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Save the quest" }));
  await waitFor(() =>
    expect(api.updateQuestDetails).toHaveBeenCalledWith(
      "c-1",
      "q-1",
      expect.objectContaining({
        status: "completed",
        main: true,
        giver_entry_id: "e-quill",
        objectives: [{ text: "The pages are in the bell", done_session_id: null, audience: { kind: "gm" } }],
      }),
    ),
  );
  expect(onChanged).toHaveBeenCalled();
});

it("says the quest didn't load, and asks again (#1725)", async () => {
  api.fetchQuestDetails.mockRejectedValueOnce(new Error("boom"));
  renderFacts({ isGm: false });
  expect(await screen.findByRole("alert")).toHaveTextContent("didn’t load");
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("region", { name: "The quest" })).toBeInTheDocument();
  expect(screen.queryByRole("alert")).toBeNull();
});
