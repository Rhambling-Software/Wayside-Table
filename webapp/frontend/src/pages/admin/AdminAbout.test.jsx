/**
 * ADMIN-15 · About this server — the link to Users sits in a sentence, so it is
 * underlined rather than told from the words beside it by colour alone (#367,
 * WCAG 1.4.1).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminAbout from "./AdminAbout.jsx";

const adminApi = vi.hoisted(() => ({
  fetchServerOwner: vi.fn(),
  fetchSiteAbout: vi.fn(),
  saveSiteAbout: vi.fn(),
}));
vi.mock("../../api/admin.js", () => adminApi);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

it("draws the link to Users as a link in a sentence", async () => {
  adminApi.fetchSiteAbout.mockResolvedValue({
    server_name: "",
    operator_name: "",
    contact_url: "",
    contact_email: "",
    blurb: "",
    privacy_words: "",
    show_numbers: false,
  });
  adminApi.fetchServerOwner.mockResolvedValue({ owner_name: "Dana Whitlock" });
  render(
    <MemoryRouter>
      <AdminAbout />
    </MemoryRouter>,
  );
  const link = await screen.findByRole("link", { name: "Users" });
  expect(link).toHaveAttribute("href", "/admin/users");
  expect(link).toHaveClass("textlink");
});

it("saves where this server's own terms and privacy policy are (#1871)", async () => {
  const about = {
    server_name: "Amberwake",
    operator_name: "Dana",
    contact_url: "",
    contact_email: "dana@example.com",
    blurb: "",
    privacy_words: "",
    terms_url: "",
    privacy_url: "",
    show_numbers: false,
  };
  adminApi.fetchSiteAbout.mockResolvedValue(about);
  adminApi.fetchServerOwner.mockResolvedValue({ owner_name: "Dana Whitlock" });
  adminApi.saveSiteAbout.mockImplementation(async (body) => ({ ...about, ...body }));
  const user = userEvent.setup();
  render(
    <MemoryRouter>
      <AdminAbout />
    </MemoryRouter>,
  );
  await user.type(await screen.findByLabelText("The address of your terms"), "https://amberwake.example/terms");
  await user.type(screen.getByLabelText("The address of your own privacy policy"), "https://amberwake.example/privacy");
  await user.click(screen.getByRole("button", { name: /^Save/ }));
  await waitFor(() =>
    expect(adminApi.saveSiteAbout).toHaveBeenCalledWith(
      expect.objectContaining({
        terms_url: "https://amberwake.example/terms",
        privacy_url: "https://amberwake.example/privacy",
      }),
    ),
  );
});
