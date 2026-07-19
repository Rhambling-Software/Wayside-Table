import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import InstantNpcGenerator from "./InstantNpcGenerator.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/workbench.js", () => ({
  drawWorkbenchItem: vi.fn(),
  triggerWorkbenchPrefetch: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  createLoreEntry: vi.fn(),
}));

const NPC = {
  name: "Corin Blackwater",
  pronouns: "he/him",
  occupation: "Dockside fixer",
  want: "To buy his way off the docks",
  secret: "Owes the Blacktide Guild a debt he can't repay",
  voice_cue: "Speaks in clipped, transactional sentences",
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <InstantNpcGenerator campaignId="c1" />
    </MemoryRouter>,
  );
}

describe("InstantNpcGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    workbenchApi.triggerWorkbenchPrefetch.mockResolvedValue({});
  });

  it("triggers a background prefetch on mount", async () => {
    renderPanel();

    await waitFor(() =>
      expect(workbenchApi.triggerWorkbenchPrefetch).toHaveBeenCalledWith("c1", "instant_npc"),
    );
  });

  it("draws and renders an NPC", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: NPC, cached: true });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));

    await waitFor(() =>
      expect(workbenchApi.drawWorkbenchItem).toHaveBeenCalledWith("c1", "instant_npc"),
    );
    expect(await screen.findByText(NPC.name)).toBeInTheDocument();
    expect(screen.getByText(`Wants: ${NPC.want}`)).toBeInTheDocument();
  });

  it("shows a gentle message when the pool is cold and nothing was drawn", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: null, cached: false });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));

    expect(
      await screen.findByText("No NPC available yet — try again in a moment."),
    ).toBeInTheDocument();
  });

  it("surfaces a request error (e.g. LLM not configured)", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem.mockRejectedValue(new Error("LLM not configured"));
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));

    expect(await screen.findByText("LLM not configured")).toBeInTheDocument();
  });

  it("saves the drawn NPC as a lore entry", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: NPC, cached: true });
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e1", title: NPC.name });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));
    await screen.findByText(NPC.name);

    await user.click(screen.getByRole("button", { name: "Save as lore entry" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "npc",
        title: NPC.name,
        body: expect.stringContaining("Wants: " + NPC.want),
      }),
    );
    expect(await screen.findByText(`Saved "${NPC.name}" to the wiki.`)).toBeInTheDocument();
  });

  it("draws another NPC, replacing the card", async () => {
    const user = userEvent.setup();
    workbenchApi.drawWorkbenchItem
      .mockResolvedValueOnce({ item: NPC, cached: true })
      .mockResolvedValueOnce({
        item: { ...NPC, name: "Sela Ironwood" },
        cached: true,
      });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Conjure an NPC" }));
    await screen.findByText(NPC.name);

    await user.click(screen.getByRole("button", { name: "Conjure another" }));

    expect(await screen.findByText("Sela Ironwood")).toBeInTheDocument();
    expect(screen.queryByText(NPC.name)).not.toBeInTheDocument();
  });
});
