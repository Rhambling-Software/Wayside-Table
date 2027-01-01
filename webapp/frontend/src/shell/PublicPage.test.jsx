/**
 * The public frame (PUB-1 to PUB-12, lane 2). What it promises is small and
 * every public page leans on all of it: a head that is either the wordmark or
 * the way back, one `<main>`, a footer of doors that exist, and no footer at
 * all on the screens that are only a wait.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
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
        <Route path="/" element={<div>The front page</div>} />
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
    expect(document.querySelector(".pbrand")).toHaveTextContent("Wayside Table");
    // And a way home, on every public page (D109): nobody is signed in here.
    expect(screen.getByRole("link", { name: "Wayside Table, home" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("main")).toHaveTextContent("The page");
    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).not.toBeInTheDocument();
    await screen.findByText("Wayside Table 4.5.0");
  });

  it("draws a crumb back to the front door when given a label", async () => {
    renderPage({ head: "Sign in" });

    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumb).toHaveTextContent("Wayside Table");
    expect(crumb).toHaveTextContent("Sign in");
    expect(screen.getByRole("link", { name: "Wayside Table, home" })).toHaveAttribute("href", "/");
    await screen.findByText("Wayside Table 4.5.0");
  });

  it("hands an in-app link to the router rather than reloading", async () => {
    renderPage({ head: "Sign in" });

    await userEvent.click(screen.getByRole("link", { name: "Wayside Table, home" }));

    expect(await screen.findByText("The front page")).toBeInTheDocument();
  });

  it("adds this server's own terms, before Privacy, and leaves the link to the browser (#1871)", async () => {
    const terms = `${window.location.origin}/terms`; // its own, and still no page of the app
    api.fetchMeta.mockResolvedValue({ version: "4.5.0", terms_url: terms });
    renderPage();

    const link = await screen.findByRole("link", { name: "Terms" });
    expect(link).toHaveAttribute("href", terms);
    expect(link).toHaveAttribute("rel", "external");
    const doors = within(screen.getByRole("contentinfo")).getAllByRole("link").map((a) => a.textContent);
    expect(doors.slice(-3)).toEqual(["Terms", "Privacy", "Licenses & notices"]);
  });

  it("carries the version and all six doors, in the drawing's order", async () => {
    renderPage();

    expect(await screen.findByText("Wayside Table 4.5.0")).toBeInTheDocument();
    const foot = screen.getByRole("contentinfo");
    expect(within(foot).getAllByRole("link").map((a) => a.textContent)).toEqual([
      "The project",
      "Help",
      "Accessibility",
      "Privacy",
      "Licenses & notices",
    ]);
    // The three that have nowhere else to be reached from (PUB-10, PUB-12,
    // PUB-6). Their pages landed with this PR, so the links are real.
    expect(within(foot).getByRole("link", { name: "Help" })).toHaveAttribute("href", "/help");
    expect(within(foot).getByRole("link", { name: "Accessibility" })).toHaveAttribute(
      "href",
      "/accessibility",
    );
    expect(within(foot).getByRole("link", { name: "Privacy" })).toHaveAttribute(
      "href",
      "/privacy",
    );
    expect(within(foot).getByRole("link", { name: "Licenses & notices" })).toHaveAttribute(
      "href",
      "/licences",
    );
  });

  it("keeps the footer when the version cannot be had", async () => {
    api.fetchMeta.mockRejectedValue(new Error("no such endpoint"));
    renderPage();

    await waitFor(() => expect(api.fetchMeta).toHaveBeenCalled());
    expect(screen.getByRole("link", { name: "Help" })).toBeInTheDocument();
    expect(screen.queryByText(/Wayside Table 4/)).not.toBeInTheDocument();
  });

  it("asks for the version without a session, and never bounces on a 401", async () => {
    renderPage();

    expect(api.fetchMeta).toHaveBeenCalledWith(
      expect.objectContaining({ auth: false, handleUnauthorized: false }),
    );
    await screen.findByText("Wayside Table 4.5.0");
  });

  it("has no footer on a page that is only a wait", () => {
    renderPage({ footer: false });

    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
    expect(api.fetchMeta).not.toHaveBeenCalled();
  });
});

describe("PublicPage · the word-heavy pages (D110)", () => {
  const policy = (
    <>
      <h1>What this server keeps</h1>
      <h2>What is kept</h2>
      <p>Words.</p>
      <h2>Who can see it</h2>
      <p>More words.</p>
    </>
  );

  it("sets the card at the long measure, with On this page built from its h2s", async () => {
    renderPage({ onThisPage: true }, policy);

    expect(document.querySelector(".pub")).toHaveClass("pub--read");
    const nav = screen.getByRole("navigation", { name: "On this page" });
    expect(within(nav).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual([
      "#what-is-kept",
      "#who-can-see-it",
    ]);
    // Beside the page, not inside it, and only on a big screen.
    expect(screen.getByRole("main")).not.toContainElement(nav);
    expect(nav.closest(".cols__side")).toHaveClass("cols__side--beside");
    await screen.findByText("Wayside Table 4.5.0");
  });

  it("keeps the narrow reading card, and no side column, on every other page", async () => {
    renderPage({}, policy);

    expect(document.querySelector(".pub")).not.toHaveClass("pub--read");
    expect(screen.queryByRole("navigation", { name: "On this page" })).not.toBeInTheDocument();
    await screen.findByText("Wayside Table 4.5.0");
  });

  it("draws a strip between the head and the page", async () => {
    renderPage({ head: "Help", strip: <nav aria-label="Guides">the guides</nav> });

    const strip = screen.getByRole("navigation", { name: "Guides" });
    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumb.compareDocumentPosition(strip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("main")).not.toContainElement(strip);
    await screen.findByText("Wayside Table 4.5.0");
  });
  it("moves focus to the new page's heading after a navigation between public pages", async () => {
    render(
      <MemoryRouter initialEntries={["/privacy"]}>
        <Routes>
          <Route
            path="/privacy"
            element={
              <PublicPage>
                <h1>Privacy</h1>
                <a href="/licences">Licences</a>
              </PublicPage>
            }
          />
          <Route
            path="/licences"
            element={
              <PublicPage>
                <h1>Licences</h1>
              </PublicPage>
            }
          />
        </Routes>
      </MemoryRouter>,
    );
    await userEvent.click(screen.getByRole("link", { name: "Licences" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Licences" })).toHaveFocus();
    await screen.findByText("Wayside Table 4.5.0");
  });
});
