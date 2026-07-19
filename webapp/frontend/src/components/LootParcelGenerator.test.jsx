import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import LootParcelGenerator from "./LootParcelGenerator.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";
import * as lootApi from "../api/loot.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  createLoreEntry: vi.fn(),
}));

vi.mock("../api/loot.js", () => ({
  createLoot: vi.fn(),
}));

const RESULT = {
  id: "res-1",
  tool_id: "loot_parcel",
  status: "ready",
  error: null,
  output: {
    flavor: "A glittering hoard spills across the cave floor.",
    items: [
      {
        name: "Ring of Protection",
        qty: 1,
        est_value: "500",
        currency: "gp",
        notes: "Faintly warm to the touch.",
      },
      {
        name: "Gold coins",
        qty: 200,
        est_value: "1",
        currency: "gp",
        notes: null,
      },
    ],
  },
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <LootParcelGenerator campaignId="c1" />
    </MemoryRouter>,
  );
}

describe("LootParcelGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders the source and party level inputs", async () => {
    renderPanel();
    expect(await screen.findByLabelText("Source")).toBeInTheDocument();
    expect(screen.getByLabelText("Party level")).toBeInTheDocument();
  });

  it("blocks generation with an empty source", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText(/Enter a source/)).toBeInTheDocument();
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("generates and renders flavor text and an items table, omitting blank party_level", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a young red dragon's hoard");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "loot_parcel", {
        source: "a young red dragon's hoard",
      }),
    );

    expect(await screen.findByText(RESULT.output.flavor)).toBeInTheDocument();
    expect(screen.getByText("Ring of Protection")).toBeInTheDocument();
    expect(screen.getByText("Gold coins")).toBeInTheDocument();
  });

  it("includes party_level when provided", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a merchant's stall");
    await user.type(screen.getByLabelText("Party level"), "4 players, level 6");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "loot_parcel", {
        source: "a merchant's stall",
        party_level: "4 players, level 6",
      }),
    );
  });

  it("saves an item as an artifact lore entry", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e1", title: "Ring of Protection" });
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a young red dragon's hoard");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    const itemCell = await screen.findByText("Ring of Protection");
    const row = itemCell.closest("tr");

    await user.click(within(row).getByRole("button", { name: "Save as artifact" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "artifact",
        title: "Ring of Protection",
        body: "Faintly warm to the touch.\n\nEstimated value: 500 gp",
      }),
    );
    expect(
      await within(row).findByText('Saved "Ring of Protection" as an artifact.'),
    ).toBeInTheDocument();
  });

  it("adds an item to the loot ledger", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    lootApi.createLoot.mockResolvedValue({ id: "l1", name: "Gold coins" });
    renderPanel();

    await user.type(screen.getByLabelText("Source"), "a young red dragon's hoard");
    await user.click(screen.getByRole("button", { name: "Generate" }));
    const itemCell = await screen.findByText("Gold coins");
    const row = itemCell.closest("tr");

    await user.click(within(row).getByRole("button", { name: "Add to ledger" }));

    await waitFor(() =>
      expect(lootApi.createLoot).toHaveBeenCalledWith("c1", {
        name: "Gold coins",
        qty: 200,
        est_value: "1",
        currency: "gp",
        notes: null,
      }),
    );
    expect(await within(row).findByText("Added to loot ledger.")).toBeInTheDocument();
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

    await user.type(screen.getByLabelText("Source"), "a merchant's stall");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });
});
