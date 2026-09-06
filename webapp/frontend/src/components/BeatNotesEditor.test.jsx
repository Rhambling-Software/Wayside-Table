import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import BeatNotesEditor from "./BeatNotesEditor.jsx";
import * as planningApi from "../api/planning.js";

vi.mock("../api/planning.js", () => ({
  fetchBeatNotes: vi.fn(),
  updateBeatNotes: vi.fn(),
}));

const SAVE = { name: "Save Notes" };

beforeEach(() => {
  vi.clearAllMocks();
  planningApi.updateBeatNotes.mockResolvedValue({ updated_at: "2026-05-02T16:00:00Z" });
});

function renderEditor(props = {}) {
  return render(<BeatNotesEditor campaignId="c1" sessionId="s1" {...props} />);
}

describe("BeatNotesEditor", () => {
  it("opens on the notes the server holds, not on an empty box", async () => {
    planningApi.fetchBeatNotes.mockResolvedValue({
      beat_notes: "Open on the crypt.",
      updated_at: "2026-05-02T15:30:00Z",
    });

    renderEditor();

    expect(await screen.findByDisplayValue("Open on the crypt.")).toBeInTheDocument();
    expect(planningApi.fetchBeatNotes).toHaveBeenCalledWith("c1", "s1");
  });

  it("refuses to save an untouched empty draft", async () => {
    // The data-loss shape (#303): a GM opens the planner on a session whose
    // notes are empty, clicks Save out of habit, and the PATCH writes null.
    // Harmless there — but the same click on a slow or failed load is not.
    planningApi.fetchBeatNotes.mockResolvedValue({ beat_notes: null, updated_at: "t0" });

    renderEditor();

    await waitFor(() => expect(screen.getByRole("button", SAVE)).toBeDisabled());
    expect(planningApi.updateBeatNotes).not.toHaveBeenCalled();
  });

  it("refuses to save notes that have not been edited", async () => {
    planningApi.fetchBeatNotes.mockResolvedValue({ beat_notes: "Stored.", updated_at: "t0" });

    renderEditor();

    await screen.findByDisplayValue("Stored.");
    expect(screen.getByRole("button", SAVE)).toBeDisabled();
  });

  it("enables Save once the draft differs, and sends the token it loaded", async () => {
    const user = userEvent.setup();
    planningApi.fetchBeatNotes.mockResolvedValue({
      beat_notes: "Stored.",
      updated_at: "2026-05-02T15:30:00Z",
    });

    renderEditor();

    const box = await screen.findByDisplayValue("Stored.");
    await user.type(box, " More.");
    const save = screen.getByRole("button", SAVE);
    expect(save).toBeEnabled();

    await user.click(save);

    await waitFor(() =>
      expect(planningApi.updateBeatNotes).toHaveBeenCalledWith(
        "c1",
        "s1",
        "Stored. More.",
        "2026-05-02T15:30:00Z",
      ),
    );
    // Saved, therefore clean, therefore nothing left to save.
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", SAVE)).toBeDisabled());
  });

  it("blocks saving entirely when the notes could not be read", async () => {
    const user = userEvent.setup();
    planningApi.fetchBeatNotes.mockRejectedValue(new Error("Network error"));

    renderEditor();

    expect(await screen.findByText(/Network error/)).toBeInTheDocument();
    // Not just the button: the box itself is disabled, because typing into it
    // and saving would replace notes the GM has never seen.
    expect(screen.getByLabelText("Prep notes")).toBeDisabled();
    expect(screen.getByRole("button", SAVE)).toBeDisabled();
    await user.click(screen.getByRole("button", SAVE));
    expect(planningApi.updateBeatNotes).not.toHaveBeenCalled();
  });

  it("reloads when refreshToken changes and nothing is unsaved", async () => {
    planningApi.fetchBeatNotes
      .mockResolvedValueOnce({ beat_notes: "First.", updated_at: "t0" })
      .mockResolvedValue({ beat_notes: "Written by the prep sheet.", updated_at: "t1" });

    const { rerender } = renderEditor({ refreshToken: 0 });
    await screen.findByDisplayValue("First.");

    rerender(<BeatNotesEditor campaignId="c1" sessionId="s1" refreshToken={1} />);

    expect(
      await screen.findByDisplayValue("Written by the prep sheet."),
    ).toBeInTheDocument();
  });

  it("does not throw away unsaved typing when the notes change elsewhere", async () => {
    const user = userEvent.setup();
    planningApi.fetchBeatNotes
      .mockResolvedValueOnce({ beat_notes: "First.", updated_at: "t0" })
      .mockResolvedValue({ beat_notes: "Written by the prep sheet.", updated_at: "t1" });

    const { rerender } = renderEditor({ refreshToken: 0 });
    const box = await screen.findByDisplayValue("First.");
    await user.type(box, " Mine.");

    rerender(<BeatNotesEditor campaignId="c1" sessionId="s1" refreshToken={1} />);

    expect(await screen.findByText(/updated elsewhere/)).toBeInTheDocument();
    expect(screen.getByLabelText("Prep notes")).toHaveValue("First. Mine.");
  });
});
