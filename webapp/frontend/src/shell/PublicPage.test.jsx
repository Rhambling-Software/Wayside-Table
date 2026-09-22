/**
 * The public frame (PUB-1 to PUB-12, lane 2). What it promises is small and
 * every public page leans on all of it: a head that is either the wordmark or
 * the way back, one `<main>`, a footer of doors that exist, and no footer at
 * all on the screens that are only a wait.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { PublicPage } from "./PublicPage.jsx";

const api = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

function renderPage(props = {}, children = <p>The page</p>) {
  return render(
    <MemoryRouter initialEntries={["/login"]}>
      <Routes>
        <Route path="/login" element={<PublicPage {...props}>{children}</PublicPage>} />
        <Route path="/" element={<div>The front door</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("PublicPage", () => {
  it("wears the wordmark by default, and puts the page in a main", async () => {
    renderPage();

    // The wordmark is two weights of one name, so it is read off the element
    // rather than matched as one text node.
    expect(document.querySelector(".pbrand")).toHaveTextContent("Quest Board");
    expect(screen.getByRole("main")).toHaveTextContent("The page");
    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).not.toBeInTheDocument();
    await screen.findByText("Quest Board 4.5.0");
  });

  it("draws a crumb back to the front door when given a label", async () => {
    renderPage({ head: "Sign in" });

    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumb).toHaveTextContent("Quest Board");
    expect(crumb).toHaveTextContent("Sign in");
    expect(screen.getByRole("link", { name: "Quest Board" })).toHaveAttribute("href", "/");
    await screen.findByText("Quest Board 4.5.0");
  });

  it("hands an in-app link to the router rather than reloading", async () => {
    renderPage({ head: "Sign in" });

    await userEvent.click(screen.getByRole("link", { name: "Quest Board" }));

    expect(await screen.findByText("The front door")).toBeInTheDocument();
  });

  it("carries the version and only the doors that exist", async () => {
    renderPage();

    expect(await screen.findByText("Quest Board 4.5.0")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Help" })).toHaveAttribute("href", "/help");
    expect(screen.getByRole("link", { name: "The project" })).toBeInTheDocument();
    // Their pages are PUB-10, PUB-12 and PUB-6, later in this lane; a link
    // now would be a link to nothing.
    expect(screen.queryByRole("link", { name: "Accessibility" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Privacy" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Licences/ })).not.toBeInTheDocument();
  });

  it("keeps the footer when the version cannot be had", async () => {
    api.fetchMeta.mockRejectedValue(new Error("no such endpoint"));
    renderPage();

    await waitFor(() => expect(api.fetchMeta).toHaveBeenCalled());
    expect(screen.getByRole("link", { name: "Help" })).toBeInTheDocument();
    expect(screen.queryByText(/Quest Board 4/)).not.toBeInTheDocument();
  });

  it("asks for the version without a session, and never bounces on a 401", async () => {
    renderPage();

    expect(api.fetchMeta).toHaveBeenCalledWith(
      expect.objectContaining({ auth: false, handleUnauthorized: false }),
    );
    await screen.findByText("Quest Board 4.5.0");
  });

  it("has no footer on a page that is only a wait", () => {
    renderPage({ footer: false });

    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
    expect(api.fetchMeta).not.toHaveBeenCalled();
  });
});
