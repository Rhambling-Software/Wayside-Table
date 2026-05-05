import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import CampaignLore from "./CampaignLore.jsx";
import * as campaignsApi from "../api/campaigns.js";

let mockUser = { id: "user-1", display_name: "GM", is_admin: false };

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useParams: () => ({ id: "campaign-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/campaigns.js", () => ({
  approveLoreEntry: vi.fn(),
  createLoreEntry: vi.fn(),
  deleteLoreEntry: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreProposals: vi.fn(),
  fetchLoreVersions: vi.fn(),
  fetchMembers: vi.fn(),
  updateLoreEntry: vi.fn(),
}));

function buildCampaign(overrides = {}) {
  return { id: "campaign-1", name: "Dragon's Fall", ...overrides };
}

function buildEntry(overrides = {}) {
  return {
    id: "entry-1",
    entry_type: "npc",
    title: "Mira the Merchant",
    pronouns: "she/her",
    body: "A shrewd trader from the capital.",
    linked_session_id: null,
    ...overrides,
  };
}

function buildProposal(overrides = {}) {
  return {
    id: "proposal-1",
    entry_type: "settlement",
    title: "Ashford",
    pronouns: null,
    body: "A small village near the forest.",
    proposed_for_entry_id: null,
    ...overrides,
  };
}

async function renderPage({ asGm = true, entries = [], proposals = [] } = {}) {
  campaignsApi.fetchCampaign.mockResolvedValue(buildCampaign());
  campaignsApi.fetchLoreEntries.mockResolvedValue(entries);
  campaignsApi.fetchMembers.mockResolvedValue([
    { user_id: "user-1", role: asGm ? "gm" : "player", display_name: "User" },
  ]);
  campaignsApi.fetchLoreProposals.mockResolvedValue(proposals);

  await act(async () => {
    render(
      <MemoryRouter>
        <CampaignLore />
      </MemoryRouter>
    );
  });
}

describe("CampaignLore", () => {
  beforeEach(() => {
    mockUser = { id: "user-1", display_name: "GM", is_admin: false };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  // ── Page rendering ─────────────────────────────────────────────────────────

  it("renders the Wiki heading", async () => {
    await renderPage();

    expect(await screen.findByText("Wiki")).toBeInTheDocument();
  });

  it("shows the campaign name as the back link", async () => {
    await renderPage();

    expect(await screen.findByText(/Dragon's Fall/)).toBeInTheDocument();
  });

  it("shows an empty state message when there are no entries", async () => {
    await renderPage();

    expect(
      await screen.findByText(/No lore entries yet/)
    ).toBeInTheDocument();
  });

  it("shows a load error when the API fails", async () => {
    campaignsApi.fetchCampaign.mockRejectedValue(new Error("Network error"));
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
    campaignsApi.fetchMembers.mockResolvedValue([]);

    await act(async () => {
      render(<MemoryRouter><CampaignLore /></MemoryRouter>);
    });

    expect(await screen.findByText("Network error")).toBeInTheDocument();
  });

  // ── Entry display ──────────────────────────────────────────────────────────

  it("lists lore entry titles", async () => {
    await renderPage({ entries: [buildEntry()] });

    expect(await screen.findByText("Mira the Merchant")).toBeInTheDocument();
  });

  it("shows NPC pronouns on entry rows", async () => {
    await renderPage({ entries: [buildEntry()] });

    expect(await screen.findByText("(she/her)")).toBeInTheDocument();
  });

  it("shows entry body text after expanding the entry", async () => {
    const user = userEvent.setup();
    await renderPage({ entries: [buildEntry()] });

    await user.click(await screen.findByText("Mira the Merchant"));

    expect(await screen.findByText("A shrewd trader from the capital.")).toBeInTheDocument();
  });

  // ── GM controls ────────────────────────────────────────────────────────────

  it("shows the New entry button for GMs", async () => {
    await renderPage({ asGm: true });

    expect(await screen.findByRole("button", { name: "+ New entry" })).toBeInTheDocument();
  });

  it("hides the New entry button for players", async () => {
    await renderPage({ asGm: false });

    await screen.findByText(/No lore entries yet/);
    expect(screen.queryByRole("button", { name: "+ New entry" })).not.toBeInTheDocument();
  });

  it("shows the create form when New entry is clicked", async () => {
    const user = userEvent.setup();
    await renderPage({ asGm: true });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));

    expect(await screen.findByText("New lore entry")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create" })).toBeInTheDocument();
  });

  it("calls createLoreEntry and adds the entry to the list", async () => {
    const user = userEvent.setup();
    const created = buildEntry({ id: "entry-2", title: "Thorin Ironveil" });
    campaignsApi.createLoreEntry.mockResolvedValue(created);

    await renderPage({ asGm: true });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Thorin Ironveil");
    await user.type(screen.getByPlaceholderText("Describe this entry…"), "A dwarven smith.");
    await user.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => {
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith(
        "campaign-1",
        expect.objectContaining({ title: "Thorin Ironveil" })
      );
    });
    expect(await screen.findByText("Thorin Ironveil")).toBeInTheDocument();
  });

  it("shows create error when createLoreEntry fails", async () => {
    const user = userEvent.setup();
    campaignsApi.createLoreEntry.mockRejectedValue(new Error("Title already exists"));

    await renderPage({ asGm: true });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Duplicate");
    await user.type(screen.getByPlaceholderText("Describe this entry…"), "Body text.");
    await user.click(screen.getByRole("button", { name: "Create" }));

    expect(await screen.findByText("Title already exists")).toBeInTheDocument();
  });

  it("shows link suggestions only after refresh and supports apply all in create form", async () => {
    const user = userEvent.setup();
    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "target-1",
          title: "Captain Zara",
          entry_type: "npc",
          aliases: [{ alias: "Zara Vale" }],
        }),
        buildEntry({
          id: "target-2",
          title: "Silver Court",
          entry_type: "organization",
          pronouns: null,
          aliases: [],
        }),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Session Notes");
    await user.type(
      screen.getByPlaceholderText(/Describe this entry/),
      "Zara Vale met Silver Court."
    );

    expect(screen.queryByText("Link suggestions")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));
    expect(await screen.findByText("Link suggestions")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Apply all" }));

    expect(screen.getByPlaceholderText(/Describe this entry/)).toHaveValue(
      "[[Captain Zara]] met [[Silver Court]]."
    );
    expect(screen.queryByText("Link suggestions")).not.toBeInTheDocument();
  });

  it("applies only one occurrence when Apply is used in create form", async () => {
    const user = userEvent.setup();
    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "target-1",
          title: "Silver Court",
          entry_type: "organization",
          pronouns: null,
          aliases: [],
        }),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Session Notes");
    await user.type(
      screen.getByPlaceholderText(/Describe this entry/),
      "Silver Court met Silver Court."
    );
    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));

    const applyButtons = await screen.findAllByRole("button", { name: "Apply" });
    await user.click(applyButtons[0]);

    expect(screen.getByPlaceholderText(/Describe this entry/)).toHaveValue(
      "[[Silver Court]] met Silver Court."
    );
  });

  it("clears stale create suggestions after the body changes", async () => {
    const user = userEvent.setup();
    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "target-1",
          title: "Silver Court",
          entry_type: "organization",
          pronouns: null,
          aliases: [],
        }),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Session Notes");
    const bodyField = screen.getByPlaceholderText(/Describe this entry/);
    await user.type(bodyField, "Silver Court met the party.");
    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));

    expect(await screen.findByText("Link suggestions")).toBeInTheDocument();

    await user.type(bodyField, " Later they left.");

    expect(screen.queryByText("Link suggestions")).not.toBeInTheDocument();
  });

  it("dismisses one suggestion for the current session in create form", async () => {
    const user = userEvent.setup();
    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "target-1",
          title: "Silver Court",
          entry_type: "organization",
          pronouns: null,
          aliases: [],
        }),
        buildEntry({
          id: "target-2",
          title: "Captain Zara",
          entry_type: "npc",
          aliases: [{ alias: "Zara Vale" }],
        }),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Session Notes");
    await user.type(
      screen.getByPlaceholderText(/Describe this entry/),
      "Silver Court and Zara Vale."
    );
    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));

    expect(await screen.findByText(/"Silver Court" to Silver Court/)).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: "Dismiss" })[0]);

    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));

    expect(screen.queryByText(/"Silver Court" to Silver Court/)).not.toBeInTheDocument();
    expect(await screen.findByText(/"Zara Vale" to Captain Zara/)).toBeInTheDocument();
  });

  it("refreshes and applies suggestions in edit form", async () => {
    const user = userEvent.setup();
    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "entry-1",
          title: "Field Log",
          body: "Silver Court and Zara Vale.",
          entry_type: "document",
          pronouns: null,
        }),
        buildEntry({
          id: "target-1",
          title: "Silver Court",
          entry_type: "organization",
          pronouns: null,
          aliases: [],
        }),
        buildEntry({
          id: "target-2",
          title: "Captain Zara",
          entry_type: "npc",
          aliases: [{ alias: "Zara Vale" }],
        }),
      ],
    });

    await user.click(await screen.findByText("Field Log"));
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));
    expect(await screen.findByText("Link suggestions")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Apply all" }));
    expect(screen.getByDisplayValue("[[Silver Court]] and [[Captain Zara]].")).toBeInTheDocument();
  });

  it("saves rewritten create body after applying link suggestions", async () => {
    const user = userEvent.setup();
    campaignsApi.createLoreEntry.mockResolvedValue(buildEntry({ id: "entry-2", title: "Session Notes" }));

    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "target-1",
          title: "Captain Zara",
          entry_type: "npc",
          aliases: [{ alias: "Zara Vale" }],
        }),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "+ New entry" }));
    await user.type(screen.getByPlaceholderText("Entry title"), "Session Notes");
    await user.type(screen.getByPlaceholderText(/Describe this entry/), "Zara Vale returned.");
    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));
    await user.click(await screen.findByRole("button", { name: "Apply all" }));
    await user.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => {
      expect(campaignsApi.createLoreEntry).toHaveBeenCalledWith(
        "campaign-1",
        expect.objectContaining({ body: "[[Captain Zara]] returned." })
      );
    });
  });

  it("shows Edit and Delete buttons for GM when an entry is expanded", async () => {
    const user = userEvent.setup();
    await renderPage({ asGm: true, entries: [buildEntry()] });

    await user.click(await screen.findByText("Mira the Merchant"));

    expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("hides Edit and Delete buttons for players", async () => {
    const user = userEvent.setup();
    await renderPage({ asGm: false, entries: [buildEntry()] });

    await user.click(await screen.findByText("Mira the Merchant"));

    await screen.findByText("A shrewd trader from the capital.");
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("calls updateLoreEntry when the edit form is saved", async () => {
    const user = userEvent.setup();
    const updated = buildEntry({ title: "Mira the Merchant", body: "Updated body." });
    campaignsApi.updateLoreEntry.mockResolvedValue(updated);

    await renderPage({ asGm: true, entries: [buildEntry()] });

    await user.click(await screen.findByText("Mira the Merchant"));
    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const bodyField = screen.getByDisplayValue("A shrewd trader from the capital.");
    await user.clear(bodyField);
    await user.type(bodyField, "Updated body.");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(campaignsApi.updateLoreEntry).toHaveBeenCalledWith(
        "campaign-1",
        "entry-1",
        expect.objectContaining({ body: "Updated body." })
      );
    });
  });

  it("saves rewritten edit body after applying link suggestions", async () => {
    const user = userEvent.setup();
    campaignsApi.updateLoreEntry.mockResolvedValue(
      buildEntry({
        id: "entry-1",
        title: "Field Log",
        entry_type: "document",
        pronouns: null,
        body: "[[Silver Court]] watched.",
      })
    );

    await renderPage({
      asGm: true,
      entries: [
        buildEntry({
          id: "entry-1",
          title: "Field Log",
          body: "Silver Court watched.",
          entry_type: "document",
          pronouns: null,
        }),
        buildEntry({
          id: "target-1",
          title: "Silver Court",
          entry_type: "organization",
          pronouns: null,
          aliases: [],
        }),
      ],
    });

    await user.click(await screen.findByText("Field Log"));
    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(screen.getByRole("button", { name: "Refresh link suggestions" }));
    await user.click(await screen.findByRole("button", { name: "Apply all" }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(campaignsApi.updateLoreEntry).toHaveBeenCalledWith(
        "campaign-1",
        "entry-1",
        expect.objectContaining({ body: "[[Silver Court]] watched." })
      );
    });
  });

  // ── Bot proposals ──────────────────────────────────────────────────────────

  it("shows the Bot Proposals section when proposals exist (GM only)", async () => {
    await renderPage({ asGm: true, proposals: [buildProposal()] });

    expect(await screen.findByText("Bot Proposals")).toBeInTheDocument();
    expect(screen.getByText("Ashford")).toBeInTheDocument();
  });

  it("hides Bot Proposals section for players even if proposals exist", async () => {
    await renderPage({ asGm: false, proposals: [buildProposal()] });

    await screen.findByText(/No lore entries yet/);
    expect(screen.queryByText("Bot Proposals")).not.toBeInTheDocument();
  });

  it("calls approveLoreEntry when Approve is clicked", async () => {
    const user = userEvent.setup();
    const approved = buildEntry({ id: "proposal-1", entry_type: "settlement", title: "Ashford", body: "A small village near the forest." });
    campaignsApi.approveLoreEntry.mockResolvedValue(approved);

    await renderPage({ asGm: true, proposals: [buildProposal()] });

    await user.click(await screen.findByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(campaignsApi.approveLoreEntry).toHaveBeenCalledWith("campaign-1", "proposal-1");
    });
    // Proposal removed from queue after approval
    expect(screen.queryByText("Bot Proposals")).not.toBeInTheDocument();
  });

  it("calls deleteLoreEntry when Discard is clicked (confirmed)", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    campaignsApi.deleteLoreEntry.mockResolvedValue({});

    await renderPage({ asGm: true, proposals: [buildProposal()] });

    await user.click(await screen.findByRole("button", { name: "Discard" }));

    await waitFor(() => {
      expect(campaignsApi.deleteLoreEntry).toHaveBeenCalledWith("campaign-1", "proposal-1");
    });
  });

  // ── Search and filter ──────────────────────────────────────────────────────

  it("filters entries by search term", async () => {
    const user = userEvent.setup();
    await renderPage({
      entries: [
        buildEntry({ id: "e1", title: "Mira the Merchant" }),
        buildEntry({ id: "e2", title: "Thornwick Keep", entry_type: "settlement", pronouns: null }),
      ],
    });

    await user.type(
      await screen.findByPlaceholderText("Search titles and content…"),
      "Thornwick"
    );

    expect(await screen.findByText("Thornwick Keep")).toBeInTheDocument();
    expect(screen.queryByText("Mira the Merchant")).not.toBeInTheDocument();
  });

  it("filters entries by type filter button", async () => {
    const user = userEvent.setup();
    await renderPage({
      entries: [
        buildEntry({ id: "e1", title: "Mira the Merchant", entry_type: "npc" }),
        buildEntry({ id: "e2", title: "Thornwick Keep", entry_type: "settlement", pronouns: null }),
      ],
    });

    // Wait for entries to load, then click the Settlement filter pill.
    // Use findAllByRole in case the type filter bar renders multiple matches,
    // and pick the one that includes the entry count "(1)" in its text.
    await screen.findByText("Mira the Merchant");
    const allSettlementBtns = screen.getAllByRole("button", { name: /settlement/i });
    const pill = allSettlementBtns.find((el) => /\(\d+\)/.test(el.textContent));
    await user.click(pill);

    expect(await screen.findByText("Thornwick Keep")).toBeInTheDocument();
    expect(screen.queryByText("Mira the Merchant")).not.toBeInTheDocument();
  });
});
