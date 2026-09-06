/**
 * Tests for the suggested-wiki-updates queue (#385).
 *
 * The queue's four actions used to share one shape of bug: no busy state (so a
 * double-click fired twice), a native `alert()` on failure (the only one in the
 * product), and — for approve — a single button that either wrote the article
 * or navigated to a merge review depending on a field the GM could not see.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import WikiProposals from "./WikiProposals.jsx";
import * as campaignsApi from "../api/campaigns.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", is_admin: false, display_name: "GM" };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreProposals: vi.fn(),
  updateLoreEntry: vi.fn(),
  deleteLoreEntry: vi.fn(),
  approveLoreEntry: vi.fn(),
  startLoreDraft: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
  deleteRelationship: vi.fn(),
  approveRelationship: vi.fn(),
}));

const GM = [{ user_id: "user-1", role: "gm", display_name: "GM" }];

const EXISTING = {
  id: "entry-1",
  entry_type: "npc",
  title: "Mira the Merchant",
  body: "A trader.",
};

function newEntryProposal(overrides = {}) {
  return {
    id: "prop-new",
    entry_type: "npc",
    title: "Bram the Smith",
    pronouns: "he/him",
    body: "Runs the forge on the north road.",
    proposed_for_entry_id: null,
    ...overrides,
  };
}

function updateProposal(overrides = {}) {
  return newEntryProposal({
    id: "prop-update",
    title: "Mira the Merchant",
    body: "Also sells maps now.",
    proposed_for_entry_id: "entry-1",
    ...overrides,
  });
}

/** A promise this test controls, for asserting in-flight states. */
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

async function renderQueue({
  members = GM,
  entries = [EXISTING],
  proposals = [],
  relProposals = [],
} = {}) {
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchMembers.mockResolvedValue(members);
  campaignsApi.fetchLoreEntries.mockResolvedValue(entries);
  campaignsApi.fetchLoreProposals.mockResolvedValue(proposals);
  campaignsApi.fetchRelationshipProposals.mockResolvedValue(relProposals);

  render(
    <MemoryRouter>
      <WikiProposals />
    </MemoryRouter>
  );
  await screen.findByRole("heading", { name: /suggested wiki updates/i });
}

describe("WikiProposals — the destination is named before the click (#385)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("offers plain Approve for a suggestion that creates a new article", async () => {
    await renderQueue({ proposals: [newEntryProposal()] });

    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /review merge/i })).not.toBeInTheDocument();
  });

  it("offers 'Review merge…' — not Approve — for a suggestion that changes an article", async () => {
    await renderQueue({ proposals: [updateProposal()] });

    expect(screen.getByRole("button", { name: "Review merge…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("says the suggestion will be merged, not appended", async () => {
    await renderQueue({ proposals: [updateProposal()] });

    expect(screen.getByText(/will be merged into/i)).toBeInTheDocument();
    expect(screen.queryByText(/will be appended to/i)).not.toBeInTheDocument();
  });

  it("starts the merge draft and goes to the review page", async () => {
    campaignsApi.startLoreDraft.mockResolvedValue({ id: "draft-1" });
    await renderQueue({ proposals: [updateProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Review merge…" }));

    await waitFor(() =>
      expect(campaignsApi.startLoreDraft).toHaveBeenCalledWith("campaign-1", "entry-1", {
        sourceProposalId: "prop-update",
      }),
    );
    expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1/wiki/entry-1/draft");
  });
});

describe("WikiProposals — approving says what happened (#385)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("confirms a direct approve and links to the article it made", async () => {
    campaignsApi.approveLoreEntry.mockResolvedValue({
      id: "entry-9",
      entry_type: "npc",
      title: "Bram the Smith",
    });
    await renderQueue({ proposals: [newEntryProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText(/Added .Bram the Smith. to the wiki/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View article" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-9",
    );
  });
});

describe("WikiProposals — busy states and inline failures (#385)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });
  afterEach(() => vi.clearAllMocks());

  it("disables the row while approving, so a double-click cannot approve twice", async () => {
    const pending = deferred();
    campaignsApi.approveLoreEntry.mockReturnValue(pending.promise);
    await renderQueue({ proposals: [newEntryProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));

    const busyButton = await screen.findByRole("button", { name: "Approving…" });
    expect(busyButton).toBeDisabled();
    expect(screen.getByRole("button", { name: "Discard" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Edit" })).toBeDisabled();

    await userEvent.click(busyButton);
    expect(campaignsApi.approveLoreEntry).toHaveBeenCalledTimes(1);

    pending.resolve({ id: "entry-9", entry_type: "npc", title: "Bram the Smith" });
    await screen.findByText(/Added .Bram the Smith. to the wiki/);
  });

  it("reports a failed approve on the row, not in an alert()", async () => {
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
    campaignsApi.approveLoreEntry.mockRejectedValue(new Error("Entry no longer exists"));
    await renderQueue({ proposals: [newEntryProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText("Entry no longer exists")).toBeInTheDocument();
    expect(alertSpy).not.toHaveBeenCalled();
    // The suggestion is still there to retry.
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
    alertSpy.mockRestore();
  });

  it("reports a failed discard on the row", async () => {
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    campaignsApi.deleteLoreEntry.mockRejectedValue(new Error("Already gone"));
    await renderQueue({ proposals: [newEntryProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Discard" }));

    expect(await screen.findByText("Already gone")).toBeInTheDocument();
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
    confirmSpy.mockRestore();
  });

  it("gives the relationship actions the same busy state and inline errors", async () => {
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
    const pending = deferred();
    campaignsApi.approveRelationship.mockReturnValue(pending.promise);
    await renderQueue({
      entries: [EXISTING, { id: "entry-2", entry_type: "npc", title: "Bram the Smith" }],
      relProposals: [
        {
          id: "rel-1",
          from_entry_id: "entry-1",
          to_entry_id: "entry-2",
          relation_label: "trades with",
          inverse_label: null,
        },
      ],
    });

    await userEvent.click(screen.getByRole("button", { name: "Approve" }));

    const busyButton = await screen.findByRole("button", { name: "Approving…" });
    expect(busyButton).toBeDisabled();
    expect(screen.getByRole("button", { name: "Discard" })).toBeDisabled();

    pending.reject(new Error("Both ends must exist"));

    expect(await screen.findByText("Both ends must exist")).toBeInTheDocument();
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("does not call the API at all when a discard is refused", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    await renderQueue({ proposals: [newEntryProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Discard" }));

    expect(campaignsApi.deleteLoreEntry).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it("keeps a merge suggestion's row error beside that row", async () => {
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
    campaignsApi.startLoreDraft.mockRejectedValue(new Error("A draft is already open"));
    await renderQueue({ proposals: [updateProposal()] });

    await userEvent.click(screen.getByRole("button", { name: "Review merge…" }));

    const row = (await screen.findByText("A draft is already open")).closest("div.rounded-lg");
    expect(within(row).getByText(/will be merged into/i)).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  // #382 — "GM access only." on an otherwise empty page, with no way onward.
  it("tells a player what this page is, and gives them somewhere to go", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "someone-else", role: "gm", display_name: "GM" },
      { user_id: "user-1", role: "player", display_name: "Player" },
    ]);
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
    campaignsApi.fetchLoreProposals.mockResolvedValue([]);
    campaignsApi.fetchRelationshipProposals.mockResolvedValue([]);

    render(
      <MemoryRouter>
        <WikiProposals />
      </MemoryRouter>
    );

    expect(
      await screen.findByText("Suggested wiki updates are reviewed by the GM."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the wiki" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki",
    );
    expect(screen.getByRole("link", { name: "Back to dashboard" })).toBeInTheDocument();
  });
});
