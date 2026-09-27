/**
 * IS-377 · a non-administrator who reaches any `/admin/*` address gets the
 * Stop, in the game's voice, rather than being bounced away without a word.
 *
 * Moved from `pages/Admin.test.jsx`'s "redirects non-admin users to the
 * dashboard" / "does not redirect admin users" (deleted with the legacy page,
 * lane 9 page 4d): the old page silently `navigate("/dashboard")`d a
 * non-admin; every rebuilt section shares this one frame instead, so this is
 * the one place that behaviour needs testing now.
 */

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { AdminDoc } from "./AdminDoc.jsx";

const auth = vi.hoisted(() => ({ user: { id: "admin-1", is_admin: true, effective_display_name: "Priya" } }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

function renderDoc() {
  render(
    <MemoryRouter>
      <AdminDoc section="Users" lead="Everyone with an account here.">
        <p>Alice</p>
      </AdminDoc>
    </MemoryRouter>,
  );
}

afterEach(() => {
  auth.user = { id: "admin-1", is_admin: true, effective_display_name: "Priya" };
});

it("draws the section for an administrator", () => {
  renderDoc();
  expect(screen.getByText("Alice")).toBeInTheDocument();
  expect(screen.queryByText(/strayed from the path/)).not.toBeInTheDocument();
});

it("stops a non-administrator with the Stop instead of the section, and a way back", () => {
  auth.user = { id: "user-1", is_admin: false, effective_display_name: "Priya" };
  renderDoc();

  expect(screen.getByText("You have strayed from the path")).toBeInTheDocument();
  expect(screen.getByText(/Priya, you play here/)).toBeInTheDocument();
  expect(screen.queryByText("Alice")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Back to Home" })).toHaveAttribute("href", "/dashboard");
});

it("draws nothing yet while the signed-in user is still loading", () => {
  auth.user = null;
  const { container } = render(
    <MemoryRouter>
      <AdminDoc section="Users" lead="Everyone with an account here.">
        <p>Alice</p>
      </AdminDoc>
    </MemoryRouter>,
  );
  expect(container).toBeEmptyDOMElement();
});
