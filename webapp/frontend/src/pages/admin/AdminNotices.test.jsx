/**
 * ADMIN-13 · Content notices — where they write to, the list filtered by the
 * drawing's four words, filing one, and acting on one (API-017 to API-022).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminNotices from "./AdminNotices.jsx";

const noticesApi = vi.hoisted(() => ({
  fetchNoticeContact: vi.fn(),
  saveNoticeContact: vi.fn(),
  fetchNotices: vi.fn(),
  createNotice: vi.fn(),
  updateNotice: vi.fn(),
  actOnNotice: vi.fn(),
}));
vi.mock("../../api/contentNotices.js", () => noticesApi);

const packsApi = vi.hoisted(() => ({ listPacks: vi.fn() }));
vi.mock("../../api/contentPacks.js", () => packsApi);

const authApi = vi.hoisted(() => ({ fetchAdministrators: vi.fn() }));
vi.mock("../../api/auth.js", () => authApi);

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const CONTACT = {
  name: "The Amberwake Accord",
  email: "notices@amberwake.example",
  url: "",
  postal_address: "",
  instructions: "",
  published: true,
  is_set: true,
};

function notice(overrides = {}) {
  return {
    id: "11111111-2222-3333-4444-555555555555",
    reporter_name: "Tidal Press",
    reporter_organisation: null,
    reporter_contact: "rights@tidalpress.example",
    claim: "Fourteen hazards are copied word for word.",
    targets: { pack_ids: [], record_ids: [], text: "Coastal Hazards" },
    received_at: "2026-09-17T00:00:00Z",
    status: "received",
    reviewer_id: null,
    actioned_at: null,
    actions_taken: [],
    notes: null,
    counter_notice: null,
    created_at: "2026-09-17T00:00:00Z",
    updated_at: "2026-09-17T00:00:00Z",
    ...overrides,
  };
}

function renderPage() {
  render(
    <MemoryRouter>
      <AdminNotices />
    </MemoryRouter>,
  );
}

/** Whether closing the tab now would be asked about. */
const asksBeforeLeaving = () => {
  const ev = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(ev);
  return ev.defaultPrevented;
};

beforeEach(() => {
  noticesApi.fetchNoticeContact.mockResolvedValue(CONTACT);
  noticesApi.fetchNotices.mockResolvedValue([]);
  packsApi.listPacks.mockResolvedValue([]);
  authApi.fetchAdministrators.mockResolvedValue([{ id: "admin-1", is_admin: true, effective_display_name: "Dana" }]);
});

afterEach(() => {
  vi.clearAllMocks();
});

it("loads the published contact into the form", async () => {
  renderPage();
  expect(await screen.findByDisplayValue("notices@amberwake.example")).toBeInTheDocument();
});

it("asks before you leave with the contact unsaved, and not after a save (#1820)", async () => {
  noticesApi.saveNoticeContact.mockResolvedValue(CONTACT);
  renderPage();
  await userEvent.type(await screen.findByDisplayValue("The Amberwake Accord"), "!");
  expect(asksBeforeLeaving()).toBe(true);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await screen.findByText("Saved");
  await waitFor(() => expect(asksBeforeLeaving()).toBe(false));
});

it("says no notices have been filed", async () => {
  renderPage();
  expect(await screen.findByText("No notices have been filed.")).toBeInTheDocument();
});

it("lists a notice, maps its status to the drawing's word, and expands its detail", async () => {
  noticesApi.fetchNotices.mockResolvedValue([notice()]);
  const user = userEvent.setup();
  renderPage();

  const row = (await screen.findByText("Tidal Press")).closest("tr");
  expect(within(row).getByText("Open")).toBeInTheDocument();
  // Reachable and named for the keyboard when it scrolls sideways (#367).
  const region = screen.getByRole("region", { name: "Notices" });
  expect(region).toHaveClass("tscroll");
  expect(region).toHaveAttribute("tabindex", "0");

  await user.click(within(row).getByRole("button", { name: /11111111/ }));
  const detail = (await screen.findByText("They say")).closest("dl");
  expect(within(detail).getByText("Fourteen hazards are copied word for word.")).toBeInTheDocument();
});

it("files a new notice", async () => {
  noticesApi.createNotice.mockResolvedValue(notice());
  const user = userEvent.setup();
  renderPage();

  await user.click(await screen.findByRole("button", { name: "Record a notice" }));
  const dialog = await screen.findByRole("dialog", { name: "Record a notice" });
  await user.type(within(dialog).getByLabelText(/^From/), "Tidal Press");
  await user.type(within(dialog).getByLabelText(/How they can be reached/), "rights@tidalpress.example");
  await user.type(within(dialog).getByLabelText(/What they say/), "Copied word for word.");
  await user.click(within(dialog).getByRole("button", { name: "Record it" }));

  await waitFor(() =>
    expect(noticesApi.createNotice).toHaveBeenCalledWith(
      expect.objectContaining({ reporter_name: "Tidal Press", reporter_contact: "rights@tidalpress.example" }),
    ),
  );
});

it("acts on a notice naming a pack, disabling it", async () => {
  noticesApi.fetchNotices.mockResolvedValue([notice({ targets: { pack_ids: ["pack-1"], record_ids: [], text: "" } })]);
  packsApi.listPacks.mockResolvedValue([{ id: "pack-1", name: "Coastal Hazards" }]);
  noticesApi.actOnNotice.mockResolvedValue({ notice: notice(), results: [] });
  const user = userEvent.setup();
  renderPage();

  const row = (await screen.findByText("Tidal Press")).closest("tr");
  await user.click(within(row).getByRole("button", { name: /11111111/ }));
  await user.click(await screen.findByRole("button", { name: "Act on it…" }));

  const dialog = await screen.findByRole("dialog", { name: /Act on/ });
  await user.click(within(dialog).getByRole("button", { name: "Turn it off" }));

  await waitFor(() =>
    expect(noticesApi.actOnNotice).toHaveBeenCalledWith("11111111-2222-3333-4444-555555555555", [
      { op: "disable", pack_id: "pack-1", record_ids: [] },
    ]),
  );
});

it("starts the next notice empty, and says what is missing (#1687)", async () => {
  noticesApi.createNotice.mockResolvedValue(notice());
  const user = userEvent.setup();
  renderPage();
  await user.click(await screen.findByRole("button", { name: /Record a notice/ }));
  const dialog = screen.getByRole("dialog", { name: "Record a notice" });
  await user.click(within(dialog).getByRole("button", { name: "Record it" }));
  expect(noticesApi.createNotice).not.toHaveBeenCalled();
  expect(within(dialog).getByText("Fill in who it is from, how they can be reached, what they say.")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText(/^From/), "Tidal Press");
  await user.type(within(dialog).getByLabelText(/How they can be reached/), "rights@tidalpress.example");
  await user.type(within(dialog).getByLabelText(/What they say/), "Copied.");
  await user.click(within(dialog).getByRole("button", { name: "Record it" }));
  await waitFor(() => expect(noticesApi.createNotice).toHaveBeenCalledTimes(1));
  await user.click(await screen.findByRole("button", { name: /Record a notice/ }));
  expect(within(screen.getByRole("dialog", { name: "Record a notice" })).getByLabelText(/^From/)).toHaveValue("");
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

  it("starts a notice on today's date here, not in Greenwich", async () => {
    vi.useFakeTimers({ now: new Date("2026-03-06T02:30:00Z"), toFake: ["Date"] });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /Record a notice/ }));
    expect(screen.getByLabelText("Received")).toHaveValue("2026-03-05");
  });
});
