/** What a deleted page leaves in its place: the banner with the way back. */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import userEvent from "@testing-library/user-event";
import { ArticleMore, DeletedBanner } from "./ArticleMore.jsx";

const api = vi.hoisted(() => ({ fetchLoreEntries: vi.fn(), startLoreMerge: vi.fn(), deleteLoreEntry: vi.fn() }));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const banner = (
  <MemoryRouter>
    <input aria-label="Elsewhere" />
    <DeletedBanner campaignId="c1" entry={{ id: "e1", title: "The old mill" }} onUndo={() => {}} />
  </MemoryRouter>
);
const frames = () => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(ok))));

it("puts the keyboard on Undo, since the menu that was open has gone (#1723)", async () => {
  render(banner);
  await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus());
});

it("leaves someone who is already somewhere else where they are", async () => {
  render(banner);
  screen.getByRole("textbox", { name: "Elsewhere" }).focus();
  await frames();
  expect(screen.getByRole("textbox", { name: "Elsewhere" })).toHaveFocus();
});

it("says so when Undo doesn't get through, and lets it be tried again (#1725)", async () => {
  const onUndo = vi.fn().mockRejectedValue(new Error("boom"));
  render(
    <MemoryRouter>
      <DeletedBanner campaignId="c1" entry={{ id: "e1", title: "The old mill" }} onUndo={onUndo} />
    </MemoryRouter>,
  );
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("It is still in Deleted articles.");
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(onUndo).toHaveBeenCalledTimes(2);
});

describe("the More menu (#1725)", () => {
  const onDeleted = vi.fn();
  const navigate = vi.fn();
  const open = async (item) => {
    render(
      <MemoryRouter>
        <ArticleMore campaignId="c1" entry={{ id: "e1", title: "Salt Road", entry_type: "geography" }} sessions={[]} currentDraft={null} onDeleted={onDeleted} navigate={navigate} />
      </MemoryRouter>,
    );
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: item }));
  };
  beforeEach(() => vi.clearAllMocks());

  it("merges only a page named in full, never the nearest one", async () => {
    api.fetchLoreEntries.mockResolvedValue([{ id: "e1", title: "Salt Road" }, { id: "e2", title: "Saltmarsh" }]);
    await open("Merge a page into this one…");
    const name = screen.getByRole("textbox", { name: /Which page/ });
    await userEvent.type(name, "Salt");
    await userEvent.click(screen.getByRole("button", { name: "Merge them" }));
    expect(await screen.findByText(/No other page is called “Salt”\. The nearest: “Saltmarsh”/)).toBeInTheDocument();
    expect(api.startLoreMerge).not.toHaveBeenCalled();

    await userEvent.type(name, "MARSH");
    await userEvent.click(screen.getByRole("button", { name: "Merge them" }));
    await waitFor(() => expect(api.startLoreMerge).toHaveBeenCalledWith("c1", "e1", "e2"));
  });

  it("says on the page why a delete didn't happen, and can be asked again", async () => {
    api.deleteLoreEntry.mockRejectedValueOnce(Object.assign(new Error("Only a GM can delete a page."), { status: 403 }));
    await open("Delete");
    expect(await screen.findByRole("alert")).toHaveTextContent("Only a GM can delete a page.");
    expect(onDeleted).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
