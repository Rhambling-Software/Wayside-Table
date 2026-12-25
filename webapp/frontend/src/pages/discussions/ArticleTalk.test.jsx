/**
 * An article's Talk tab (WIKI-4) and the bar it shares with the article
 * (IS-201, T8(a)).
 */

import userEvent from "@testing-library/user-event";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import ArticleTalk from "./ArticleTalk.jsx";
import { ApiError } from "../../api/client.js";
import { CAMPAIGN, row } from "./testData.js";

const api = vi.hoisted(() => ({
  fetchLoreEntry: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchTalkCounts: vi.fn(),
  fetchThreads: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({
  fetchLoreEntry: api.fetchLoreEntry,
  fetchCampaigns: api.fetchCampaigns,
}));
vi.mock("../../api/discussions.js", () => ({
  fetchTalkCounts: api.fetchTalkCounts,
  fetchThreads: api.fetchThreads,
}));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-priya" } }) }));

function renderTalk() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/wiki/l1/talk`]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/talk" element={<ArticleTalk />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
  api.fetchLoreEntry.mockResolvedValue({
    entry: { id: "l1", title: "The Tidewatch Ledger", entry_type: "document" },
    relationships: [],
    sessions: [],
  });
  api.fetchTalkCounts.mockResolvedValue({ discussions_unread: 0, about: { threads: 2, open: 1 }, safety_waiting: null });
  api.fetchThreads.mockResolvedValue({
    threads: [
      row({ id: "t1", title: "Who pressed the wren-and-key into the back board?", about: { kind: "wiki", id: "l1", label: "The Tidewatch Ledger" } }),
      row({ id: "t2", state: "answered", title: "What did the ledger say about the twelfth landing?" }),
    ],
    next_cursor: null,
  });
});
afterEach(() => vi.clearAllMocks());

it("lists the threads about the article, with the open ones counted on Talk", async () => {
  renderTalk();
  expect(await screen.findByRole("heading", { level: 1, name: "The Tidewatch Ledger" })).toBeInTheDocument();
  const bar = screen.getByRole("navigation", { name: "This article" });
  expect(within(bar).getByRole("link", { name: "Read" })).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/wiki/l1`);
  expect(await within(bar).findByRole("link", { name: /Talk\s*1/ })).toHaveAttribute("aria-current", "page");
  // History is the GM's and the primary owner's, as it was on the article.
  expect(within(bar).queryByRole("link", { name: "History" })).not.toBeInTheDocument();
  expect(await screen.findByText("Threads about this article")).toBeInTheDocument();
  expect(api.fetchThreads).toHaveBeenCalledWith(CAMPAIGN, { lore_entry_id: "l1" }, expect.anything());
  // The rows do not repeat what they are all about.
  const first = screen.getByRole("link", { name: "Who pressed the wren-and-key into the back board?" }).closest("li");
  expect(first).not.toHaveTextContent("The Tidewatch Ledger");
  expect(screen.getByRole("link", { name: /Start a thread about this/ })).toHaveAttribute(
    "href",
    `/campaigns/${CAMPAIGN}/discussions/new?article=l1`,
  );
});

it("says nothing has been asked yet", async () => {
  api.fetchThreads.mockResolvedValue({ threads: [], next_cursor: null });
  renderTalk();
  expect(await screen.findByText("Nothing has been asked about this article yet.")).toBeInTheDocument();
});

it("gives the GM a History tab that links to the article's history page", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  renderTalk();
  expect(await screen.findByRole("link", { name: "History" })).toHaveAttribute(
    "href",
    `/campaigns/${CAMPAIGN}/wiki/l1/history`,
  );
});

it("offers to read the article again when it couldn't be read", async () => {
  api.fetchLoreEntry.mockRejectedValueOnce(new Error("down"));
  renderTalk();
  await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { level: 1, name: "The Tidewatch Ledger" })).toBeInTheDocument();
});

it("says so when older threads don't load", async () => {
  const first = await api.fetchThreads();
  api.fetchThreads.mockResolvedValueOnce({ ...first, next_cursor: "c" }).mockRejectedValueOnce(new Error("down"));
  renderTalk();
  await userEvent.click(await screen.findByRole("button", { name: "Show older threads" }));
  expect(await screen.findByText("Wayside Table couldn’t load the older threads. Try again.")).toBeInTheDocument();
});

it("says an article the reader cannot see is not here", async () => {
  api.fetchLoreEntry.mockRejectedValue(new ApiError("Not found", 404));
  renderTalk();
  expect(await screen.findByRole("heading", { level: 1, name: "This article isn’t here" })).toBeInTheDocument();
});
