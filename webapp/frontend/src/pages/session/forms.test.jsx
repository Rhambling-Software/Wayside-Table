/**
 * The GM's forms and questions on the session page (#730): what each says it
 * costs, and what each refuses.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AddTime, RippleNote, StartVote, removeCost } from "./forms.jsx";
import { MON, TUE, voteSession } from "./testData.js";

process.env.TZ = "America/Chicago";

describe("removing a time", () => {
  it("says what it costs, in numbers", () => {
    expect(removeCost(4)).toBe(
      "Wayside Table deletes the 4 answers already given for it. The other times keep theirs.",
    );
    expect(removeCost(1)).toBe(
      "Wayside Table deletes the 1 answer already given for it. The other times keep theirs.",
    );
    expect(removeCost(0)).toBe("Nobody has answered for it yet. The other times keep their answers.");
  });
});

describe("adding a time", () => {
  it("asks for a whole time before it adds anything", async () => {
    const onAdd = vi.fn();
    render(<AddTime timeZone="America/Chicago" near={MON} onAdd={onAdd} onCancel={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Add the time" }));
    expect(onAdd).not.toHaveBeenCalled();
    expect(screen.getByText("Pick a day and a time.")).toBeInTheDocument();
  });

  it("says the table's zone it is written in", () => {
    render(<AddTime timeZone="America/Chicago" near={MON} onAdd={() => {}} onCancel={() => {}} />);
    expect(screen.getByRole("group", { name: "Time · CDT" })).toBeInTheDocument();
  });
});

describe("putting it to a vote", () => {
  const draw = (o = {}) =>
    render(
      <StartVote
        open
        session={voteSession({ time_slots: [{ id: "t-mon", proposed_time: MON }] })}
        from="vote"
        answers={4}
        onClose={() => {}}
        onStart={() => {}}
        onAddInstead={() => {}}
        {...o}
      />,
    );

  it("offers two to five times, and says so only when there are too few", async () => {
    const onStart = vi.fn();
    draw({ onStart });
    const dialog = screen.getByRole("dialog", { name: "Put this back to a vote?" });
    expect(within(dialog).queryByText("Offer at least 2 times.")).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the vote" }));
    expect(onStart).not.toHaveBeenCalled();
    expect(within(dialog).getByText("Offer at least 2 times.")).toBeInTheDocument();

    for (let i = 0; i < 3; i += 1) {
      await userEvent.click(within(dialog).getByRole("button", { name: "Add another time" }));
    }
    // Five rows, and no way to a sixth.
    expect(within(dialog).getAllByRole("group", { name: /^Time \d/ })).toHaveLength(5);
    expect(within(dialog).queryByRole("button", { name: "Add another time" })).not.toBeInTheDocument();
  });

  it("offers adding a time instead, which keeps every answer", async () => {
    const onAddInstead = vi.fn();
    draw({ onAddInstead });
    expect(screen.getByRole("dialog")).toHaveTextContent("To offer another time and keep every answer");
    await userEvent.click(screen.getByRole("button", { name: "add a time instead" }));
    expect(onAddInstead).toHaveBeenCalled();
  });
});

describe("what a move takes with it", () => {
  it("says there is nothing else to move by saying nothing", () => {
    const { container } = render(<RippleNote preview={{ moves: [], stopped_at: null }} />);
    expect(container).toHaveTextContent("");
  });

  it("names the series session already on the day, as a nudge with a way out (D299)", () => {
    render(
      <RippleNote
        preview={{ moves: [], stopped_at: null, same_day: [{ session_id: "s-16", number: 16, title: null, when: TUE }] }}
      />,
    );
    const note = screen.getByText(/^Session 16 is already on /);
    expect(note).toHaveTextContent(/is already on \w+ \d+ \w+ at \d+:\d\d (am|pm) \w+\./);
    expect(note).toHaveTextContent("Pick another day, or delete or cancel that one.");
  });

  it("says nothing of a clash when none is reported", () => {
    const { container } = render(
      <RippleNote preview={{ moves: [], stopped_at: null, same_day: [] }} />,
    );
    expect(container).toHaveTextContent("");
  });

  it("names the one later session it moves", () => {
    render(
      <RippleNote
        preview={{ moves: [{ number: 15, from: MON, to: TUE }], stopped_at: null }}
      />,
    );
    expect(screen.getByText(/^1 later session moves with it: Session 15,/)).toBeInTheDocument();
  });
});
