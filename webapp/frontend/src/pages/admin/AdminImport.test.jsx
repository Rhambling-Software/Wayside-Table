/**
 * ADMIN-9 · Import a campaign — the same field and success shape as Home's
 * import (D46), with Admin's own "Open its Members" (AD-130), and under it
 * the largest file an import takes (IS-486, #991 part 2).
 */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { ApiError } from "../../api/client.js";
import AdminImport from "./AdminImport.jsx";

const api = vi.hoisted(() => ({
  importCampaign: vi.fn(),
  fetchImportJob: vi.fn(),
  fetchLatestImportJob: vi.fn(),
  fetchImportLimit: vi.fn(),
  saveImportLimit: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({
  importCampaign: api.importCampaign,
  fetchImportJob: api.fetchImportJob,
  fetchLatestImportJob: api.fetchLatestImportJob,
}));
vi.mock("../../api/admin.js", () => ({
  fetchImportLimit: api.fetchImportLimit,
  saveImportLimit: api.saveImportLimit,
}));
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true, effective_display_name: "Dana" } }),
}));

const LIMIT = { mb: 1024, min_mb: 100, max_mb: 4096, default_mb: 1024 };

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchImportLimit.mockResolvedValue(LIMIT);
  api.fetchLatestImportJob.mockResolvedValue(null);
  localStorage.clear();
});

/** The import's job as the server answers it (#1054). */
const importJob = (status, more = {}) => ({
  id: "job-1",
  status,
  created_at: "2026-10-05T10:00:00Z",
  result: null,
  status_code: null,
  detail: null,
  ...more,
});

function renderPage() {
  render(
    <MemoryRouter>
      <AdminImport />
    </MemoryRouter>,
  );
}

const file = new File(["zip"], "the-salt-crown.zip", { type: "application/zip" });

describe("AdminImport", () => {
  it("will not submit before a file is chosen", () => {
    renderPage();
    expect(screen.getByRole("button", { name: "Import it" })).toHaveAttribute("aria-disabled", "true");
  });

  it("imports the chosen file and offers its Members, not the campaign itself", async () => {
    api.importCampaign.mockResolvedValue(
      importJob("done", {
        result: { id: "camp-1", name: "The Salt Crown", unlinked_member_count: 3 },
      }),
    );
    const user = userEvent.setup();
    renderPage();

    await user.upload(screen.getByLabelText("The export file"), file);
    await user.click(screen.getByRole("button", { name: "Import it" }));

    await waitFor(() => expect(screen.getByText("Imported “The Salt Crown”")).toBeVisible());
    expect(screen.getByText(/3 members are waiting to be claimed/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Open its Members" })).toHaveAttribute(
      "href",
      "/campaigns/camp-1/members",
    );
    expect(api.importCampaign).toHaveBeenCalledWith(file);
  });

  it("says so, and keeps the field, when the import fails", async () => {
    api.importCampaign.mockRejectedValue(new Error("nope"));
    const user = userEvent.setup();
    renderPage();

    await user.upload(screen.getByLabelText("The export file"), file);
    await user.click(screen.getByRole("button", { name: "Import it" }));

    await waitFor(() => expect(screen.getByText("Wayside Table didn’t import the file")).toBeVisible());
    expect(screen.getByText(/Something went wrong on our side/)).toBeVisible();
    expect(screen.getByLabelText("The export file")).toBeVisible();
  });

  it("says what the server said when the file is over the limit", async () => {
    const detail =
      "This file is larger than the 1,024 MB limit on imports. An administrator can raise it in Admin → Import a campaign.";
    api.importCampaign.mockRejectedValue(new ApiError(detail, 413, { detail }));
    const user = userEvent.setup();
    renderPage();

    await user.upload(screen.getByLabelText("The export file"), file);
    await user.click(screen.getByRole("button", { name: "Import it" }));

    expect(await screen.findByText(detail)).toBeVisible();
    expect(screen.getByText("Wayside Table didn’t import the file")).toBeVisible();
    expect(screen.queryByText(/Something went wrong on our side/)).toBeNull();
    expect(screen.getByLabelText("The export file")).toBeVisible();
  });
});

describe("AdminImport — the file is read after the upload (#1054, IS-492)", () => {
  it("says the file is being read, then offers the new campaign's Members", async () => {
    api.importCampaign.mockResolvedValue(importJob("waiting"));
    api.fetchImportJob
      .mockResolvedValueOnce(importJob("working"))
      .mockResolvedValue(
        importJob("done", {
          result: { id: "camp-1", name: "The Salt Crown", unlinked_member_count: 3 },
        }),
      );
    const user = userEvent.setup();
    renderPage();
    await user.upload(screen.getByLabelText("The export file"), file);
    await user.click(screen.getByRole("button", { name: "Import it" }));

    expect(await screen.findByText(/The file is in, and waiting to be read\./)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Import it" })).toBeNull();
    expect(await screen.findByText(/Reading the file\./, {}, { timeout: 4000 })).toBeVisible();
    expect(
      await screen.findByText("Imported “The Salt Crown”", {}, { timeout: 4000 }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Open its Members" })).toBeVisible();
  });

  it("says what the worker said when it refused the file", async () => {
    const detail = "The server stopped while it was reading this file. Nothing was imported.";
    api.importCampaign.mockResolvedValue(importJob("waiting"));
    api.fetchImportJob.mockResolvedValue(importJob("failed", { status_code: 500, detail }));
    const user = userEvent.setup();
    renderPage();
    await user.upload(screen.getByLabelText("The export file"), file);
    await user.click(screen.getByRole("button", { name: "Import it" }));

    expect(await screen.findByText(detail, {}, { timeout: 4000 })).toBeVisible();
    expect(screen.getByText("Wayside Table didn’t import the file")).toBeVisible();
    expect(screen.getByLabelText("The export file")).toBeVisible();
  });

  it("finds an import that was left under way", async () => {
    api.fetchLatestImportJob.mockResolvedValue(importJob("waiting"));
    api.fetchImportJob.mockResolvedValue(importJob("waiting"));
    renderPage();
    expect(await screen.findByText(/The file is in, and waiting to be read\./)).toBeVisible();
    expect(screen.queryByLabelText("The export file")).toBeNull();
  });
});

describe("AdminImport — the largest import (IS-486)", () => {
  it("shows the limit the server holds, and the range it may take", async () => {
    renderPage();
    const field = await screen.findByLabelText("Largest import");
    expect(field).toHaveValue(1024);
    expect(field).toHaveAttribute("min", "100");
    expect(field).toHaveAttribute("max", "4096");
    expect(field).toHaveAccessibleDescription(
      "In megabytes, from 100 to 4,096. A bigger export file is refused, here and on Home’s import. Now 1,024 MB (1 GB).",
    );
  });

  it("saves a new limit and says what an import now takes", async () => {
    api.saveImportLimit.mockResolvedValue({ ...LIMIT, mb: 2048 });
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Largest import");
    await user.clear(field);
    await user.type(field, "2048");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Saved")).toBeVisible();
    expect(api.saveImportLimit).toHaveBeenCalledWith(2048);
    expect(screen.getByText("An import now takes a file of up to 2,048 MB (2 GB).")).toBeVisible();
    expect(field).toHaveAccessibleDescription(/Now 2,048 MB \(2 GB\)\.$/);
    await user.type(field, "1");
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("shows the number the server stored", async () => {
    // The server holds the number to its range too, and its answer is what
    // the field shows.
    api.saveImportLimit.mockResolvedValue({ ...LIMIT, mb: 4096 });
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Largest import");
    await user.clear(field);
    await user.type(field, "4000");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("An import now takes a file of up to 4,096 MB (4 GB).")).toBeVisible();
    expect(api.saveImportLimit).toHaveBeenCalledWith(4000);
    expect(field).toHaveValue(4096);
  });

  it.each(["", "99", "4097", "99999", "512.5", "-200"])("will not save %j, and says what would do", async (typed) => {
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Largest import");
    await user.clear(field);
    if (typed) await user.type(field, typed);
    expect(screen.getByRole("button", { name: "Save" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Type a whole number from 100 to 4,096.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(api.saveImportLimit).not.toHaveBeenCalled();
  });

  it("takes either end of the range", async () => {
    api.saveImportLimit.mockResolvedValue({ ...LIMIT, mb: 100 });
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Largest import");
    await user.clear(field);
    await user.type(field, "100");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("An import now takes a file of up to 100 MB.")).toBeVisible();
    expect(api.saveImportLimit).toHaveBeenCalledWith(100);
  });

  it("says so when the save fails, and keeps what was typed", async () => {
    api.saveImportLimit.mockRejectedValue(new Error("nope"));
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Largest import");
    await user.clear(field);
    await user.type(field, "512");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Not saved")).toBeVisible();
    expect(field).toHaveValue(512);
    expect(field).toHaveAccessibleDescription(/Now 1,024 MB \(1 GB\)\.$/);
  });

  it("offers to try again when the limit will not load, and the import still works", async () => {
    api.fetchImportLimit.mockRejectedValueOnce(new Error("nope"));
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText("Wayside Table couldn’t load the limit")).toBeVisible();
    expect(screen.getByLabelText("The export file")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByLabelText("Largest import")).toHaveValue(1024);
  });
});

it("keeps a limit typed while the save was on its way (#1682)", async () => {
  let finish;
  api.saveImportLimit.mockImplementation(
    (mb) =>
      new Promise((resolve) => {
        finish = () => resolve({ ...LIMIT, mb });
      }),
  );
  const user = userEvent.setup();
  renderPage();

  const field = await screen.findByLabelText("Largest import");
  fireEvent.change(field, { target: { value: "2048" } });
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(finish).toBeTruthy());
  fireEvent.change(field, { target: { value: "3000" } });
  await act(async () => finish());

  expect(field).toHaveValue(3000);
});
