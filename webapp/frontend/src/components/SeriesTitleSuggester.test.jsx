import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SeriesTitleSuggester from "./SeriesTitleSuggester.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as sessionsApi from "../api/sessions.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  updateSession: vi.fn(),
}));

const SERIES_SESSION = {
  id: "s1",
  title: "Weekly Game",
  status: "confirmed",
  series_id: "series-1",
  series_occurrence_date: "2026-01-14",
  confirmed_time: "2026-01-14T19:00:00Z",
};

const NON_SERIES_SESSION = {
  id: "s2",
  title: "One-off Session",
  status: "confirmed",
  series_id: null,
  series_occurrence_date: null,
};

const COMPLETED_SERIES_SESSION = {
  id: "s3",
  title: "Old Game",
  status: "completed",
  series_id: "series-1",
  series_occurrence_date: "2026-01-07",
};

const SESSIONS = [SERIES_SESSION, NON_SERIES_SESSION, COMPLETED_SERIES_SESSION];

const SUGGESTION_RESULT = {
  id: "r1",
  tool_id: "series_titles",
  status: "ready",
  error: null,
  output: {
    suggestions: [
      {
        title: "The Harvest Festival Turns Grim",
        description: "Last week's harvest celebration ended with the mayor missing.",
      },
    ],
  },
};

function renderPanel(sessions = SESSIONS) {
  return render(<SeriesTitleSuggester campaignId="c1" sessions={sessions} />);
}

describe("SeriesTitleSuggester", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders a gentle message when there are no upcoming recurring-series sessions", () => {
    renderPanel([NON_SERIES_SESSION, COMPLETED_SERIES_SESSION]);
    expect(
      screen.getByText("No upcoming recurring-series sessions to title."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Occurrence")).not.toBeInTheDocument();
  });

  it("filters the picker to only the upcoming series occurrence", () => {
    renderPanel();
    const select = screen.getByLabelText("Occurrence");
    expect(select).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Weekly Game — 2026-01-14" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "One-off Session" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("option", { name: "Old Game — 2026-01-07" }),
    ).not.toBeInTheDocument();
  });

  it("suggests titles and renders a suggestion", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(SUGGESTION_RESULT);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith(
        "c1",
        "series_titles",
        { session_id: "s1" },
      ),
    );

    expect(
      await screen.findByText("The Harvest Festival Turns Grim"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "Last week's harvest celebration ended with the mayor missing.",
      ),
    ).toBeInTheDocument();
  });

  it("uses a suggested title to update the session", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(SUGGESTION_RESULT);
    sessionsApi.updateSession.mockResolvedValue({});
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));
    await screen.findByText("The Harvest Festival Turns Grim");

    await user.click(screen.getByRole("button", { name: "Use this title" }));

    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s1", {
        title: "The Harvest Festival Turns Grim",
        description: "Last week's harvest celebration ended with the mayor missing.",
      }),
    );
    expect(
      await screen.findByText("Titled this session The Harvest Festival Turns Grim."),
    ).toBeInTheDocument();
  });

  it("shows an empty-suggestions note when output.suggestions is empty", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      id: "r2",
      tool_id: "series_titles",
      status: "ready",
      error: null,
      output: { suggestions: [] },
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));

    expect(
      await screen.findByText(
        "No suggestions yet — needs a previous summarised session. Enter a title manually below.",
      ),
    ).toBeInTheDocument();
  });

  it("surfaces a failed run's error", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      id: "r3",
      tool_id: "series_titles",
      status: "failed",
      error: "LLM offline",
      output: null,
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Suggest titles" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });

  it("saves a manually entered title and description", async () => {
    const user = userEvent.setup();
    sessionsApi.updateSession.mockResolvedValue({});
    renderPanel();

    await user.type(screen.getByLabelText("Manual title"), "The Fog Rolls In");
    await user.type(
      screen.getByLabelText("Manual description"),
      "The party wakes to find the whole town shrouded.",
    );
    await user.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s1", {
        title: "The Fog Rolls In",
        description: "The party wakes to find the whole town shrouded.",
      }),
    );
    expect(
      await screen.findByText("Titled this session The Fog Rolls In."),
    ).toBeInTheDocument();
  });

  it("guards manual save against an empty title", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Save title" }));

    expect(await screen.findByText("Give the session a title.")).toBeInTheDocument();
    expect(sessionsApi.updateSession).not.toHaveBeenCalled();
  });
});
