import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import WorkbenchResultActions from "./WorkbenchResultActions.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/campaigns.js", () => ({
  createLoreEntry: vi.fn(),
  startAppendDraft: vi.fn(),
}));

function renderActions(props = {}) {
  return render(
    <MemoryRouter>
      <WorkbenchResultActions
        campaignId="c1"
        text="You see a drowned pier."
        defaultTitle="Drowned Pier"
        {...props}
      />
    </MemoryRouter>,
  );
}

describe("WorkbenchResultActions", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("copies the text to the clipboard", async () => {
    const user = userEvent.setup();
    // Install the clipboard spy AFTER userEvent.setup(): setup() attaches its
    // own clipboard stub to the jsdom view, which would otherwise shadow ours.
    // jsdom also exposes navigator.clipboard as a getter-only property, so a
    // plain assignment throws — defineProperty (configurable) installs cleanly.
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
      writable: true,
    });
    renderActions();

    await user.click(screen.getByRole("button", { name: "Copy" }));

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith("You see a drowned pier."),
    );
    expect(await screen.findByText("Copied to clipboard.")).toBeInTheDocument();
  });

  it("saves as a new lore entry via the create endpoint", async () => {
    const user = userEvent.setup();
    campaignsApi.createLoreEntry.mockResolvedValue({ id: "e9", title: "Drowned Pier" });
    renderActions();

    await user.click(screen.getByRole("button", { name: "Save as lore entry" }));
    // The inline form prefills the title from defaultTitle.
    expect(await screen.findByLabelText("New entry title")).toHaveValue("Drowned Pier");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith("c1", {
        entry_type: "concept",
        title: "Drowned Pier",
        body: "You see a drowned pier.",
      }),
    );
    expect(await screen.findByText(/Saved "Drowned Pier"/)).toBeInTheDocument();
  });

  it("appends to the target entry as a review draft", async () => {
    const user = userEvent.setup();
    campaignsApi.startAppendDraft.mockResolvedValue({ id: "d1", status: "ready" });
    renderActions({ appendTarget: { entryId: "e1", title: "Saltmarsh" } });

    await user.click(screen.getByRole("button", { name: "Append to entry" }));

    await waitFor(() =>
      expect(campaignsApi.startAppendDraft).toHaveBeenCalledWith(
        "c1",
        "e1",
        "You see a drowned pier.",
      ),
    );
    expect(await screen.findByText(/Draft created on "Saltmarsh"/)).toBeInTheDocument();
  });

  it("hides the Append action when there is no target entry", () => {
    renderActions();
    expect(
      screen.queryByRole("button", { name: "Append to entry" }),
    ).not.toBeInTheDocument();
  });
});
