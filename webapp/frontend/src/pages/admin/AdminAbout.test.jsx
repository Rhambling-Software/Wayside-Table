/**
 * ADMIN-15 · About this server — the link to Users sits in a sentence, so it is
 * underlined rather than told from the words beside it by colour alone (#367,
 * WCAG 1.4.1).
 */

import { render, screen } from "@testing-library/react";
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
