/**
 * ADMIN-10 · Audit log — name filters (AD-134), categories, and a row's
 * detail as labelled lines with the stored record one click further
 * (AD-140).
 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminAudit from "./AdminAudit.jsx";

const api = vi.hoisted(() => ({ fetchAuditLog: vi.fn() }));
vi.mock("../../api/sessions.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const ENTRY = (over = {}) => ({
  id: "e1",
  created_at: "2026-09-25T09:14:00Z",
  actor_id: "u1",
  actor_name: "Dana",
  event: "admin.member_search_scope.updated",
  description: "Member search scope set to 'everyone'",
  context: { scope: "everyone" },
  campaign_id: null,
  campaign_name: null,
  target_type: null,
  target_id: null,
  target_label: null,
  ...over,
});

function renderPage() {
  render(
    <MemoryRouter>
      <AdminAudit />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchAuditLog.mockResolvedValue({ entries: [ENTRY()], total: 1 });
});

describe("AdminAudit", () => {
  it("shows the log, the short label and the server's own description", async () => {
    renderPage();
    expect(await screen.findByText("Setting changed")).toBeVisible();
    expect(screen.getByText("Member search scope set to 'everyone'")).toBeVisible();
    expect(screen.getByText("1–1 of 1")).toBeVisible();
  });

  it("scrolls inside a named, keyboard-reachable region, on a table with a width of its own (#872)", async () => {
    renderPage();
    const region = await screen.findByRole("region", { name: "The audit log" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toHaveClass("tscroll");
    expect(region.querySelector("table")).toHaveClass("atbl--audit");
  });

  it("expands a row into labelled lines, then the record as stored", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Setting changed");

    await user.click(screen.getByRole("button", { name: /^Details for Setting changed, /, expanded: false }));
    expect(screen.getByText("Scope")).toBeVisible();
    expect(screen.getByText("everyone")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "The record as stored" }));
    expect(screen.getByText(/"scope": "everyone"/)).toBeVisible();
  });

  it("re-asks with the typed filters, back on page one", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Setting changed");
    api.fetchAuditLog.mockResolvedValue({ entries: [], total: 0 });

    await user.selectOptions(screen.getByLabelText("What happened"), "Settings");
    await user.type(screen.getByLabelText("Who"), "Dana");
    await user.click(screen.getByRole("button", { name: "Show these" }));

    await waitFor(() =>
      expect(api.fetchAuditLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ category: "settings", actor: "Dana", offset: 0, limit: 50 }),
      ),
    );
    expect(await screen.findByText("Nothing matches these filters.")).toBeVisible();
  });

  it("pages with Earlier and Later", async () => {
    api.fetchAuditLog.mockResolvedValue({ entries: [ENTRY()], total: 120 });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Setting changed");

    const later = screen.getByRole("button", { name: "Later" });
    expect(later).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Earlier" }));
    await waitFor(() =>
      expect(api.fetchAuditLog).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 50 })),
    );
  });
});

describe("a day is the reader's own (#1687)", () => {
  const zone = process.env.TZ;
  beforeEach(() => {
    process.env.TZ = "America/Chicago";
  });
  afterEach(() => {
    vi.useRealTimers();
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  });

  it("asks for the days from their first to their last moment here", async () => {
    renderPage();
    fireEvent.change(await screen.findByLabelText("From"), { target: { value: "2026-03-05" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-03-05" } });
    await userEvent.click(screen.getByRole("button", { name: "Show these" }));
    await waitFor(() =>
      expect(JSON.stringify(api.fetchAuditLog.mock.calls.at(-1))).toContain("2026-03-05T06:00:00.000Z"),
    );
    expect(JSON.stringify(api.fetchAuditLog.mock.calls.at(-1))).toContain("2026-03-06T05:59:59.999Z");
  });
});
