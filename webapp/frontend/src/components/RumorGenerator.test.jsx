import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import RumorGenerator from "./RumorGenerator.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";
import * as planningApi from "../api/planning.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
}));

vi.mock("../api/planning.js", () => ({
  createThread: vi.fn(),
}));

const RESULT = {
  id: "res-1",
  tool_id: "rumor",
  status: "ready",
  error: null,
  output: {
    rumors: [
      { text: "The old mill is haunted by a drowned miller.", truth: "true" },
      { text: "The mayor is secretly a doppelganger.", truth: "distorted" },
      { text: "The well water cures any disease.", truth: "false" },
    ],
  },
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <RumorGenerator campaignId="c1" />
    </MemoryRouter>,
  );
}

describe("RumorGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  });

  it("renders the count input and generate button", async () => {
    renderPanel();
    expect(await screen.findByLabelText("Count")).toHaveValue(5);
    expect(screen.getByRole("button", { name: "Generate" })).toBeInTheDocument();
  });

  it("generates with default count and renders each rumor with a truth badge", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "rumor", {
        count: 5,
      }),
    );

    expect(await screen.findByText(RESULT.output.rumors[0].text)).toBeInTheDocument();
    expect(screen.getByText("True")).toBeInTheDocument();
    expect(screen.getByText("Distorted")).toBeInTheDocument();
    expect(screen.getByText("False")).toBeInTheDocument();
  });

  it("sends a custom count and checked entry_ids", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([{ id: "e1", title: "Saltmarsh" }]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    const countInput = screen.getByLabelText("Count");
    await user.clear(countInput);
    await user.type(countInput, "8");

    await user.click(await screen.findByRole("checkbox", { name: "Saltmarsh" }));
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "rumor", {
        count: 8,
        entry_ids: ["e1"],
      }),
    );
  });

  it("adds a rumor as a plot thread", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    planningApi.createThread.mockResolvedValue({ id: "t1", title: "The old mill…" });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    const firstRumorText = await screen.findByText(RESULT.output.rumors[0].text);
    const row = firstRumorText.closest("div").parentElement;

    await user.click(within(row).getByRole("button", { name: "Add as plot thread" }));

    await waitFor(() =>
      expect(planningApi.createThread).toHaveBeenCalledWith("c1", {
        title: RESULT.output.rumors[0].text,
        notes: `Rumor (true): ${RESULT.output.rumors[0].text}`,
        status: "rumored",
        player_visible: false,
      }),
    );
    expect(await within(row).findByText("Added as a plot thread.")).toBeInTheDocument();
  });

  it("copies a rumor's text to the clipboard", async () => {
    const user = userEvent.setup();
    // Install the clipboard spy AFTER userEvent.setup() — see WorkbenchResultActions.test.jsx.
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
      writable: true,
    });
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    const secondRumorText = await screen.findByText(RESULT.output.rumors[1].text);
    const row = secondRumorText.closest("div").parentElement;

    await user.click(within(row).getByRole("button", { name: "Copy" }));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(RESULT.output.rumors[1].text),
    );
    expect(await within(row).findByText("Copied to clipboard.")).toBeInTheDocument();
  });

  it("surfaces a failed run's error", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      ...RESULT,
      status: "failed",
      error: "LLM offline",
      output: null,
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });
});
