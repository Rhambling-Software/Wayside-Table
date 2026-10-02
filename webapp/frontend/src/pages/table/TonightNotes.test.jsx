import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NOTES_SAVE_DEBOUNCE_MS, TonightNotes } from "./TonightNotes.jsx";

const CARD = { id: "card-1", tonight_notes: "The ferryman lies." };
const OTHER = { id: "card-2", tonight_notes: "" };

const field = () => screen.getByRole("textbox", { name: "Notes for tonight" });
const draw = (card, onSaveNotes) => <TonightNotes key={card.id} card={card} onSaveNotes={onSaveNotes} aria-label="Notes for tonight" />;

describe("TonightNotes — a save still waiting is sent when the field goes away (#536)", () => {
  it("sends what was typed when it is unmounted inside the debounce", async () => {
    const onSaveNotes = vi.fn();
    const { unmount } = render(draw(CARD, onSaveNotes));
    await userEvent.type(field(), " Twice.");
    expect(onSaveNotes).not.toHaveBeenCalled();

    unmount();
    expect(onSaveNotes).toHaveBeenCalledTimes(1);
    expect(onSaveNotes).toHaveBeenCalledWith(CARD, "The ferryman lies. Twice.");
  });

  it("sends it to the card it was typed on when the stage moves to another card", async () => {
    const onSaveNotes = vi.fn();
    const { rerender } = render(draw(CARD, onSaveNotes));
    await userEvent.type(field(), " Twice.");

    // The stage keys the field by its card, so another card is another field.
    rerender(draw(OTHER, onSaveNotes));
    expect(onSaveNotes).toHaveBeenCalledTimes(1);
    expect(onSaveNotes).toHaveBeenCalledWith(CARD, "The ferryman lies. Twice.");
    expect(field()).toHaveValue("");
  });

  it("sends nothing when nothing is waiting: not typed in, or already saved on blur", async () => {
    const untouched = vi.fn();
    render(draw(CARD, untouched)).unmount();
    expect(untouched).not.toHaveBeenCalled();

    const onSaveNotes = vi.fn();
    const { unmount } = render(draw(CARD, onSaveNotes));
    await userEvent.type(field(), " Twice.");
    await userEvent.tab();
    expect(onSaveNotes).toHaveBeenCalledTimes(1);
    unmount();
    expect(onSaveNotes).toHaveBeenCalledTimes(1);
  });

  it("sends nothing when what was typed was put back as it was", async () => {
    const onSaveNotes = vi.fn();
    const { unmount } = render(draw(CARD, onSaveNotes));
    await userEvent.type(field(), "!{Backspace}");
    unmount();
    expect(onSaveNotes).not.toHaveBeenCalled();
  });

  it("still saves by itself once the debounce runs out, and then has nothing left to send", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const onSaveNotes = vi.fn();
      const { unmount } = render(draw(CARD, onSaveNotes));
      await user.type(field(), " Twice.");
      vi.advanceTimersByTime(NOTES_SAVE_DEBOUNCE_MS);
      expect(onSaveNotes).toHaveBeenCalledTimes(1);
      expect(onSaveNotes).toHaveBeenCalledWith(CARD, "The ferryman lies. Twice.");
      unmount();
      expect(onSaveNotes).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});
