import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import HelpPage, { GUIDES } from "./HelpPage.jsx";

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/help" element={<HelpPage />} />
        <Route path="/help/:guide" element={<HelpPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("HelpPage", () => {
  it("renders the GM guide at /help/gm", () => {
    renderAt("/help/gm");

    expect(
      screen.getByRole("heading", { level: 1, name: "Running your first campaign" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Invite your players/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Record a session/ })).toBeInTheDocument();
  });

  it("renders the player guide at /help/player", () => {
    renderAt("/help/player");

    expect(
      screen.getByRole("heading", { level: 1, name: "Joining a campaign" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Connect your Discord account/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Finding out what happened/ })).toBeInTheDocument();
  });

  it("points each guide at the other one", () => {
    renderAt("/help/gm");
    expect(
      screen.getByRole("link", { name: "Joining a campaign — the players' guide" }),
    ).toHaveAttribute("href", "/help/player");
  });

  it("lists both guides at /help", () => {
    renderAt("/help");

    expect(screen.getByRole("link", { name: "Running your first campaign" })).toHaveAttribute(
      "href",
      "/help/gm",
    );
    expect(screen.getByRole("link", { name: "Joining a campaign" })).toHaveAttribute(
      "href",
      "/help/player",
    );
  });

  it("keeps an unknown guide on the index rather than blank", () => {
    renderAt("/help/nonsense");

    expect(screen.getByRole("heading", { level: 1, name: "Help" })).toBeInTheDocument();
  });

  it("renders in-app links as router links, not full page loads", () => {
    renderAt("/help/player");

    // The cross-reference to the GM guide inside the markdown body.
    const link = screen.getAllByRole("link", { name: "Running your first campaign" })[0];
    expect(link).toHaveAttribute("href", "/help/gm");
    expect(link).not.toHaveAttribute("target");
  });

  it("ships both guides with real content", () => {
    // The markdown is imported with ?raw; an empty string would render an
    // empty page that still passes a heading-free smoke test.
    expect(GUIDES.gm.body.length).toBeGreaterThan(500);
    expect(GUIDES.player.body.length).toBeGreaterThan(500);
  });
});
