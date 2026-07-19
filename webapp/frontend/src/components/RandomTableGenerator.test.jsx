import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import RandomTableGenerator from "./RandomTableGenerator.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
  createLoreEntry: vi.fn(),
  startAppendDraft: vi.fn(),
}));

const RESULT = {
  id: "res-1",
  tool_id: "random_table",
  status: "ready",
  error: null,
  output: {
    die_size: 6,
    entries: [
      { roll: 1, text: "A cart overturns in the street." },
      { roll: 2, text: "A street performer draws a crowd." },
      { roll: 3, text: "Guards question a suspicious merchant." },
    ],
  },
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <RandomTableGenerator campaignId="c1" />
    </MemoryRouter>,
  );
}

describe("RandomTableGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  });

  it("renders the prompt input and die-size select with default 6", async () => {
    renderPanel();
    expect(await screen.findByLabelText("Prompt")).toBeInTheDocument();
    expect(screen.getByLabelText("Die size")).toHaveValue("6");
  });

  it("blocks generation with an empty prompt", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText(/Enter a prompt/)).toBeInTheDocument();
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("generates and renders a table with the correct params", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.type(screen.getByLabelText("Prompt"), "urban encounters");
    await user.selectOptions(screen.getByLabelText("Die size"), "12");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "random_table", {
        prompt: "urban encounters",
        die_size: 12,
      }),
    );

    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.getByText("A cart overturns in the street.")).toBeInTheDocument();
    expect(screen.getByText("Guards question a suspicious merchant.")).toBeInTheDocument();
  });

  it("sends checked entry_ids alongside the prompt", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([{ id: "e1", title: "Saltmarsh" }]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.type(screen.getByLabelText("Prompt"), "urban encounters");
    await user.click(await screen.findByRole("checkbox", { name: "Saltmarsh" }));
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "random_table", {
        prompt: "urban encounters",
        die_size: 6,
        entry_ids: ["e1"],
      }),
    );
  });

  it("saves the table as a lore entry via WorkbenchResultActions with a markdown table", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e9", title: "urban encounters" });
    renderPanel();

    await user.type(screen.getByLabelText("Prompt"), "urban encounters");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    await screen.findByRole("table");

    await user.click(screen.getByRole("button", { name: "Save as lore entry" }));
    expect(await screen.findByLabelText("New entry title")).toHaveValue("urban encounters");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "document",
        title: "urban encounters",
        body: "| Roll | Result |\n| --- | --- |\n| 1 | A cart overturns in the street. |\n| 2 | A street performer draws a crowd. |\n| 3 | Guards question a suspicious merchant. |",
      }),
    );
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

    await user.type(screen.getByLabelText("Prompt"), "urban encounters");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });
});
