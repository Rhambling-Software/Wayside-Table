import { useState } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Search, marked } from "./index.jsx";

const HITS = [
  {
    id: "s12",
    kind: "session",
    title: "Session 12 — Low Tide at Sallow Reach",
    line: "Sat 30 August · the ferry, and what the tide left",
    href: "/sessions/12",
  },
  {
    id: "w-kettlebridge",
    kind: "wiki",
    title: "Kettlebridge",
    line: "Place · a ferry town on the tidal road",
    href: "/wiki/kettlebridge",
  },
  {
    id: "p-ossian",
    kind: "person",
    title: "Ossian Vale",
    line: "Tidecaller · he/him · played by Priya (she/her)",
    href: "/people/ossian",
  },
];

function Demo({ start = "", results = HITS, ...rest }) {
  const [q, setQ] = useState(start);
  return <Search value={q} onChange={setQ} results={results} {...rest} />;
}

const box = () => screen.getByRole("searchbox", { name: "Search this campaign" });
const panel = () => screen.getByRole("dialog", { name: "Search results" });
const rows = () => within(panel()).getAllByRole("button");

describe("Search", () => {
  it("is a labelled search box that says nothing is open yet", () => {
    render(<Demo />);
    expect(box()).toHaveAttribute("type", "search");
    expect(box()).toHaveAttribute("aria-haspopup", "dialog");
    expect(box()).not.toHaveAttribute("aria-controls");
    expect(box()).toHaveAttribute("placeholder", "Search this campaign");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  // lane 8 PR P1: the wiki's own box searches only `kinds: ["wiki","rule"]`,
  // so it names that rather than inheriting the app bar's wider default.
  it("takes a narrower accessible name than the default", () => {
    render(<Demo label="Search the wiki and the rules" />);
    expect(screen.getByRole("searchbox", { name: "Search the wiki and the rules" })).toBeInTheDocument();
  });

  it("opens the results once there is something to search for, and says how many", async () => {
    render(<Demo />);
    await userEvent.type(box(), "tide");
    expect(box()).toHaveValue("tide");
    expect(box()).toHaveAttribute("aria-controls", panel().id);
    // The count in words, because a search box may not carry aria-expanded.
    expect(screen.getByRole("status")).toHaveTextContent("3 results");
  });

  it("groups the results by kind, in the kit's order, with the count", () => {
    render(<Demo start="tide" />);
    const labels = [...panel().querySelectorAll(".sr__group > .label")].map((el) => el.textContent);
    expect(labels).toEqual(["Sessions · 1", "People · 1", "Wiki · 1"]);
  });

  it("marks the query where it fell, so a result says why it was found", () => {
    render(<Demo start="tide" />);
    const marks = [...panel().querySelectorAll("mark")].map((el) => el.textContent);
    expect(marks).toContain("Tide");
    expect(marks).toContain("tide");
  });

  it("marked() keeps the text it was given and marks nothing when asked for nothing", () => {
    expect(marked("Kettlebridge", "")).toBe("Kettlebridge");
    expect(marked("Kettlebridge", "zz")).toBe("Kettlebridge");
  });

  it("Down from the box moves into the results, and the arrows walk them", async () => {
    render(<Demo start="tide" />);
    box().focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(rows()[0]).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(rows()[1]).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(rows()[0]).toHaveFocus();
  });

  it("Escape closes the panel, keeps the text and puts focus back in the box", async () => {
    render(<Demo start="tide" />);
    box().focus();
    await userEvent.keyboard("{ArrowDown}");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(box()).toHaveValue("tide");
    expect(box()).toHaveFocus();
    // Typing again brings them back.
    await userEvent.keyboard("s");
    expect(screen.getByRole("dialog", { name: "Search results" })).toBeInTheDocument();
  });

  it("Enter on a row opens that result", async () => {
    const onOpen = vi.fn();
    render(<Demo start="tide" onOpen={onOpen} />);
    box().focus();
    await userEvent.keyboard("{ArrowDown}");
    await userEvent.keyboard("{Enter}");
    // The hit, and the row it was chosen from — where focus goes back to when
    // what it opened is a dialog (#1033).
    expect(onOpen).toHaveBeenCalledWith(HITS[0], rows()[0]);
  });

  it("says it is searching", () => {
    render(<Demo start="tide" results={[]} loading />);
    expect(within(panel()).getByRole("status")).toHaveTextContent("Searching…");
  });

  it("says when there is nothing, in the words of the thing that was asked", () => {
    render(<Demo start="kettle" results={[]} />);
    expect(within(panel()).getByText("Nothing for “kettle”.")).toHaveClass("menu__empty");
  });

  it("names the campaign when it has it", () => {
    render(<Demo start="kettle" results={[]} campaign="The Amberwake Accord" />);
    expect(within(panel()).getByText("Nothing in The Amberwake Accord for “kettle”.")).toBeInTheDocument();
  });

  it("waits for a second letter (CA-095)", () => {
    render(<Demo start="t" />);
    expect(within(panel()).getByText(/One more letter/)).toBeInTheDocument();
    expect(within(panel()).queryAllByRole("button")).toHaveLength(0);
    expect(screen.getByRole("status")).toHaveTextContent("One more letter");
  });

  it("says when search is not answering, and offers to try again", async () => {
    const onRetry = vi.fn();
    render(<Demo start="tide" results={[]} error onRetry={onRetry} />);
    expect(within(panel()).getByText("Search is not answering.")).toBeInTheDocument();
    await userEvent.click(within(panel()).getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalled();
    expect(within(panel()).queryByRole("link", { name: /See all/ })).not.toBeInTheDocument();
  });

  it("a row says when it was found inside a transcript, or is the GM's alone", () => {
    const hits = [
      { ...HITS[0], spoken: true },
      { ...HITS[1], gm: true },
    ];
    render(<Demo start="tide" results={hits} />);
    const [first, second] = rows();
    expect(within(first).getByText("Spoken")).toHaveClass("chip");
    expect(within(second).getByText("GMs only")).toHaveClass("chip--gm");
  });

  it("shows three of a group and offers the rest, when it has somewhere to send them", () => {
    const many = [0, 1, 2, 3, 4].map((i) => ({ ...HITS[0], id: `s${i}`, title: `Session ${i} at the tide` }));
    const { rerender } = render(<Demo start="tide" results={many} />);
    expect(rows()).toHaveLength(5);
    rerender(<Demo start="tide" results={many} groupHref={(kind) => `/search?kind=${kind}`} />);
    expect(rows()).toHaveLength(3);
    expect(within(panel()).getByRole("link", { name: "All 5 in Sessions" })).toHaveAttribute(
      "href",
      "/search?kind=session",
    );
  });

  it("offers the whole list when there is more than one result", () => {
    render(<Demo start="tide" seeAllHref="/campaigns/amberwake/search?q=tide" />);
    expect(within(panel()).getByRole("link", { name: "See all 3 results" })).toHaveAttribute(
      "href",
      "/campaigns/amberwake/search?q=tide",
    );
  });

  it("D16's switch is in the foot, off, and is a switch", async () => {
    const onChange = vi.fn();
    render(<Demo start="tide" transcripts={{ value: false, onChange }} />);
    const sw = within(panel()).getByRole("switch", { name: "Look inside transcripts" });
    expect(sw).not.toBeChecked();
    await userEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("has no switch for a player, who has nothing behind it", () => {
    render(<Demo start="tide" />);
    expect(within(panel()).queryByRole("switch")).not.toBeInTheDocument();
  });
});

/* A router's Link, as far as this component can tell: it is handed `to`. It
   swallows the press, which a real one hands to the router. */
function StubLink({ to, onClick, children, ...rest }) {
  return (
    <a
      href={to}
      data-routed="yes"
      onClick={(e) => {
        e.preventDefault();
        onClick?.(e);
      }}
      {...rest}
    >
      {children}
    </a>
  );
}

describe("Search — the panel is the short list, the page the long one (#1033)", () => {
  const WIKI = [0, 1, 2, 3].map((i) => ({ ...HITS[1], id: `w${i}`, title: `Tidemark ${i}` }));
  const where = (kind) => `/campaigns/c1/search?q=tide${kind ? `&kind=${kind}` : ""}`;

  it("says how many there are, not how many rows it was sent", () => {
    render(
      <Demo
        start="tide"
        results={[HITS[0], ...WIKI]}
        counts={{ session: 1, wiki: 14 }}
        total={15}
        groupHref={where}
        seeAllHref={where()}
      />,
    );
    const labels = Array.from(panel().querySelectorAll(".sr__group > .label")).map((el) => el.textContent);
    expect(labels).toEqual(["Sessions · 1", "Wiki · 14"]);
    // Three of the wiki's, and the way into the other eleven.
    expect(rows()).toHaveLength(4);
    expect(within(panel()).getByRole("link", { name: "All 14 in Wiki" })).toHaveAttribute("href", where("wiki"));
    // One session is all there is of it: nothing to offer.
    expect(within(panel()).queryByRole("link", { name: /in Sessions/ })).not.toBeInTheDocument();
    expect(within(panel()).getByRole("link", { name: "See all 15 results" })).toHaveAttribute("href", where());
    expect(screen.getByRole("status")).toHaveTextContent("15 results");
  });

  it("offers the rest of a kind it was sent three or fewer of, when there are more", () => {
    // The server cut the list short of this kind; the count is still true.
    render(<Demo start="tide" results={[HITS[1]]} counts={{ wiki: 6 }} total={6} groupHref={where} seeAllHref={where()} />);
    expect(rows()).toHaveLength(1);
    expect(within(panel()).getByRole("link", { name: "All 6 in Wiki" })).toBeInTheDocument();
    expect(within(panel()).getByRole("link", { name: "See all 6 results" })).toBeInTheDocument();
  });

  it("Enter in the box goes to the page of results, and closes the panel", async () => {
    const onSubmit = vi.fn();
    render(<Demo start="tide" onSubmit={onSubmit} />);
    box().focus();
    await userEvent.keyboard("{Enter}");
    expect(onSubmit).toHaveBeenCalledWith("tide");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(box()).toHaveValue("tide");
  });

  it("Enter in the box waits for a second letter, as the search does", async () => {
    const onSubmit = vi.fn();
    render(<Demo start="t" onSubmit={onSubmit} />);
    box().focus();
    await userEvent.keyboard("{Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(panel()).toBeInTheDocument();
  });

  it("Enter on a row still opens the row, and is not the box's Enter", async () => {
    const onSubmit = vi.fn();
    const onOpen = vi.fn();
    render(<Demo start="tide" onSubmit={onSubmit} onOpen={onOpen} />);
    box().focus();
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("following a link to the page closes the panel, and a page's links are its router's", async () => {
    render(<Demo start="tide" results={WIKI} groupHref={where} seeAllHref={where()} linkAs={StubLink} />);
    const all = within(panel()).getByRole("link", { name: "All 4 in Wiki" });
    expect(all).toHaveAttribute("data-routed", "yes");
    expect(all).toHaveAttribute("href", where("wiki"));
    expect(within(panel()).getByRole("link", { name: "See all 4 results" })).toHaveAttribute("data-routed", "yes");
    await userEvent.click(all);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("a row with nowhere to go says it opens in place", () => {
    const rule = { id: "r1", kind: "rule", title: "Tidal surge", line: "hazard · the water rises", href: null };
    render(<Demo start="tid" results={[HITS[0], rule]} />);
    const [session, entry] = rows();
    expect(session).not.toHaveAttribute("aria-haspopup");
    expect(entry).toHaveAttribute("aria-haspopup", "dialog");
  });

  it("draws what it is given inside its own anchor, so a press there is not a press outside", async () => {
    render(
      <Demo start="tide">
        <button type="button">Inside the preview</button>
      </Demo>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Inside the preview" }));
    expect(panel()).toBeInTheDocument();
  });

  it("brings the panel into view when it opens and when its answer arrives", async () => {
    const into = vi.fn();
    const was = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = into;
    try {
      const { rerender } = render(<Demo results={[]} loading />);
      expect(into).not.toHaveBeenCalled();
      await userEvent.type(box(), "ti");
      expect(into).toHaveBeenCalledWith({ block: "nearest" });
      expect(into.mock.contexts.at(-1)).toBe(panel());
      const before = into.mock.calls.length;
      rerender(<Demo results={HITS} />);
      expect(into.mock.calls.length).toBeGreaterThan(before);
    } finally {
      Element.prototype.scrollIntoView = was;
    }
  });

  it("leaves the page where it is when it is drawn already open and the reader is elsewhere", () => {
    const into = vi.fn();
    const was = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = into;
    try {
      const { rerender } = render(<Demo start="tide" results={[]} loading />);
      expect(panel()).toBeInTheDocument();
      rerender(<Demo start="tide" results={HITS} />);
      expect(into).not.toHaveBeenCalled();
    } finally {
      Element.prototype.scrollIntoView = was;
    }
  });
});
