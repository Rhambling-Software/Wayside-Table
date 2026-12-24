/**
 * Quests — the wiki's quest log (WIKI-13, lane 8 PR P5, #734).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Quests from "./Quests.jsx";

const api = vi.hoisted(() => ({
  fetchQuestPages: vi.fn(),
  createQuestPage: vi.fn(),
  updateQuestDetails: vi.fn(),
  deleteLoreEntry: vi.fn(),
  fetchSessions: vi.fn(),
  navigate: vi.fn(),
}));
const who = vi.hoisted(() => ({ gm: true }));

vi.mock("../../api/planning.js", () => ({
  fetchQuestPages: api.fetchQuestPages,
  createQuestPage: api.createQuestPage,
  updateQuestDetails: api.updateQuestDetails,
}));
vi.mock("../../api/sessions.js", () => ({ fetchSessions: api.fetchSessions }));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), deleteLoreEntry: api.deleteLoreEntry }));
vi.mock("../../hooks/useCampaignRole.js", () => ({ useIsGm: () => ({ gm: who.gm, known: true }) }));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c-1" }), useNavigate: () => api.navigate };
});

const QUESTS = [
  { id: "q-r", title: "The ferrymen's rumour", status: "rumored", player_summary: "Something under the ford.", introduced_session_id: null, resolved_session_id: null },
  { id: "q-a", title: "The Tidewatch Ledger", status: "active", player_summary: "Find the second ledger.", introduced_session_id: "s-13", resolved_session_id: null },
  { id: "q-f", title: "The Rigged Scale", status: "failed", audience_kind: "gm", player_summary: null, introduced_session_id: null, resolved_session_id: null },
];

function renderPage() {
  return render(
    <MemoryRouter>
      <Quests />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  who.gm = true;
  api.fetchSessions.mockResolvedValue([{ id: "s-13", number: 13, title: "The Drowned Road" }]);
});

it("opens with the rumours waiting for the GM, then each status", async () => {
  api.fetchQuestPages.mockResolvedValue(QUESTS);
  renderPage();
  const rumours = await screen.findByRole("heading", { name: "Rumors waiting for the GM · 1" });
  expect(within(rumours.closest("section")).getByRole("link", { name: "The ferrymen's rumour" })).toBeInTheDocument();
  const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
  expect(headings).toEqual(["Rumors waiting for the GM · 1", "Active · 1", "Failed · 1"]);
  expect(screen.getByRole("link", { name: "The Tidewatch Ledger" })).toHaveAttribute("href", "/campaigns/c-1/wiki/q-a");
  await waitFor(() => expect(screen.getByText("Started: Session 13")).toBeInTheDocument());
  // A failed quest is struck through, and says so in words too (PR-074).
  expect(screen.getByRole("link", { name: "The Rigged Scale" }).closest("li")).toHaveClass("qrow--failed");
  expect(screen.getByText("Failed", { selector: ".chip" })).toBeInTheDocument();
  expect(screen.getByText("GMs only")).toBeInTheDocument();
});

it("shows a player a rumour among the rest, not as the GM's queue", async () => {
  who.gm = false;
  api.fetchQuestPages.mockResolvedValue(QUESTS);
  renderPage();
  expect(await screen.findByRole("heading", { name: "Active · 1" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: /waiting for the GM/ })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Rumors · 1" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "+ A new quest" })).not.toBeInTheDocument();
});

it("says No quests yet, with A new quest for the GM (CA-156)", async () => {
  api.fetchQuestPages.mockResolvedValue([]);
  renderPage();
  expect(await screen.findByText(/No quests yet/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "+ A new quest" })).toBeInTheDocument();
});

it("says the log did not load, rather than showing nothing (PR-080)", async () => {
  api.fetchQuestPages.mockRejectedValue(new Error("no"));
  renderPage();
  expect(await screen.findByText("The quest log didn’t load")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
});

it("makes a new quest as a page, and opens its editor (PR-079)", async () => {
  api.fetchQuestPages.mockResolvedValue(QUESTS);
  api.createQuestPage.mockResolvedValue({ id: "q-new" });
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: "+ A new quest" }));
  const dialog = await screen.findByRole("dialog", { name: "A new quest" });
  await userEvent.type(within(dialog).getByLabelText(/Title/), "Find the camp's owner");
  await userEvent.selectOptions(within(dialog).getByLabelText("Who sees the quest"), "The whole table");
  await userEvent.click(within(dialog).getByRole("button", { name: "Make it" }));
  await waitFor(() =>
    expect(api.createQuestPage).toHaveBeenCalledWith("c-1", { title: "Find the camp's owner", audience_kind: "table" }),
  );
  expect(api.navigate).toHaveBeenCalledWith("/campaigns/c-1/wiki/q-new/edit");
});

it("a GM confirms a rumour as a quest (IS-155)", async () => {
  api.fetchQuestPages.mockResolvedValue(QUESTS);
  api.updateQuestDetails.mockResolvedValue({});
  renderPage();
  const rumours = await screen.findByRole("heading", { name: "Rumors waiting for the GM · 1" });
  await userEvent.click(within(rumours.closest("section")).getByRole("button", { name: "Confirm as quest" }));
  await waitFor(() => expect(api.updateQuestDetails).toHaveBeenCalledWith("c-1", "q-r", { status: "active" }));
});

it("Not canon asks first, then deletes the rumour's page", async () => {
  api.fetchQuestPages.mockResolvedValue(QUESTS);
  api.deleteLoreEntry.mockResolvedValue(undefined);
  renderPage();
  const rumours = await screen.findByRole("heading", { name: "Rumors waiting for the GM · 1" });
  await userEvent.click(within(rumours.closest("section")).getByRole("button", { name: "Not canon" }));
  const ask = await screen.findByRole("dialog", { name: "The ferrymen's rumour isn’t canon?" });
  expect(api.deleteLoreEntry).not.toHaveBeenCalled();
  await userEvent.click(within(ask).getByRole("button", { name: "Not canon" }));
  await waitFor(() => expect(api.deleteLoreEntry).toHaveBeenCalledWith("c-1", "q-r"));
});

describe("where the keyboard goes once a rumour is dealt with (#1723)", () => {
  const SECOND = { ...QUESTS[0], id: "q-r2", title: "Lights on the marsh" };
  const row = async (title) => within((await screen.findByRole("link", { name: title })).closest("li"));

  it("to the next rumour, with the log kept meanwhile", async () => {
    let answer;
    api.updateQuestDetails.mockResolvedValue({});
    api.fetchQuestPages.mockResolvedValueOnce([QUESTS[0], SECOND]).mockReturnValueOnce(new Promise((ok) => (answer = ok)));
    renderPage();
    await userEvent.click((await row("The ferrymen's rumour")).getByRole("button", { name: "Confirm as quest" }));
    await waitFor(() => expect(api.fetchQuestPages).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("link", { name: "Lights on the marsh" })).toBeInTheDocument();

    answer([{ ...QUESTS[0], status: "active" }, SECOND]);
    const next = await row("Lights on the marsh");
    await waitFor(() => expect(next.getByRole("button", { name: "Confirm as quest" })).toHaveFocus());
  });

  it("to A new quest after the last one", async () => {
    api.deleteLoreEntry.mockResolvedValue(undefined);
    api.fetchQuestPages.mockResolvedValueOnce(QUESTS).mockResolvedValue(QUESTS.slice(1));
    renderPage();
    await userEvent.click((await row("The ferrymen's rumour")).getByRole("button", { name: "Not canon" }));
    const ask = await screen.findByRole("dialog", { name: "The ferrymen's rumour isn’t canon?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Not canon" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "The ferrymen's rumour" })).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: "+ A new quest" })).toHaveFocus());
  });

  it("and a log that can’t be read again is said above the one it has", async () => {
    api.updateQuestDetails.mockResolvedValue({});
    api.fetchQuestPages.mockResolvedValueOnce(QUESTS).mockRejectedValue(new Error("no"));
    renderPage();
    await userEvent.click((await row("The ferrymen's rumour")).getByRole("button", { name: "Confirm as quest" }));
    expect(await screen.findByText("The quest log didn’t load")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "The Tidewatch Ledger" })).toBeInTheDocument();
  });
});
