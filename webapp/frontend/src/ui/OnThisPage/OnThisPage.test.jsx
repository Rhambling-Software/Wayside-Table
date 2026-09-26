import { useRef, useState } from "react";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { OnThisPage, readHeadings, slug } from "./index.jsx";

function Page({ headings, children }) {
  const body = useRef(null);
  return (
    <>
      <OnThisPage of={body} />
      <main ref={body}>
        {headings.map((h) =>
          typeof h === "string" ? <h2 key={h}>{h}</h2> : <h2 key={h.text} id={h.id}>{h.text}</h2>,
        )}
        {children}
      </main>
    </>
  );
}

const links = () =>
  within(screen.getByRole("navigation", { name: "On this page" })).getAllByRole("link");

describe("OnThisPage", () => {
  it("lists the page's h2s as links, in a nav named by its visible label", () => {
    render(<Page headings={["What is kept", "Who can see it", "Taking it back"]} />);
    const nav = screen.getByRole("navigation", { name: "On this page" });
    expect(within(nav).getByText("On this page")).toHaveClass("label");
    expect(links().map((a) => a.textContent)).toEqual([
      "What is kept",
      "Who can see it",
      "Taking it back",
    ]);
  });

  it("links each entry to its heading, giving a heading with no id one from its words", () => {
    render(<Page headings={["What is kept", "Who can see it"]} />);
    expect(links()[0]).toHaveAttribute("href", "#what-is-kept");
    expect(screen.getByRole("heading", { name: "What is kept" })).toHaveAttribute(
      "id",
      "what-is-kept",
    );
  });

  it("keeps an id a heading already has, so a link to a section is stable", () => {
    render(
      <Page
        headings={[
          { text: "1. Make the campaign", id: "make-the-campaign" },
          { text: "2. Invite your players", id: "invite" },
        ]}
      />,
    );
    expect(links().map((a) => a.getAttribute("href"))).toEqual(["#make-the-campaign", "#invite"]);
  });

  it("makes two headings with the same words two different anchors", () => {
    render(
      <Page headings={["Notes"]}>
        <h2>Notes</h2>
      </Page>,
    );
    const ids = screen.getAllByRole("heading", { name: "Notes" }).map((h) => h.id);
    expect(ids).toEqual(["notes", "notes-2"]);
    expect(links().map((a) => a.getAttribute("href"))).toEqual(["#notes", "#notes-2"]);
  });

  it("follows the page when its headings change", async () => {
    function Growing() {
      const body = useRef(null);
      const [more, setMore] = useState(false);
      return (
        <>
          <OnThisPage of={body} />
          <button type="button" onClick={() => setMore(true)}>
            More
          </button>
          <div ref={body}>
            <h2>One</h2>
            <h2>Two</h2>
            {more && <h2>Three</h2>}
          </div>
        </>
      );
    }
    render(<Growing />);
    expect(links()).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    expect(await screen.findByRole("link", { name: "Three" })).toHaveAttribute("href", "#three");
  });

  it("draws nothing for a page with fewer than two sections", () => {
    render(<Page headings={["Licences"]} />);
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("is reachable from the keyboard: every entry is a link in the tab order", async () => {
    render(<Page headings={["What is kept", "Who can see it"]} />);
    await userEvent.tab();
    expect(links()[0]).toHaveFocus();
    await userEvent.tab();
    expect(links()[1]).toHaveFocus();
  });

  it("marks nothing current where there is no IntersectionObserver", () => {
    render(<Page headings={["What is kept", "Who can see it"]} />);
    for (const a of links()) expect(a).not.toHaveAttribute("aria-current");
  });

  describe("where you are", () => {
    let fire;
    const tops = {};
    beforeEach(() => {
      globalThis.IntersectionObserver = class {
        constructor(cb) {
          fire = () => cb([]);
        }
        observe() {}
        disconnect() {}
      };
      vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function rect() {
        return { top: tops[this.id] ?? 0 };
      });
    });
    afterEach(() => {
      delete globalThis.IntersectionObserver;
      vi.restoreAllMocks();
    });

    it("marks the section whose heading has passed the upper third of the window", () => {
      window.innerHeight = 1000;
      render(<Page headings={["What is kept", "Who can see it", "Taking it back"]} />);

      Object.assign(tops, { "what-is-kept": -400, "who-can-see-it": 120, "taking-it-back": 900 });
      act(() => fire());
      expect(screen.getByRole("link", { name: "Who can see it" })).toHaveAttribute(
        "aria-current",
        "true",
      );
      expect(screen.getByRole("link", { name: "What is kept" })).not.toHaveAttribute(
        "aria-current",
      );

      // Scrolled back to the top: nothing has passed the line yet.
      Object.assign(tops, { "what-is-kept": 400, "who-can-see-it": 900, "taking-it-back": 1500 });
      act(() => fire());
      for (const a of links()) expect(a).not.toHaveAttribute("aria-current");
    });
  });
});

describe("slug", () => {
  it("makes an anchor out of a heading's words", () => {
    expect(slug("What this server keeps, and who can see it")).toBe(
      "what-this-server-keeps-and-who-can-see-it",
    );
    expect(slug("8. What comes out the other side")).toBe("8-what-comes-out-the-other-side");
    expect(slug("Licences & notices")).toBe("licences-notices");
    expect(slug("Café")).toBe("cafe");
  });
});

describe("readHeadings", () => {
  it("reads nothing from nothing", () => {
    expect(readHeadings(null)).toEqual([]);
  });
});
