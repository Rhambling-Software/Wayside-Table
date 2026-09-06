import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SessionHighlights from "./SessionHighlights.jsx";
import * as highlightsApi from "../api/highlights.js";

vi.mock("../api/highlights.js", () => ({
  fetchSessionHighlights: vi.fn(),
  createHighlight: vi.fn(),
  updateHighlight: vi.fn(),
  deleteHighlight: vi.fn(),
}));

function buildHighlight(overrides = {}) {
  return {
    id: "hl-1",
    session_id: "session-1",
    campaign_id: "campaign-1",
    kind: "quote",
    speaker: "Rogue",
    text: "I roll to disbelieve.",
    timestamp_ref: "1:02:03",
    approved: true,
    created_at: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

async function renderPanel({ isGm = false, highlights = [] } = {}) {
  highlightsApi.fetchSessionHighlights.mockResolvedValue(highlights);
  const result = render(<SessionHighlights sessionId="session-1" isGm={isGm} />);
  if (highlights.length === 0 && !isGm) {
    // Nothing renders for a read-only member with no visible highlights —
    // wait for the panel to disappear instead of looking for panel text.
    await waitFor(() => expect(result.container).toBeEmptyDOMElement());
  } else {
    await screen.findByText("Highlights");
  }
  return result;
}

describe("SessionHighlights", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders nothing for a read-only member when there are no visible highlights", async () => {
    const { container } = await renderPanel({ isGm: false, highlights: [] });
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the empty panel with just the add control for a GM with no highlights", async () => {
    await renderPanel({ isGm: true, highlights: [] });

    expect(screen.getByText("No highlights recorded yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add highlight" })).toBeInTheDocument();
  });

  it("renders a quote with speaker and timestamp", async () => {
    await renderPanel({
      isGm: false,
      highlights: [buildHighlight()],
    });

    expect(screen.getByText(/I roll to disbelieve\./)).toBeInTheDocument();
    expect(screen.getByText(/Rogue/)).toBeInTheDocument();
    expect(screen.getByText("1:02:03")).toBeInTheDocument();
  });

  it("renders a moment without a speaker", async () => {
    await renderPanel({
      isGm: false,
      highlights: [buildHighlight({ id: "hl-2", kind: "moment", speaker: null, text: "The tower collapsed." })],
    });

    expect(screen.getByText("The tower collapsed.")).toBeInTheDocument();
    expect(screen.getByText("Moment")).toBeInTheDocument();
  });

  // #382 — the badge named the state ("not yet visible to players") without
  // naming the thing that changes it, and there is no per-highlight approve.
  it("says what publishes a draft, not just that it is one (GM view)", async () => {
    await renderPanel({
      isGm: true,
      highlights: [buildHighlight({ approved: false })],
    });

    expect(
      screen.getByText("Draft — publishes when the session summary is approved"),
    ).toBeInTheDocument();
    expect(screen.getByText(/One of these is still a draft/)).toBeInTheDocument();
    expect(
      screen.getByText(/Approving the session summary/),
    ).toBeInTheDocument();
  });

  it("counts the drafts when there is more than one", async () => {
    await renderPanel({
      isGm: true,
      highlights: [
        buildHighlight({ id: "h1", approved: false }),
        buildHighlight({ id: "h2", approved: false }),
        buildHighlight({ id: "h3", approved: true }),
      ],
    });

    expect(screen.getByText(/2 of these are still drafts/)).toBeInTheDocument();
  });

  it("says nothing about publishing when everything is approved", async () => {
    await renderPanel({
      isGm: true,
      highlights: [buildHighlight({ approved: true })],
    });

    expect(screen.queryByText(/still a draft/)).not.toBeInTheDocument();
    expect(screen.queryByText(/still drafts/)).not.toBeInTheDocument();
  });

  it("does not show edit/delete controls for a non-GM member", async () => {
    await renderPanel({ isGm: false, highlights: [buildHighlight()] });

    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add highlight" })).not.toBeInTheDocument();
  });

  it("shows edit/delete/add controls for a GM", async () => {
    await renderPanel({ isGm: true, highlights: [buildHighlight()] });

    expect(screen.getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add highlight" })).toBeInTheDocument();
  });

  it("creates a highlight via the add form", async () => {
    const user = userEvent.setup();
    highlightsApi.createHighlight.mockResolvedValue(
      buildHighlight({ id: "hl-new", text: "A new quote appears." })
    );
    await renderPanel({ isGm: true, highlights: [] });

    await user.click(screen.getByRole("button", { name: "+ Add highlight" }));
    await user.type(screen.getByPlaceholderText("What was said…"), "A new quote appears.");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(highlightsApi.createHighlight).toHaveBeenCalledWith("session-1", expect.objectContaining({
      kind: "quote",
      text: "A new quote appears.",
    }));
    expect(await screen.findByText(/A new quote appears\./)).toBeInTheDocument();
  });

  it("edits a highlight inline", async () => {
    const user = userEvent.setup();
    highlightsApi.updateHighlight.mockResolvedValue(
      buildHighlight({ text: "Edited text." })
    );
    await renderPanel({ isGm: true, highlights: [buildHighlight()] });

    await user.click(screen.getByRole("button", { name: "Edit" }));
    const textbox = screen.getByDisplayValue("I roll to disbelieve.");
    await user.clear(textbox);
    await user.type(textbox, "Edited text.");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(highlightsApi.updateHighlight).toHaveBeenCalledWith(
      "session-1",
      "hl-1",
      expect.objectContaining({ text: "Edited text." })
    );
    expect(await screen.findByText(/Edited text\./)).toBeInTheDocument();
  });

  it("deletes a highlight after confirmation", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    highlightsApi.deleteHighlight.mockResolvedValue(null);
    await renderPanel({ isGm: true, highlights: [buildHighlight()] });

    await user.click(screen.getByRole("button", { name: "Delete" }));

    expect(highlightsApi.deleteHighlight).toHaveBeenCalledWith("session-1", "hl-1");
    expect(await screen.findByText("No highlights recorded yet.")).toBeInTheDocument();
  });

  it("surfaces a backend error from the add form", async () => {
    const user = userEvent.setup();
    highlightsApi.createHighlight.mockRejectedValue(new Error("Only the GM may do that."));
    await renderPanel({ isGm: true, highlights: [] });

    await user.click(screen.getByRole("button", { name: "+ Add highlight" }));
    await user.type(screen.getByPlaceholderText("What was said…"), "Whoops.");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByText("Only the GM may do that.")).toBeInTheDocument();
  });
});
