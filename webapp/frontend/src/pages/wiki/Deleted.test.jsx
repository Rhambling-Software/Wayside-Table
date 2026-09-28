/**
 * Deleted — trashed pages, when each goes for good, and putting one back
 * (WIKI-18, lane 8 PR P2, #734).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Deleted from "./Deleted.jsx";

const api = vi.hoisted(() => ({
  fetchLoreTrash: vi.fn(),
  undeleteLoreEntry: vi.fn(),
}));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1" }) };
});

beforeEach(() => {
  vi.clearAllMocks();
});

it("lists trashed pages with when each is gone for good, and restores one", async () => {
  api.fetchLoreTrash.mockResolvedValue([
    { id: "entry-1", title: "The old mill", entry_type: "settlement", deleted_at: "2026-09-01T00:00:00Z", purge_at: "2026-10-15T00:00:00Z" },
  ]);
  api.undeleteLoreEntry.mockResolvedValue({});

  render(
    <MemoryRouter>
      <Deleted />
    </MemoryRouter>,
  );

  expect(await screen.findByText("The old mill")).toBeInTheDocument();
  expect(screen.getByText("15 October")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Put it back" }));
  await waitFor(() => expect(api.undeleteLoreEntry).toHaveBeenCalledWith("campaign-1", "entry-1"));
});

it("says so when nothing is waiting to be purged", async () => {
  api.fetchLoreTrash.mockResolvedValue([]);

  render(
    <MemoryRouter>
      <Deleted />
    </MemoryRouter>,
  );

  expect(await screen.findByText("Nothing is waiting to be purged.")).toBeInTheDocument();
});
