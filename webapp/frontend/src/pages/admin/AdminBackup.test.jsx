/**
 * ADMIN-7 · Backup — no confirm on "Back up now" (D12/AD-096), the write-only
 * remote, and the last runs table.
 */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminBackup from "./AdminBackup.jsx";

const api = vi.hoisted(() => ({
  fetchBackupConfig: vi.fn(),
  fetchBackupLogs: vi.fn(),
  saveBackupConfig: vi.fn(),
  triggerBackup: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const CONFIG = {
  enabled: false,
  destination_path: "/backups",
  retention_count: 14,
  remote: "",
  credentials_set: false,
  include_audio: false,
  include_media: true,
  rclone_available: true,
};

const LOGS = [
  {
    id: "log-1",
    started_at: "2026-09-20T03:00:00Z",
    completed_at: "2026-09-20T03:02:00Z",
    status: "failed",
    size_bytes: 1200000000,
    destination: "/backups/db.dump",
    remote_destination: "b2:qb-offsite",
    error_message: "The remote refused the upload: 403 quota exceeded.",
  },
];

function renderPage() {
  render(
    <MemoryRouter>
      <AdminBackup />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchBackupConfig.mockResolvedValue(CONFIG);
  api.fetchBackupLogs.mockResolvedValue(LOGS);
  api.saveBackupConfig.mockResolvedValue({ ...CONFIG, enabled: true });
  api.triggerBackup.mockResolvedValue({ detail: "Backup queued." });
});

describe("AdminBackup", () => {
  it("shows the loaded settings and the last runs, the failure in words", async () => {
    renderPage();
    expect(await screen.findByRole("switch", { name: "Back up every night" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(await screen.findByText(/403 quota exceeded/)).toBeVisible();
    // Decimal units, as Admin → Files has them.
    expect(screen.getByText("1.2 GB")).toBeVisible();
    // Reachable and named for the keyboard when it scrolls sideways (#367).
    const region = screen.getByRole("region", { name: "Backups that have run" });
    expect(region).toHaveClass("tscroll");
    expect(region).toHaveAttribute("tabindex", "0");
  });

  it("saves what was changed and says Saved", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("switch", { name: "Back up every night" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    expect(api.saveBackupConfig).toHaveBeenCalledWith(expect.objectContaining({ enabled: true }));
    await user.click(screen.getByRole("switch", { name: "Back up every night" }));
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  // Moved from `pages/Admin.test.jsx`'s "defaults 'Include uploaded media' on,
  // and saves it unchecked" (#795, IS-396, A6; deleted with the legacy page,
  // lane 9 page 4d).
  it("shows the server's reason when it refuses a value", async () => {
    api.saveBackupConfig.mockRejectedValue(
      Object.assign(new Error("Say where the backups go."), { status: 400 }),
    );
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Save" }));
    expect(await screen.findByText("Say where the backups go.")).toBeVisible();
  });

  it("defaults Include uploaded media on, and saves it off when unticked", async () => {
    const user = userEvent.setup();
    renderPage();

    const media = await screen.findByRole("switch", { name: "Include uploaded media" });
    expect(media).toHaveAttribute("aria-checked", "true");

    await user.click(media);
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.saveBackupConfig).toHaveBeenCalledWith(expect.objectContaining({ include_media: false })));
  });

  it("runs a backup now with no confirmation dialog", async () => {
    const confirmSpy = vi.spyOn(window, "confirm");
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Back up now" }));

    expect(confirmSpy).not.toHaveBeenCalled();
    await waitFor(() => expect(api.triggerBackup).toHaveBeenCalled());
    // The logs are re-read once it is queued, so the running row can appear —
    // once from `handleRunNow`'s own `logs.retry()`, and however many more
    // times `usePoll` ticks while the mocked log stays "pending" (it starts
    // with an immediate tick of its own, not just the interval).
    await waitFor(() => expect(api.fetchBackupLogs.mock.calls.length).toBeGreaterThanOrEqual(2));
  });

  // #1678: `parseInt("") || 1` kept one backup and removed the rest.
  it.each(["", "0", "-3"])("refuses %j as how many to keep, and saves nothing", async (typed) => {
    const user = userEvent.setup();
    renderPage();
    const keep = await screen.findByLabelText("Keep the last");
    await user.clear(keep);
    if (typed) await user.type(keep, typed);
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Type a whole number, 1 or more.")).toBeVisible();
    expect(keep).toBeInvalid();
    expect(api.saveBackupConfig).not.toHaveBeenCalled();

    await user.clear(keep);
    await user.type(keep, "9");
    expect(screen.queryByText("Type a whole number, 1 or more.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.saveBackupConfig).toHaveBeenCalledWith(expect.objectContaining({ retention_count: 9 })),
    );
  });
});

describe("failures and races (#1681, #1682)", () => {
  it("keeps the last runs on screen when they can’t be read again", async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByRole("region", { name: "Backups that have run" });
    api.fetchBackupLogs.mockRejectedValue(new Error("down"));
    await user.click(screen.getByRole("button", { name: "Back up now" }));

    expect(await screen.findByText("Wayside Table couldn’t load the last runs")).toBeVisible();
    expect(screen.getByRole("region", { name: "Backups that have run" })).toBeVisible();
  });

  it("keeps a place typed while the save was on its way", async () => {
    let finish;
    api.saveBackupConfig.mockImplementation(
      (body) =>
        new Promise((resolve) => {
          finish = () => resolve({ ...CONFIG, ...body });
        }),
    );
    const user = userEvent.setup();
    renderPage();

    const place = await screen.findByLabelText("And somewhere else");
    fireEvent.change(place, { target: { value: "nas:one" } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(finish).toBeTruthy());
    fireEvent.change(place, { target: { value: "nas:two" } });
    await act(async () => finish());

    expect(screen.getByLabelText("And somewhere else")).toHaveValue("nas:two");
  });
});

// #1685: a backup destination that never reached the server would stop the
// off-site copies without a word.
it("sends every setting as it was filled in", async () => {
  const user = userEvent.setup();
  renderPage();
  const fill = async (label, text) => {
    const box = await screen.findByLabelText(label);
    await user.clear(box);
    await user.type(box, text);
  };
  await user.click(await screen.findByRole("switch", { name: "Back up every night" }));
  await fill("On this machine, in", "/backups/nightly");
  await fill("Keep the last", "9");
  await fill("And somewhere else", "b2:qb-offsite");
  await user.click(screen.getByRole("switch", { name: "Include the recordings" }));
  await user.click(screen.getByRole("switch", { name: "Include uploaded media" }));
  await user.click(screen.getByRole("button", { name: "Save" }));

  await waitFor(() =>
    expect(api.saveBackupConfig).toHaveBeenCalledWith({
      enabled: true,
      destination_path: "/backups/nightly",
      retention_count: 9,
      remote: "b2:qb-offsite",
      include_audio: true,
      include_media: false,
    }),
  );
});
