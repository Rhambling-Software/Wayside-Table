import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import NpcVoiceGenerator from "./NpcVoiceGenerator.jsx";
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

const ENTRIES = [
  { id: "npc-1", title: "Corin Blackwater", entry_type: "npc" },
  { id: "loc-1", title: "The Drowned Docks", entry_type: "settlement" },
];

const RESULT = {
  id: "res-1",
  tool_id: "npc_voice",
  status: "ready",
  error: null,
  output: {
    cues: [
      "Speaks in clipped, transactional sentences",
      "Taps two fingers on the table when impatient",
    ],
  },
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <NpcVoiceGenerator campaignId="c1" />
    </MemoryRouter>,
  );
}

describe("NpcVoiceGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows a message when there are no npc entries", async () => {
    campaignsApi.fetchLoreEntries.mockResolvedValue([ENTRIES[1]]);
    renderPanel();

    expect(
      await screen.findByText("No NPC wiki entries yet — create one first."),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("NPC")).not.toBeInTheDocument();
  });

  it("renders only npc entries in the picker", async () => {
    campaignsApi.fetchLoreEntries.mockResolvedValue(ENTRIES);
    renderPanel();

    const select = await screen.findByLabelText("NPC");
    expect(screen.getByText("Corin Blackwater")).toBeInTheDocument();
    expect(screen.queryByText("The Drowned Docks")).not.toBeInTheDocument();
    expect(select).toHaveValue("npc-1");
  });

  it("generates cues for the selected NPC and shows the result actions", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue(ENTRIES);
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await screen.findByLabelText("NPC");
    await user.click(screen.getByRole("button", { name: "Generate cues" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "npc_voice", {
        entry_id: "npc-1",
      }),
    );

    expect(await screen.findByText(RESULT.output.cues[0])).toBeInTheDocument();
    expect(screen.getByText(RESULT.output.cues[1])).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save as lore entry" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Append to entry" })).toBeInTheDocument();
  });

  it("surfaces a failed run's error", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue(ENTRIES);
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      ...RESULT,
      status: "failed",
      error: "LLM offline",
      output: null,
    });
    renderPanel();

    await screen.findByLabelText("NPC");
    await user.click(screen.getByRole("button", { name: "Generate cues" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });
});
