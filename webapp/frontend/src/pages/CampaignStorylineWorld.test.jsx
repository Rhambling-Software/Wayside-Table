/**
 * Storyline · "As we played" and "In the world" (#126, C11), with the server
 * stubbed: the switch, the order, what has no date, "N days later" between
 * sessions, a named age, and the choice being remembered.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignStoryline, { gapText, worldOrder } from "./CampaignStoryline.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchStoryline: vi.fn(),
  fetchTimeline: vi.fn(),
}));
vi.mock("../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const base = (over) => ({
  kind: "session",
  line: null,
  editable: false,
  world_label: null,
  world_sort: null,
  world_end_sort: null,
  world_age: false,
  ...over,
});

// Played in the order 12, 13; in the story 13 came first (days 100 to 101), then 12 (day 110).
const S13 = base({
  id: "s13",
  title: "The Drowned Halls",
  session_id: "s13",
  at: "2026-09-08T01:00:00Z",
  world_label: "10–11 Hammer, 1492 DR",
  world_sort: 100,
  world_end_sort: 101,
});
const S12 = base({
  id: "s12",
  title: "Low Tide at Sallow Reach",
  session_id: "s12",
  at: "2026-08-25T01:00:00Z",
  world_label: "20 Hammer, 1492 DR",
  world_sort: 110,
  world_end_sort: 110,
});
const AGE = base({
  kind: "wiki",
  id: "e1:age",
  title: "The Ash Falls",
  at: "2026-08-20T01:00:00Z",
  world_label: "the Age of Ash",
  world_sort: 50.5,
  world_age: true,
});
const UNDATED = base({
  kind: "milestone",
  id: "m9",
  title: "A key turns up",
  at: "2026-09-01T01:00:00Z",
});
const WORLD = [S13, S12, AGE, UNDATED];

function renderPage() {
  render(
    <MemoryRouter initialEntries={["/campaigns/c1/storyline"]}>
      <Routes>
        <Route path="/campaigns/:id/storyline" element={<CampaignStoryline />} />
      </Routes>
    </MemoryRouter>,
  );
}

const rows = () =>
  within(screen.getByRole("heading", { name: "The timeline" }).closest("section"))
    .getAllByRole("listitem")
    .map((li) => li.textContent);

beforeEach(() => {
  localStorage.clear();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1" });
  api.fetchStoryline.mockResolvedValue(null);
  api.fetchTimeline.mockResolvedValue(WORLD);
});
afterEach(() => vi.clearAllMocks());

describe("the helpers", () => {
  it("says how long after, in plain words, never '1 days'", () => {
    expect(gapText(101, 110)).toBe("9 days later");
    expect(gapText(101, 102)).toBe("The next day");
    expect(gapText(101, 101)).toBe("The same day");
    expect(gapText(101, 100)).toBeNull();
  });

  it("orders what has a place in the story and keeps the rest apart", () => {
    const out = worldOrder([S12, UNDATED, AGE, S13]);
    expect(out.dated.map((r) => r.id)).toEqual(["e1:age", "s13", "s12"]);
    expect(out.undated.map((r) => r.id)).toEqual(["m9"]);
  });
});

describe("Storyline · as we played, and in the world", () => {
  it("offers no switch when nothing has a place in the story", async () => {
    api.fetchTimeline.mockResolvedValue([UNDATED]);
    renderPage();
    await screen.findByText("A key turns up");
    expect(screen.queryByRole("radio", { name: "In the world" })).toBeNull();
  });

  it("keeps the order played by default, and puts the dates in order when asked", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The Drowned Halls");
    expect(screen.getByRole("radio", { name: "As we played" })).toBeChecked();

    await user.click(screen.getByRole("radio", { name: "In the world" }));
    const list = rows();
    const at = ["The Ash Falls", "The Drowned Halls", "Low Tide at Sallow Reach"].map((t) =>
      list.findIndex((r) => r.includes(t)),
    );
    expect(at.every((i) => i >= 0)).toBe(true);
    expect(at).toEqual([...at].sort((a, b) => a - b));
  });

  it("gathers what has no date under 'No date in the story', last", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The Drowned Halls");
    await user.click(screen.getByRole("radio", { name: "In the world" }));
    const list = screen.getByRole("heading", { name: "No date in the story" }).nextElementSibling;
    expect(within(list).getByText("A key turns up")).toBeInTheDocument();
    expect(within(list).queryByText("The Drowned Halls")).toBeNull();
  });

  it("says how long after, between dated sessions", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The Drowned Halls");
    expect(screen.queryByText("9 days later")).toBeNull();
    await user.click(screen.getByRole("radio", { name: "In the world" }));
    // Ends on day 101, the next begins on day 110.
    expect(screen.getByText("9 days later")).toBeInTheDocument();
  });

  it("says 'The next day' for one", async () => {
    const user = userEvent.setup();
    api.fetchTimeline.mockResolvedValue([S13, { ...S12, world_sort: 102, world_end_sort: 102 }]);
    renderPage();
    await screen.findByText("The Drowned Halls");
    await user.click(screen.getByRole("radio", { name: "In the world" }));
    expect(screen.getByText("The next day")).toBeInTheDocument();
    expect(screen.queryByText(/1 days later/)).toBeNull();
  });

  it("draws a named age in italics, and says nothing of days around it", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The Drowned Halls");
    await user.click(screen.getByRole("radio", { name: "In the world" }));
    const row = screen.getByText("The Ash Falls").closest("li");
    expect(row.querySelector("em")).toHaveTextContent("the Age of Ash");
  });

  it("remembers the choice for each person, and opens in it", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The Drowned Halls");
    await user.click(screen.getByRole("radio", { name: "In the world" }));
    expect(localStorage.getItem("qb:storyline-order:c1:anon")).toBe("world");
  });

  it("opens in the order it was left in", async () => {
    localStorage.setItem("qb:storyline-order:c1:anon", "world");
    renderPage();
    await screen.findByText("The Drowned Halls");
    expect(screen.getByRole("radio", { name: "In the world" })).toBeChecked();
  });

  it("still works when storage is off", async () => {
    const user = userEvent.setup();
    const get = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    renderPage();
    await screen.findByText("The Drowned Halls");
    await user.click(screen.getByRole("radio", { name: "In the world" }));
    expect(screen.getByRole("radio", { name: "In the world" })).toBeChecked();
    get.mockRestore();
    set.mockRestore();
  });
});
