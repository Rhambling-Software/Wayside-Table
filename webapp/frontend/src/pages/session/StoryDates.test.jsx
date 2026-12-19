/**
 * "In the story" on the session page (#126): the GM's dialog (default start,
 * "The next day", hours with "ran past midnight", days), and the line every
 * member sees under the head.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { StoryDates, nextDay, storyPatch, storyRange } from "./StoryDates.jsx";
import { StoryLine } from "./SessionHead.jsx";
import { HARPTOS } from "../../calendar/testCalendars.js";

const api = vi.hoisted(() => ({ fetchCalendar: vi.fn(), updateSession: vi.fn() }));
vi.mock("../../api/worldCalendar.js", () => ({ fetchCalendar: api.fetchCalendar }));
vi.mock("../../api/sessions.js", async (importOriginal) => ({ ...(await importOriginal()), updateSession: api.updateSession }));

const day = (y, m, d) => ({ y, m, d, precision: "day", about: false });
const SESSION = {
  id: "s1",
  campaign_id: "c1",
  my_role: "gm",
  world_calendar: true,
  world_start: null,
  world_default_start: day(1492, 0, 5),
  world_span_amount: null,
  world_span_unit: null,
  world_past_midnight: false,
};

function open(session = SESSION) {
  api.fetchCalendar.mockResolvedValue({ definition: HARPTOS, revision: 1, source: "custom", today: null });
  api.updateSession.mockResolvedValue({});
  const onClose = vi.fn();
  const onSaved = vi.fn();
  render(
    <MemoryRouter>
      <StoryDates session={session} onClose={onClose} onSaved={onSaved} />
    </MemoryRouter>,
  );
  return { onClose, onSaved };
}

beforeEach(() => vi.clearAllMocks());

describe("In the story, the GM's dialog", () => {
  it("starts on the day the last session ended, and saves it as a day", async () => {
    const { onClose, onSaved } = open();
    expect(await screen.findByRole("button", { name: "Started on: 5 Hammer, 1492 DR" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save the title and description" }));
    await waitFor(() => expect(api.updateSession).toHaveBeenCalledTimes(1));
    expect(api.updateSession).toHaveBeenCalledWith("s1", {
      world_start: day(1492, 0, 5),
      world_span_amount: 1,
      world_span_unit: "days",
      world_past_midnight: false,
    });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(onSaved).toHaveBeenCalled();
  });

  it("'The next day' moves the start one day on", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "The next day" }));
    expect(screen.getByRole("button", { name: "Started on: 6 Hammer, 1492 DR" })).toBeInTheDocument();
  });

  it("'The next day' goes over a festival day", async () => {
    open({ ...SESSION, world_default_start: day(1492, 0, 30) });
    await userEvent.click(await screen.findByRole("button", { name: "The next day" }));
    expect(screen.getByRole("button", { name: "Started on: Midwinter, 1492 DR" })).toBeInTheDocument();
  });

  it("shows the range as the engine counts it: days include the start day", async () => {
    open();
    const covered = await screen.findByRole("spinbutton", { name: "Covered" });
    await userEvent.clear(covered);
    await userEvent.type(covered, "3");
    expect(screen.getByText("In the story: 5–7 Hammer, 1492 DR")).toBeInTheDocument();
  });

  it("hours stay on the start day, 'ran past midnight' moves the end on, and only hours offer it", async () => {
    open();
    expect(await screen.findByRole("button", { name: /Started on/ })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: "Ran past midnight" })).toBeNull();
    await userEvent.click(screen.getByRole("radio", { name: "Hours" }));
    const covered = screen.getByRole("spinbutton", { name: "Covered" });
    await userEvent.clear(covered);
    await userEvent.type(covered, "4");
    expect(screen.getByText("In the story: 5 Hammer, 1492 DR")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Ran past midnight" }));
    expect(screen.getByText("In the story: 5–6 Hammer, 1492 DR")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save the title and description" }));
    await waitFor(() => expect(api.updateSession).toHaveBeenCalled());
    expect(api.updateSession.mock.calls[0][1]).toMatchObject({
      world_span_amount: 4,
      world_span_unit: "hours",
      world_past_midnight: true,
    });
  });

  it("will not save without a start day, and says so", async () => {
    open({ ...SESSION, world_default_start: null });
    const save = await screen.findByRole("button", { name: "Save the title and description" });
    expect(save).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Pick the day it started.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "The next day" })).toBeNull();
  });

  it("clears the dates of a dated session", async () => {
    open({ ...SESSION, world_start: day(1492, 0, 9), world_span_amount: 2, world_span_unit: "days" });
    await userEvent.click(await screen.findByRole("button", { name: "Clear the dates" }));
    await waitFor(() => expect(api.updateSession).toHaveBeenCalledWith("s1", { world_start: null }));
  });

  it("says what went wrong and keeps the form when the save fails", async () => {
    open();
    api.updateSession.mockRejectedValue(new Error("Hammer has 30 days"));
    await userEvent.click(await screen.findByRole("button", { name: "Save the title and description" }));
    expect(await screen.findByText("Hammer has 30 days")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Started on/ })).toBeInTheDocument();
  });
});

describe("the engine helpers", () => {
  it("counts a range and the day after", () => {
    const r = storyRange(HARPTOS, { start: day(1492, 0, 29), amount: 3, unit: "days", pastMidnight: false });
    expect(r.text).toBe("29 Hammer – Midwinter, 1492 DR");
    expect(nextDay(HARPTOS, day(1492, 0, 30))).toMatchObject({ m: 1, d: 1 });
    expect(storyPatch({ start: day(1, 0, 1), amount: 6, unit: "days", pastMidnight: true }).world_past_midnight).toBe(false);
  });
});

describe("the line under the head", () => {
  it("is shown with the moons, and a GM may change it", async () => {
    const onChange = vi.fn();
    render(
      <StoryLine
        session={{ world_range: "3–5 Mirtul, 1492 DR", world_moons: [{ name: "Selûne", phase: "full", fraction: 0.5 }] }}
        onChange={onChange}
      />,
    );
    expect(screen.getByText("3–5 Mirtul, 1492 DR")).toBeInTheDocument();
    expect(screen.getByText(/Selûne full/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change when it was in the story" }));
    expect(onChange).toHaveBeenCalled();
  });

  it("is shown to a player with no way to change it, and not at all when undated", () => {
    const { rerender, container } = render(<StoryLine session={{ world_range: "5 Mirtul, 1492 DR", world_moons: [] }} />);
    expect(screen.getByText("5 Mirtul, 1492 DR")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<StoryLine session={{ world_range: null }} />);
    expect(container).toBeEmptyDOMElement();
    void within;
  });

  it("says Foundry's date after our own, faint, for every member (#1382, D387)", () => {
    const { container } = render(
      <StoryLine session={{ world_range: "5 Mirtul, 1492 DR", world_moons: [], foundry_date: "Moonday, 14th of Pharast, 4725 AR" }} />,
    );
    expect(container).toHaveTextContent("In the story: 5 Mirtul, 1492 DR · In Foundry: Moonday, 14th of Pharast, 4725 AR");
    expect(screen.getByText(/In Foundry:/)).toHaveClass("faint");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows Foundry's date alone for a session with no dates of its own, and no Change button", () => {
    render(<StoryLine session={{ world_range: null, foundry_date: "14 Frost 1492" }} onChange={() => {}} />);
    expect(screen.getByText("In Foundry: 14 Frost 1492")).toBeInTheDocument();
    expect(screen.queryByText(/In the story/)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows nothing of Foundry when there is no date", () => {
    render(<StoryLine session={{ world_range: "5 Mirtul, 1492 DR", world_moons: [], foundry_date: null }} />);
    expect(screen.queryByText(/Foundry/)).toBeNull();
  });
});
