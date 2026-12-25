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

describe("the list while it is read again (#1723)", () => {
  const V1 = { id: "v1", title: "Odile Marsh", body: "An older bio.", created_at: "2026-04-01T12:00:00Z" };
  const show = () =>
    render(
      <MemoryRouter>
        <History />
      </MemoryRouter>,
    );

  it("stays, with the keyboard on the button that was pressed", async () => {
    let answer;
    api.restoreLoreVersion.mockResolvedValue({});
    api.fetchLoreVersions.mockResolvedValueOnce([V1]).mockReturnValueOnce(new Promise((ok) => (answer = ok)));
    show();
    await screen.findByText("An older bio.");
    await userEvent.click(screen.getByRole("button", { name: "Put back" }));
    await waitFor(() => expect(api.fetchLoreVersions).toHaveBeenCalledTimes(2));
    expect(screen.getByText("An older bio.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Put back" })).toHaveFocus();

    answer([{ ...V1, id: "v2", body: "The bio before that." }, V1]);
    expect(await screen.findByText("The bio before that.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Put back" })[1]).toHaveFocus();
  });

  it("stays under a line saying it may be old when it can’t be read again", async () => {
    api.restoreLoreVersion.mockResolvedValue({});
    api.fetchLoreVersions.mockResolvedValueOnce([V1]).mockRejectedValueOnce(new Error("no"));
    show();
    await screen.findByText("An older bio.");
    await userEvent.click(screen.getByRole("button", { name: "Put back" }));
    expect(await screen.findByText("Wayside Table couldn’t load history")).toBeInTheDocument();
    expect(screen.getByText("The list below may be out of date.")).toBeInTheDocument();
    expect(screen.getByText("An older bio.")).toBeInTheDocument();
  });
});

it("shows thirty versions, and reads as many again after a restore (#1670)", async () => {
  const many = Array.from({ length: 45 }, (_, i) => ({
    id: `v${i}`, title: "Odile Marsh", body: `Bio number ${i}.`, created_at: "2026-04-01T12:00:00Z",
  }));
  api.restoreLoreVersion.mockResolvedValue({});
  api.fetchLoreVersions.mockImplementation((_c, _e, { limit }) => Promise.resolve(many.slice(0, limit)));
  render(
    <MemoryRouter>
      <History />
    </MemoryRouter>,
  );
  expect(await screen.findByText("Bio number 29.")).toBeInTheDocument();
  expect(screen.queryByText("Bio number 30.")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(await screen.findByText("Bio number 44.")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("group", { name: "Versions of this page" })).toHaveFocus());

  await userEvent.click(screen.getAllByRole("button", { name: "Put back" })[40]);
  await waitFor(() => expect(api.fetchLoreVersions).toHaveBeenCalledTimes(3));
  expect(api.fetchLoreVersions).toHaveBeenLastCalledWith("campaign-1", "entry-1", { limit: 61 });
  expect(screen.getByText("Bio number 44.")).toBeInTheDocument();
});
