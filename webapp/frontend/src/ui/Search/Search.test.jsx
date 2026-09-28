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
    expect(onOpen).toHaveBeenCalledWith(HITS[0]);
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
    expect(within(second).getByText("GM only")).toHaveClass("chip--gm");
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
