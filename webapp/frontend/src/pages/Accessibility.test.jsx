/**
 * The accessibility statement (PUB-10). It is static prose, so what is worth
 * asserting is the three things D4 asked for and the one thing that makes the
 * page worth having: the gaps are named, and named with what is true about
 * each. A statement claiming nothing is wrong is worth nothing, so a version
 * of this page with an empty gaps list should fail a test rather than ship.
 *
 * Its heading order is the other risk on a page of nothing but headings.
 */

import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import Accessibility from "./Accessibility.jsx";

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/accessibility"]}>
      <Accessibility />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  meta.fetchMeta.mockResolvedValue({ version: "4.5.0" });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Accessibility", () => {
  it("names the target", () => {
    renderPage();

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "How accessible Quest Board is, and where it is not",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/WCAG 2.2 AA/)).toBeInTheDocument();
  });

  it("names the known gaps, and what is true about each", () => {
    renderPage();

    // The gaps are the drawing's own bordered list, not the bulleted one above.
    const listed = document.querySelector("ul.gapl");
    expect(within(listed).getAllByRole("listitem")).toHaveLength(5);
    expect(listed).toHaveTextContent("The board at the table");
    expect(listed).toHaveTextContent("there is a keyboard way, and it is slower");
    expect(listed).toHaveTextContent("The map");
    expect(listed).toHaveTextContent("the arrow keys pan and + and − zoom only while the map itself has focus, not one of its markers; the zoom buttons work anywhere");
    expect(listed).toHaveTextContent("Long transcripts");
    // Not "they are small" any more (#367): what is left is two markers too
    // close together to have a full target each, and how to reach both.
    expect(listed).toHaveTextContent("Map markers");
    expect(listed).not.toHaveTextContent("they are small");
    expect(listed).toHaveTextContent("a press goes to the nearer one");
    expect(listed).toHaveTextContent("reached with Tab and opened with Enter");
    expect(listed).toHaveTextContent("the “On this map” list opens any of them");
    expect(listed).toHaveTextContent("not every screen reader announces it");
  });

  it("says the list is kept honest rather than complete", () => {
    renderPage();

    expect(screen.getByText(/This list is kept honest as the rebuild lands/)).toHaveTextContent(
      "if the rebuild breaks something, it is added",
    );
  });

  it("gives two ways to report a barrier, each saying where it goes", () => {
    renderPage();

    const telling = screen.getByText(/Say what you were doing and what got in the way/);
    expect(within(telling).getByRole("link", { name: "the project" })).toHaveAttribute(
      "href",
      expect.stringContaining("Quest-Board"),
    );
    expect(within(telling).getByRole("link", { name: "privacy page" })).toHaveAttribute(
      "href",
      "/privacy",
    );
  });

  it("keeps its headings in order: one h1, then h2s", () => {
    renderPage();

    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "What is done",
      "Known gaps",
      "Telling us",
    ]);
    expect(screen.queryByRole("heading", { level: 3 })).not.toBeInTheDocument();
  });
});
