import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import DescriptionGenerator from "./DescriptionGenerator.jsx";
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
  tool_id: "description",
  status: "ready",
  error: null,
  output: {
    one_liner: "A drowned bell tolls beneath the waves.",
    paragraph: "You step onto the salt-rotted pier as cold mist coils around you.",
  },
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <DescriptionGenerator campaignId="c1" />
    </MemoryRouter>,
  );
}

describe("DescriptionGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  });

  it("generates and renders the one-liner and paragraph", async () => {
    const user = userEvent.setup();
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    renderPanel();

    await user.type(screen.getByLabelText("Subject"), "a haunted pier");
    await user.selectOptions(screen.getByLabelText("Tone"), "grim horror");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith(
        "c1",
        "description",
        { subject: "a haunted pier", tone: "grim horror" },
      ),
    );
    expect(await screen.findByText(RESULT.output.one_liner)).toBeInTheDocument();
    expect(screen.getByText(RESULT.output.paragraph)).toBeInTheDocument();
  });

  it("blocks generation with neither a subject nor an entry", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(
      await screen.findByText(/Enter a subject or pick a lore entry/),
    ).toBeInTheDocument();
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("sends entry_id and wires Append when an entry is picked", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchLoreEntries.mockResolvedValue([{ id: "e1", title: "Saltmarsh" }]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue(RESULT);
    campaignsApi.startAppendDraft.mockResolvedValue({ id: "d1", status: "ready" });
    renderPanel();

    await user.selectOptions(await screen.findByLabelText("Lore entry"), "e1");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith(
        "c1",
        "description",
        { entry_id: "e1" },
      ),
    );

    await user.click(await screen.findByRole("button", { name: "Append to entry" }));
    await waitFor(() =>
      expect(campaignsApi.startAppendDraft).toHaveBeenCalledWith(
        "c1",
        "e1",
        RESULT.output.paragraph,
      ),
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

    await user.type(screen.getByLabelText("Subject"), "x");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });
});
