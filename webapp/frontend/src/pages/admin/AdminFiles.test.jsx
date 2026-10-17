/**
 * Admin → Files (#1181, Q181 (a)): the list only, with the notice on top.
 * Preview and Open are deliberate buttons; each makes the server record it and
 * the result says so. Nothing is looked inside until one is pressed.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import AdminFiles from "./AdminFiles.jsx";

const api = vi.hoisted(() => ({
  fetchAdminFiles: vi.fn(),
  openAdminFile: vi.fn(),
  fetchTextPreview: vi.fn(),
  fetchAdminCampaigns: vi.fn(),
}));
vi.mock("../../api/storedFiles.js", () => ({
  fetchAdminFiles: api.fetchAdminFiles,
  openAdminFile: api.openAdminFile,
  fetchTextPreview: api.fetchTextPreview,
}));
vi.mock("../../api/admin.js", () => ({ fetchAdminCampaigns: api.fetchAdminCampaigns }));
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const NOTICE = "Opening or previewing another campaign's file is recorded in the audit log.";

const item = (over = {}) => ({
  id: "att-1",
  source: "attachment",
  content: "image",
  bytes: 5_200_000,
  added_by: { id: "u1", name: "Dana" },
  added_at: "2026-10-03T09:00:00Z",
  source_url: null,
  fetched_at: null,
  downloaded: false,
  in_use: true,
  reason: null,
  pages: null,
  campaign: { id: "c1", name: "The Amberwake Accord" },
  ...over,
});

const LIST = (items, over = {}) => ({ items, total: items.length, total_bytes: 12_000_000, notice: NOTICE, ...over });

function renderPage(list = LIST([item()])) {
  api.fetchAdminFiles.mockResolvedValue(list);
  api.fetchAdminCampaigns.mockResolvedValue([
    { id: "c1", name: "The Amberwake Accord" },
    { id: "c2", name: "Blackfen" },
  ]);
  return render(
    <MemoryRouter>
      <AdminFiles />
    </MemoryRouter>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("Admin → Files", () => {
  it("shows the server's notice at the top and the list with sizes, owners and addresses, and no preview", async () => {
    renderPage(
      LIST([
        item(),
        item({ id: "att-2", content: "pdf", bytes: 900, source_url: "https://example.com/a.pdf", downloaded: true, in_use: false, reason: "not_in_text", campaign: { id: "c2", name: "Blackfen" } }),
      ]),
    );
    expect(await screen.findByText(NOTICE)).toBeInTheDocument();
    expect(screen.getByText("12.0 MB")).toBeInTheDocument();
    const table = screen.getByRole("table");
    const rows = within(table).getAllByRole("row");
    // Header and two files, largest first as the server sent them.
    expect(rows).toHaveLength(3);
    expect(within(rows[1]).getByText("The Amberwake Accord")).toBeInTheDocument();
    expect(within(rows[1]).getByText("5.2 MB")).toBeInTheDocument();
    expect(within(rows[1]).getByText(/Dana, 3 Oct 2026/)).toBeInTheDocument();
    expect(within(rows[2]).getByText("900 bytes")).toBeInTheDocument();
    expect(within(rows[2]).getByText("https://example.com/a.pdf")).toBeInTheDocument();
    expect(within(rows[2]).getByText("No page uses it")).toBeInTheDocument();
    // Nothing is drawn from a campaign until a button is pressed.
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(api.openAdminFile).not.toHaveBeenCalled();
    expect(api.fetchTextPreview).not.toHaveBeenCalled();
  });

  it("asks for the biggest first, and for the filters it was given", async () => {
    renderPage();
    await screen.findByRole("table");
    expect(api.fetchAdminFiles).toHaveBeenCalledWith(expect.objectContaining({ sort: "size", order: "desc", limit: 100 }));
    await userEvent.click(screen.getByText("Filters"));
    await userEvent.selectOptions(screen.getByLabelText("Campaign"), "c2");
    await waitFor(() => expect(api.fetchAdminFiles).toHaveBeenLastCalledWith(expect.objectContaining({ campaign_id: "c2" })));
    await userEvent.selectOptions(screen.getByLabelText("Came from"), "downloaded");
    await waitFor(() => expect(api.fetchAdminFiles).toHaveBeenLastCalledWith(expect.objectContaining({ downloaded: "true" })));
    await userEvent.click(screen.getByRole("checkbox", { name: "Not used by any page" }));
    await waitFor(() => expect(api.fetchAdminFiles).toHaveBeenLastCalledWith(expect.objectContaining({ unused: true })));
  });

  it("previews a file as a deliberate act: it calls the server, shows the thumbnail and says it was recorded", async () => {
    api.openAdminFile.mockResolvedValue({
      audited: true,
      notice: NOTICE,
      expires_in: 120,
      mode: "preview",
      content: "image",
      thumbnail_url: "/api/admin/files/opened/tok/thumbnail",
      text_url: null,
      content_url: null,
    });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Preview Picture from The Amberwake Accord" }));
    await waitFor(() => expect(api.openAdminFile).toHaveBeenCalledWith("c1", "att-1", "preview"));
    const result = await screen.findByRole("status");
    expect(result).toHaveTextContent("Previewed. " + NOTICE);
    expect(within(result).getByRole("img", { name: "Preview of Picture from The Amberwake Accord" })).toHaveAttribute(
      "src",
      "/api/admin/files/opened/tok/thumbnail",
    );
    expect(result).toHaveTextContent("Works for 2 minutes.");
  });

  it("opens a picture at full size in the viewer, recorded", async () => {
    api.openAdminFile.mockResolvedValue({
      audited: true,
      notice: NOTICE,
      expires_in: 120,
      mode: "open",
      content: "image",
      thumbnail_url: "/api/admin/files/opened/tok/thumbnail",
      text_url: null,
      content_url: "/api/admin/files/opened/tok",
    });
    renderPage();
    const open = await screen.findByRole("button", { name: "Open Picture from The Amberwake Accord" });
    await userEvent.click(open);
    await waitFor(() => expect(api.openAdminFile).toHaveBeenCalledWith("c1", "att-1", "open"));
    const dialog = await screen.findByRole("dialog", { name: "Picture from The Amberwake Accord" });
    expect(within(dialog).getByRole("img")).toHaveAttribute("src", "/api/admin/files/opened/tok");
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(open).toHaveFocus());
    // The row still says it was recorded.
    expect(screen.getByRole("status")).toHaveTextContent("Opened. " + NOTICE);
  });

  it("opens a PDF as a link to the short-lived address, and a text file shows its lines", async () => {
    api.fetchTextPreview.mockResolvedValue({ lines: ["Dear Dana,"] });
    api.openAdminFile
      .mockResolvedValueOnce({
        notice: NOTICE,
        expires_in: 120,
        mode: "open",
        content: "pdf",
        thumbnail_url: null,
        text_url: null,
        content_url: "/api/admin/files/opened/pdf-token",
      })
      .mockResolvedValueOnce({
        notice: NOTICE,
        expires_in: 120,
        mode: "preview",
        content: "text",
        thumbnail_url: null,
        text_url: "/api/admin/files/opened/txt-token/text-preview",
        content_url: null,
      });
    renderPage(
      LIST([
        item({ id: "att-2", content: "pdf", campaign: { id: "c1", name: "Pdf Camp" } }),
        item({ id: "att-3", content: "text", campaign: { id: "c1", name: "Text Camp" } }),
      ]),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Open PDF from Pdf Camp" }));
    const link = await screen.findByRole("link", { name: "View the file" });
    expect(link).toHaveAttribute("href", "/api/admin/files/opened/pdf-token");
    expect(link).toHaveAttribute("target", "_blank");

    await userEvent.click(screen.getByRole("button", { name: "Preview Text file from Text Camp" }));
    expect(await screen.findByText("Dear Dana,")).toBeInTheDocument();
    expect(api.fetchTextPreview).toHaveBeenCalledWith("/api/admin/files/opened/txt-token/text-preview");
  });

  it("says a PDF has no preview, rather than a blank", async () => {
    api.openAdminFile.mockResolvedValue({
      notice: NOTICE,
      expires_in: 120,
      mode: "preview",
      content: "pdf",
      thumbnail_url: null,
      text_url: null,
      content_url: null,
    });
    renderPage(LIST([item({ content: "pdf" })]));
    await userEvent.click(await screen.findByRole("button", { name: /^Preview PDF/ }));
    expect(await screen.findByText("There is no preview of this file. Open it to see it.")).toBeInTheDocument();
  });

  it("says nothing was recorded when the server could not open it", async () => {
    api.openAdminFile.mockRejectedValue(new Error("The file can't be opened just now. Try again shortly."));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /^Open Picture/ }));
    expect(await screen.findByText("The file can't be opened just now. Try again shortly.")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("has an empty state, and says 1 file, not 1 files", async () => {
    renderPage(LIST([], { total_bytes: 0 }));
    expect(await screen.findByText("No files are stored on this server yet.")).toBeInTheDocument();
  });

  it("counts a single match in the singular", async () => {
    renderPage(LIST([item()]));
    expect(await screen.findByText(/· 1 file$/)).toBeInTheDocument();
  });

  it("shows more when there are more than a page of them", async () => {
    const first = Array.from({ length: 100 }, (_, i) => item({ id: `att-${i}` }));
    api.fetchAdminFiles.mockResolvedValueOnce(LIST(first, { total: 101 }));
    api.fetchAdminCampaigns.mockResolvedValue([]);
    render(
      <MemoryRouter>
        <AdminFiles />
      </MemoryRouter>,
    );
    api.fetchAdminFiles.mockResolvedValueOnce(LIST([item({ id: "att-100" })], { total: 101 }));
    await userEvent.click(await screen.findByRole("button", { name: "Show 1 more" }));
    await waitFor(() => expect(api.fetchAdminFiles).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 100 })));
    await waitFor(() => expect(screen.queryByRole("button", { name: /more$/ })).not.toBeInTheDocument());
  });
});
