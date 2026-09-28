/**
 * History — an article's edit history, per reader, with restore (WIKI-5,
 * lane 8 PR P2, #734).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import History from "./History.jsx";

const api = vi.hoisted(() => ({
  fetchLoreEntry: vi.fn(),
  fetchLoreVersions: vi.fn(),
  restoreLoreVersion: vi.fn(),
}));
const discussionsApi = vi.hoisted(() => ({ fetchTalkCounts: vi.fn(), fetchThreads: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../../api/discussions.js", () => discussionsApi);

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1", entryId: "entry-1" }) };
});

beforeEach(() => {
  vi.clearAllMocks();
  discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
  api.fetchLoreEntry.mockResolvedValue({
    entry: { id: "entry-1", entry_type: "npc", title: "Odile Marsh", viewer_owner_role: null },
  });
});

it("lists versions and restores through the real endpoint, not a plain PATCH", async () => {
  api.fetchLoreVersions.mockResolvedValue([
    { id: "v1", title: "Odile Marsh", body: "An older bio.", created_at: "2026-04-01T12:00:00Z" },
  ]);
  api.restoreLoreVersion.mockResolvedValue({});

  render(
    <MemoryRouter>
      <History />
    </MemoryRouter>,
  );

  expect(await screen.findByText("An older bio.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Put back" }));

  await waitFor(() => expect(api.restoreLoreVersion).toHaveBeenCalledWith("campaign-1", "entry-1", "v1"));
});

it("says when there is no history yet", async () => {
  api.fetchLoreVersions.mockResolvedValue([]);

  render(
    <MemoryRouter>
      <History />
    </MemoryRouter>,
  );

  expect(await screen.findByText("No edit history yet.")).toBeInTheDocument();
});
