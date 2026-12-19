/**
 * The review's one quiet row (#126, Q185 a): "Where in the story? Started on
 * 5 Hammer, 1492 DR.", saved with one press or skipped.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import ReviewStory from "./ReviewStory.jsx";
import { HARPTOS } from "../../calendar/testCalendars.js";

const api = vi.hoisted(() => ({ fetchCalendar: vi.fn(), updateSession: vi.fn(), dismissFoundrySpan: vi.fn() }));
vi.mock("../../api/worldCalendar.js", () => ({ fetchCalendar: api.fetchCalendar }));
vi.mock("../../api/sessions.js", async (importOriginal) => ({ ...(await importOriginal()), updateSession: api.updateSession, dismissFoundrySpan: api.dismissFoundrySpan }));

const day = (y, m, d) => ({ y, m, d, precision: "day", about: false });
const SESSION = {
  id: "s1",
  campaign_id: "c1",
  my_role: "gm",
  world_calendar: true,
  world_start: null,
  world_default_start: day(1492, 0, 5),
};

function setup(session = SESSION, calendar = { definition: HARPTOS, revision: 1, today: null }) {
  api.fetchCalendar.mockResolvedValue(calendar);
  api.updateSession.mockResolvedValue({});
  api.dismissFoundrySpan.mockResolvedValue(null);
  const onSaved = vi.fn();
  const view = render(
    <MemoryRouter>
      <ReviewStory session={session} onSaved={onSaved} />
    </MemoryRouter>,
  );
  return { onSaved, ...view };
}

beforeEach(() => vi.clearAllMocks());

describe("the review's row about the story", () => {
  it("offers the day the last session ended, and saves it in one press as a one-day session", async () => {
    const { onSaved } = setup();
    expect(await screen.findByText(/Where in the story\?/)).toHaveTextContent("Started on 5 Hammer, 1492 DR.");
    await userEvent.click(screen.getByRole("button", { name: "Save, started on 5 Hammer, 1492 DR" }));
    await waitFor(() => expect(api.updateSession).toHaveBeenCalledTimes(1));
    expect(api.updateSession).toHaveBeenCalledWith("s1", {
      world_start: day(1492, 0, 5),
      world_span_amount: 1,
      world_span_unit: "days",
      world_past_midnight: false,
    });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it("opens the full form for 'Pick another day…'", async () => {
    setup();
    await userEvent.click(await screen.findByRole("button", { name: "Pick another day…" }));
    expect(await screen.findByRole("dialog", { name: "In the story" })).toBeInTheDocument();
  });

  it("with no previous date, only asks which day", async () => {
    setup({ ...SESSION, world_default_start: null });
    expect(await screen.findByText(/Where in the story\?/)).not.toHaveTextContent("Started on");
    expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Pick the day…" })).toBeInTheDocument();
  });

  it("says so when the save fails, and stays", async () => {
    setup();
    api.updateSession.mockRejectedValue(new Error("no"));
    await userEvent.click(await screen.findByRole("button", { name: /^Save, started on/ }));
    expect(await screen.findByText("Quest Board couldn’t save the story dates. Try again.")).toBeInTheDocument();
  });

  it("is not there for a dated session, a player, or a campaign with no calendar", async () => {
    const { container, unmount } = setup({ ...SESSION, world_start: day(1492, 0, 5) });
    await new Promise((r) => setTimeout(r, 20));
    expect(container).toBeEmptyDOMElement();
    unmount();

    const player = setup({ ...SESSION, my_role: "player" });
    await new Promise((r) => setTimeout(r, 20));
    expect(player.container).toBeEmptyDOMElement();
    player.unmount();

    const none = setup({ ...SESSION, world_calendar: false });
    await new Promise((r) => setTimeout(r, 20));
    expect(none.container).toBeEmptyDOMElement();
    expect(api.fetchCalendar).toHaveBeenCalledTimes(0);
  });
});

describe("the span Foundry's clock moved (#1382, D388)", () => {
  const moved = (amount, unit) => ({ foundry_span: { amount, unit } });

  it("with no dates, says how far it moved from the day the last session ended, and saves that span from that day", async () => {
    const { onSaved } = setup({ ...SESSION, ...moved(2, "days") });
    expect(await screen.findByText(/Foundry’s clock moved/)).toHaveTextContent(
      "Foundry’s clock moved 2 days during this session, from 5 Hammer, 1492 DR.",
    );
    expect(screen.queryByText(/Where in the story\?/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Save, 2 days" }));
    await waitFor(() => expect(api.updateSession).toHaveBeenCalledTimes(1));
    expect(api.updateSession).toHaveBeenCalledWith("s1", {
      world_start: day(1492, 0, 5),
      world_span_amount: 2,
      world_span_unit: "days",
      world_past_midnight: false,
    });
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it("says hours and singular forms the same way", async () => {
    setup({ ...SESSION, ...moved(1, "hours") });
    expect(await screen.findByRole("button", { name: "Save, 1 hour" })).toBeInTheDocument();
    expect(screen.getByText(/Foundry’s clock moved 1 hour during/)).toBeInTheDocument();
  });

  it("'Pick another day…' opens the full form, starting from Foundry's span", async () => {
    setup({ ...SESSION, ...moved(3, "days") });
    await userEvent.click(await screen.findByRole("button", { name: "Pick another day…" }));
    const dialog = await screen.findByRole("dialog", { name: "In the story" });
    expect(within(dialog).getByLabelText("Covered")).toHaveValue(3);
  });

  it("with dates that say something else, offers to make it Foundry's or keep ours", async () => {
    const dated = { ...SESSION, world_start: day(1492, 0, 5), world_span_amount: 1, world_span_unit: "days", ...moved(2, "days") };
    const { onSaved } = setup(dated);
    expect(await screen.findByText(/Foundry’s clock moved/)).toHaveTextContent(
      "Foundry’s clock moved 2 days during this session. This session says 1 day.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Make it 2 days" }));
    await waitFor(() => expect(api.updateSession).toHaveBeenCalledWith("s1", {
      world_start: day(1492, 0, 5),
      world_span_amount: 2,
      world_span_unit: "days",
      world_past_midnight: false,
    }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it("'Keep' is remembered on the server and changes no dates", async () => {
    const dated = { ...SESSION, world_start: day(1492, 0, 5), world_span_amount: 3, world_span_unit: "days", ...moved(2, "days") };
    const { onSaved } = setup(dated);
    await userEvent.click(await screen.findByRole("button", { name: "Keep 3 days" }));
    await waitFor(() => expect(api.dismissFoundrySpan).toHaveBeenCalledWith("s1"));
    expect(api.updateSession).not.toHaveBeenCalled();
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it("offers nothing when Foundry's clock did not move, and the ordinary row stays", async () => {
    setup({ ...SESSION, foundry_span: null });
    expect(await screen.findByText(/Where in the story\?/)).toBeInTheDocument();
    expect(screen.queryByText(/Foundry’s clock/)).toBeNull();
  });

  it("with no day to start from, falls back to the ordinary row", async () => {
    setup({ ...SESSION, world_default_start: null, ...moved(2, "days") });
    expect(await screen.findByText(/Where in the story\?/)).toBeInTheDocument();
    expect(screen.queryByText(/Foundry’s clock/)).toBeNull();
  });

  it("is a GM's alone", async () => {
    const { container } = setup({ ...SESSION, my_role: "player", ...moved(2, "days") });
    await new Promise((r) => setTimeout(r, 20));
    expect(container).toBeEmptyDOMElement();
  });
});
