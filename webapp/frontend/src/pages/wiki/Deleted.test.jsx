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

describe("putting pages back one after another (#1723)", () => {
  const page = (n, title) => ({ id: `entry-${n}`, title, entry_type: "settlement", deleted_at: "2026-09-01T00:00:00Z", purge_at: "2026-10-15T00:00:00Z" });
  const MILL = page(1, "The old mill");
  const FORD = page(2, "The ford");
  const show = () =>
    render(
      <MemoryRouter>
        <Deleted />
      </MemoryRouter>,
    );
  const back = () => screen.getByRole("button", { name: "Put it back" });

  it("keeps the list while it is read again, and moves the keyboard to the next page, then to the line that says there are none", async () => {
    let answer;
    api.undeleteLoreEntry.mockResolvedValue({});
    api.fetchLoreTrash
      .mockResolvedValueOnce([MILL, FORD])
      .mockReturnValueOnce(new Promise((ok) => (answer = ok)))
      .mockResolvedValueOnce([]);
    show();
    await screen.findByText("The old mill");
    await userEvent.click(screen.getAllByRole("button", { name: "Put it back" })[0]);
    await waitFor(() => expect(api.fetchLoreTrash).toHaveBeenCalledTimes(2));
    expect(screen.getByText("The ford")).toBeInTheDocument();
    expect(screen.queryByText("Loading…")).toBeNull();

    answer([FORD]);
    await waitFor(() => expect(screen.queryByText("The old mill")).toBeNull());
    await waitFor(() => expect(back()).toHaveFocus());

    await userEvent.click(back());
    expect(await screen.findByText("Nothing is waiting to be purged.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Nothing is waiting to be purged.")).toHaveFocus());
  });

  it("says the list couldn’t be read again above the rest of it, without the page just put back", async () => {
    api.undeleteLoreEntry.mockResolvedValue({});
    api.fetchLoreTrash.mockResolvedValueOnce([MILL, FORD]).mockRejectedValueOnce(new Error("no"));
    show();
    await screen.findByText("The old mill");
    await userEvent.click(screen.getAllByRole("button", { name: "Put it back" })[0]);
    expect(await screen.findByText("Wayside Table couldn’t load deleted articles")).toBeInTheDocument();
    expect(screen.getByText("The ford")).toBeInTheDocument();
    expect(screen.queryByText("The old mill")).toBeNull();
  });
});
