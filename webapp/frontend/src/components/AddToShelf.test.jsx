/**
 * AddToShelf — the picker that puts generated or wiki content on a session's
 * shelf (#241).
 *
 * These cover the empty state added in #382: with no upcoming session the
 * control used to `return null`, so the answer to "why can't I shelf this?"
 * was a blank space where a control had been on someone else's screen.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AddToShelf from "./AddToShelf.jsx";
import * as shelfApi from "../api/shelf.js";

vi.mock("../api/shelf.js", () => ({
  addShelfCard: vi.fn(),
}));

const CARD = { card_kind: "lore", lore_entry_id: "entry-1" };

const UPCOMING = [
  { id: "s1", title: "Next week", status: "confirmed", confirmed_time: "2026-09-17T18:00:00Z" },
];

const PAST_ONLY = [
  { id: "s0", title: "Last week", status: "completed", confirmed_time: "2026-09-03T18:00:00Z" },
];

function renderPicker(sessions, props = {}) {
  render(
    <MemoryRouter>
      <AddToShelf sessions={sessions} card={CARD} {...props} />
    </MemoryRouter>,
  );
}

describe("AddToShelf", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("offers the upcoming sessions and adds to the picked one", async () => {
    renderPicker(UPCOMING);

    await userEvent.click(screen.getByRole("button", { name: "Add to shelf" }));

    expect(shelfApi.addShelfCard).toHaveBeenCalledWith("s1", CARD);
  });

  // #382 — the control simply vanished, which reads as "this cannot be
  // shelved" rather than "there is nowhere to put it yet".
  it("explains itself when there is no upcoming session", () => {
    renderPicker(PAST_ONLY);

    expect(screen.getByText(/No upcoming session to add this to/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add to shelf" })).not.toBeInTheDocument();
  });

  it("points at the campaign when it knows which one", () => {
    renderPicker(PAST_ONLY, { campaignId: "campaign-1" });

    expect(screen.getByRole("link", { name: "Schedule one first" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1",
    );
  });

  it("still says what is missing without a campaign to link to", () => {
    renderPicker([]);

    expect(
      screen.getByText(/No upcoming session to add this to\. Schedule one first\./),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
