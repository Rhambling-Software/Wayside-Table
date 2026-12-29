/**
 * Settings → Files (#1181), with the server stubbed: the empty campaign, the
 * list as a grid and as a table, the previews each kind of file gets, files
 * nothing uses, filtering, the viewer, and removing a file with the text that
 * would break shown first.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import CampaignSettingsFiles from "./CampaignSettingsFiles.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchCampaignFiles: vi.fn(),
  fetchCampaignFile: vi.fn(),
  removeCampaignFile: vi.fn(),
  fetchTextPreview: vi.fn(),
}));
vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaign: api.fetchCampaign,
  fetchCampaigns: api.fetchCampaigns,
}));
vi.mock("../api/storedFiles.js", () => ({
  fetchCampaignFiles: api.fetchCampaignFiles,
  fetchCampaignFile: api.fetchCampaignFile,
  removeCampaignFile: api.removeCampaignFile,
  fetchTextPreview: api.fetchTextPreview,
}));

const BASE = "/api/campaigns/c1/stored-files";
const dana = { id: "u1", name: "Dana" };

const file = (over = {}) => ({
  id: "att-1",
  source: "attachment",
  content: "image",
  bytes: 1_250_000,
  added_by: dana,
  added_at: "2026-10-03T09:00:00Z",
  source_url: null,
  fetched_at: null,
  downloaded: false,
  in_use: true,
  reason: null,
  pages: null,
  page: { id: "p1", title: "The Heron Stairs", deleted: false },
  is_handout: false,
  map: null,
  used_on: [{ id: "p1", title: "The Heron Stairs" }],
  preview: { kind: "image", thumbnail_url: `${BASE}/att-1/thumbnail` },
  view_url: `${BASE}/att-1/content`,
  ...over,
});

const TEXT = file({
  id: "att-2",
  content: "text",
  bytes: 800,
  page: { id: "p2", title: "Letter from Odile", deleted: false },
  used_on: [{ id: "p2", title: "Letter from Odile" }],
  preview: { kind: "text", text_url: `${BASE}/att-2/text-preview` },
  view_url: `${BASE}/att-2/content`,
});
const PDF = file({
  id: "att-3",
  content: "pdf",
  bytes: 4_000_000,
  page: { id: "p3", title: "The Charter", deleted: false },
  used_on: [{ id: "p3", title: "The Charter" }],
  preview: { kind: "pdf", pages: 1 },
  view_url: `${BASE}/att-3/content`,
});
const DOWNLOADED = file({
  id: "att-4",
  source_url: "https://example.com/art/wren.png",
  downloaded: true,
  page: { id: "p4", title: "Wren", deleted: false },
  used_on: [{ id: "p4", title: "Wren" }],
  preview: { kind: "image", thumbnail_url: `${BASE}/att-4/thumbnail` },
  view_url: `${BASE}/att-4/content`,
});
const ORPHAN = file({
  id: "att-9",
  bytes: 2_000_000,
  in_use: false,
  reason: "not_in_text",
  used_on: [],
  page: { id: "p5", title: "Old Draft", deleted: false },
  preview: { kind: "image", thumbnail_url: `${BASE}/att-9/thumbnail` },
  view_url: `${BASE}/att-9/content`,
});

const LIST = (over = {}) => ({
  items: [file(), TEXT, PDF, DOWNLOADED],
  orphans: [ORPHAN],
  total_bytes: 9_000_000,
  orphan_bytes: 2_000_000,
  file_count: 5,
  limit_bytes: null,
  who_can_add: "editors",
  ...over,
});

function renderPage({ role = "gm", list = LIST() } = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: role }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", name: "The Amberwake Accord", is_owner: role === "gm" });
  api.fetchCampaignFiles.mockResolvedValue(list);
  api.fetchTextPreview.mockResolvedValue({ lines: ["Dear Dana,", "the roof is fine."] });
  return render(
    <MemoryRouter initialEntries={["/campaigns/c1/settings/files"]}>
      <Routes>
        <Route path="/campaigns/:id/settings/files" element={<CampaignSettingsFiles />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("Settings → Files", () => {
  it("shows how much of the limit is used, and says so from 90%", async () => {
    renderPage({ list: LIST({ total_bytes: 212_000_000, limit_bytes: 1_000_000_000 }) });
    expect(await screen.findByRole("meter", { name: "Storage used, of 1 GB" })).toBeInTheDocument();
    expect(screen.getByText(/of 1 GB stored, in 5 files/)).toBeInTheDocument();
    expect(screen.queryByText(/left for files/)).not.toBeInTheDocument();
  });

  it.each([
    [940_000_000, "This campaign has 60 MB left for files"],
    [1_000_000_000, "This campaign has no room left for files"],
  ])("warns when %i of 1 GB are used", async (total_bytes, title) => {
    renderPage({ list: LIST({ total_bytes, limit_bytes: 1_000_000_000 }) });
    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(screen.getByText("To make room, delete files it doesn’t use.")).toBeInTheDocument();
  });

  it("says nothing has been added yet for a campaign with no files, and offers no controls", async () => {
    renderPage({ list: LIST({ items: [], orphans: [], total_bytes: 0, orphan_bytes: 0, file_count: 0 }) });
    expect(await screen.findByText("Nobody has added a file yet.")).toBeInTheDocument();
    expect(screen.getByText(/0 bytes/)).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Table" })).not.toBeInTheDocument();
  });

  it("says 1 file, not 1 files", async () => {
    renderPage({ list: LIST({ items: [file()], orphans: [], total_bytes: 1_250_000, orphan_bytes: 0, file_count: 1 }) });
    expect(await screen.findByText(/in 1 file$/)).toBeInTheDocument();
  });

  it("shows the total against the files, and the files in use in a grid with each kind's preview", async () => {
    renderPage();
    expect(await screen.findByText("9 MB")).toBeInTheDocument();
    expect(screen.getByText(/in 5 files/)).toBeInTheDocument();
    expect(screen.getByText(/2 MB of it not used anywhere/)).toBeInTheDocument();

    const inUse = screen.getByRole("heading", { name: "In use · 4" }).closest("section");
    // A picture is its thumbnail, named by its page.
    const thumb = within(inUse).getAllByRole("img", { name: "The Heron Stairs" })[0];
    expect(thumb).toHaveAttribute("src", `${BASE}/att-1/thumbnail`);
    // Text shows its first lines.
    expect(await within(inUse).findByText(/Dear Dana,/)).toBeInTheDocument();
    expect(api.fetchTextPreview).toHaveBeenCalledWith(`${BASE}/att-2/text-preview`);
    // A PDF is an icon with its page count, and no thumbnail is asked for.
    expect(within(inUse).getByText("PDF · 1 page")).toBeInTheDocument();
    // The source address is shown to the GM.
    expect(within(inUse).getByText("Downloaded from https://example.com/art/wren.png")).toBeInTheDocument();
    // Who, when and how big.
    expect(within(inUse).getAllByText(/Added by Dana, /).length).toBeGreaterThan(0);
  });

  it("tells files on one page apart by their size and the day they were added", async () => {
    renderPage();
    const apart = (await screen.findByRole("heading", { name: "Not used anywhere · 1" })).closest("section");
    const name = within(apart).getByText(/^Picture on /, { selector: "p" });
    expect(name).toHaveTextContent(/Picture on .+ · \d.*B, .*\d{4}/);
  });

  it("says a map in the trash is why its picture isn't used (#1702)", async () => {
    renderPage({ list: LIST({ orphans: [{ ...ORPHAN, reason: "map_deleted" }] }) });
    expect(await screen.findByText("Its map was deleted")).toBeInTheDocument();
  });

  it("lists files nothing uses apart, with why, so they can be cleared", async () => {
    renderPage();
    const apart = (await screen.findByRole("heading", { name: "Not used anywhere · 1" })).closest("section");
    expect(within(apart).getByText("No page uses it")).toBeInTheDocument();
    expect(within(apart).getByRole("button", { name: /^Remove Picture on Old Draft/ })).toBeInTheDocument();
  });

  it("draws the same list as a table, with sizes, when asked", async () => {
    renderPage();
    await screen.findByText("9 MB");
    await userEvent.click(screen.getByRole("radio", { name: "Table" }));
    const table = screen.getAllByRole("table")[0];
    expect(within(table).getByRole("columnheader", { name: "Size" })).toBeInTheDocument();
    expect(within(table).getAllByText("1.3 MB").length).toBeGreaterThan(0);
    expect(within(table).getByText("https://example.com/art/wren.png")).toBeInTheDocument();
  });

  it("asks the server to filter and sort, and keeps the filters' choices", async () => {
    renderPage();
    await screen.findByText("9 MB");
    await userEvent.click(screen.getByText("Filters"));
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "pdf");
    await waitFor(() =>
      expect(api.fetchCampaignFiles).toHaveBeenLastCalledWith("c1", expect.objectContaining({ content: "pdf" })),
    );
    await userEvent.selectOptions(screen.getByLabelText("Sort"), "largest");
    await waitFor(() =>
      expect(api.fetchCampaignFiles).toHaveBeenLastCalledWith(
        "c1",
        expect.objectContaining({ content: "pdf", sort: "size", order: "desc" }),
      ),
    );
    await userEvent.click(screen.getByRole("checkbox", { name: "Not used anywhere" }));
    await waitFor(() =>
      expect(api.fetchCampaignFiles).toHaveBeenLastCalledWith("c1", expect.objectContaining({ unused: true })),
    );
  });

  it("says no files match, and clears the filters", async () => {
    renderPage();
    await screen.findByText("9 MB");
    api.fetchCampaignFiles.mockResolvedValue(LIST({ items: [], orphans: [] }));
    await userEvent.click(screen.getByText("Filters"));
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "text");
    expect(await screen.findByText(/No files match these filters\./)).toBeInTheDocument();
    api.fetchCampaignFiles.mockResolvedValue(LIST());
    await userEvent.click(screen.getAllByRole("button", { name: "Clear the filters" })[0]);
    await waitFor(() => expect(api.fetchCampaignFiles).toHaveBeenLastCalledWith("c1", expect.not.objectContaining({ content: "pdf" })));
    expect(await screen.findByRole("heading", { name: "In use · 4" })).toBeInTheDocument();
  });

  it("opens a picture in a viewer with zoom, and returns focus to Open when it closes", async () => {
    renderPage();
    const open = await screen.findByRole("button", { name: /^Open Picture on Wren/ });
    await userEvent.click(open);
    const dialog = await screen.findByRole("dialog", { name: /^Picture on Wren/ });
    const big = within(dialog).getByRole("img", { name: "Wren" });
    expect(big).toHaveAttribute("src", `${BASE}/att-4/content`);
    expect(big).toHaveStyle({ width: "100%" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Zoom in" }));
    expect(big).toHaveStyle({ width: "150%" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Fit" }));
    expect(big).toHaveStyle({ width: "100%" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(open).toHaveFocus());
  });

  it("opens a PDF or text file through its authenticated address in a new tab", async () => {
    renderPage();
    const link = await screen.findByRole("link", { name: /^Open PDF on The Charter.* in a new tab/ });
    expect(link).toHaveAttribute("href", `${BASE}/att-3/content`);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
  });

  it("shows the lines of text that would break before a file in use is removed, then removes it on confirm", async () => {
    api.fetchCampaignFile.mockResolvedValue({
      ...file(),
      excerpts: [
        { id: "p1", title: "The Heron Stairs", lines: ["![the stairs](/api/campaigns/c1/files/att-1)"] },
      ],
    });
    api.removeCampaignFile.mockResolvedValue(null);
    renderPage();
    const remove = await screen.findByRole("button", { name: /^Remove Picture on The Heron Stairs/ });
    await userEvent.click(remove);
    const dialog = await screen.findByRole("dialog", { name: /Remove picture on the heron stairs\?/i });
    expect(within(dialog).getByText("A page or discussion uses this file. Removing it breaks the lines below.")).toBeInTheDocument();
    expect(await within(dialog).findByText("![the stairs](/api/campaigns/c1/files/att-1)")).toBeInTheDocument();
    expect(within(dialog).getByRole("list", { name: "Where this file is used" })).toHaveTextContent("The Heron Stairs");
    // Nothing is removed until it is confirmed.
    expect(api.removeCampaignFile).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove file" }));
    await waitFor(() => expect(api.removeCampaignFile).toHaveBeenCalledWith("c1", "att-1", { confirm: true }));
    // The list is read again.
    await waitFor(() => expect(api.fetchCampaignFiles.mock.calls.length).toBeGreaterThan(1));
  });

  it("asks only a plain question before removing a file nothing uses, and reads no excerpts", async () => {
    api.removeCampaignFile.mockResolvedValue(null);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /^Remove Picture on Old Draft/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByText(/Removing it breaks/)).not.toBeInTheDocument();
    expect(api.fetchCampaignFile).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove file" }));
    await waitFor(() => expect(api.removeCampaignFile).toHaveBeenCalledWith("c1", "att-9", { confirm: true }));
  });

  it("keeps the file and says why when the remove failed", async () => {
    api.removeCampaignFile.mockRejectedValue(new Error("The file could not be removed just now."));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /^Remove Picture on Old Draft/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove file" }));
    expect(await within(dialog).findByText("The file could not be removed just now.")).toBeInTheDocument();
  });

  it("cancels a remove without touching the file", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /^Remove Picture on Old Draft/ }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
    expect(api.removeCampaignFile).not.toHaveBeenCalled();
  });

  it("gives a player nothing and reads no files", async () => {
    renderPage({ role: "player" });
    expect(await screen.findByText("Only the GM can open this section.")).toBeInTheDocument();
    expect(api.fetchCampaignFiles).not.toHaveBeenCalled();
  });

  it("offers a way to try again when the files would not load", async () => {
    renderPage();
    await screen.findByText("9 MB");
    api.fetchCampaignFiles.mockRejectedValueOnce(new Error("down"));
    await userEvent.click(screen.getByText("Filters"));
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "pdf");
    // The list on screen stays, and says it may be out of date.
    expect(await screen.findByText("Wayside Table couldn’t refresh the list")).toBeInTheDocument();
  });
});
