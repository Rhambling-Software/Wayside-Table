/**
 * ADMIN-9 · Import a campaign — the same field and success shape as Home's
 * import (D46), with Admin's own "Open its Members" (AD-130).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminImport from "./AdminImport.jsx";

const api = vi.hoisted(() => ({ importCampaign: vi.fn() }));
vi.mock("../../api/campaigns.js", () => ({ importCampaign: api.importCampaign }));
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true, effective_display_name: "Dana" } }),
}));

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
    api.importCampaign.mockResolvedValue({
      id: "camp-1",
      name: "The Salt Crown",
      unlinked_member_count: 3,
    });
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

    await waitFor(() => expect(screen.getByText("The file was not imported")).toBeVisible());
    expect(screen.getByLabelText("The export file")).toBeVisible();
  });
});
