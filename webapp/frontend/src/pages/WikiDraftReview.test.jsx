/**
 * Tests for WikiDraftReview's stat-block review surface (#130): a
 * generate_statblock draft's current_sidebar_fields rows must render with a
 * per-row visibility toggle (defaulting to gm) and persist edits through
 * patchLoreDraft. Non-statblock drafts (current_sidebar_fields null) must
 * render exactly as before.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import WikiDraftReview from "./WikiDraftReview.jsx";
import * as campaignsApi from "../api/campaigns.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", is_admin: false, display_name: "GM" };

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1", entryId: "entry-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/sessions.js", () => ({
  fetchSessions: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchMilestones: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreOwners: vi.fn(),
  fetchLoreVersions: vi.fn(),
  createRelationship: vi.fn(),
  updateRelationship: vi.fn(),
  deleteRelationship: vi.fn(),
  replaceLoreOwners: vi.fn(),
  updateLoreEntry: vi.fn(),
  deleteLoreEntry: vi.fn(),
  uploadLoreImage: vi.fn(),
  importLoreImageFromUrl: vi.fn(),
  deleteLoreImage: vi.fn(),
  fetchLoreDraft: vi.fn(),
  startLoreDraft: vi.fn(),
  patchLoreDraft: vi.fn(),
  iterateLoreDraft: vi.fn(),
  approveLoreDraft: vi.fn(),
  discardLoreDraft: vi.fn(),
}));

function buildEntry(overrides = {}) {
  return {
    id: "entry-1",
    entry_type: "npc",
    title: "Mira the Merchant",
    body: "A trader in the market district.",
    ...overrides,
  };
}

function buildDraft(overrides = {}) {
  return {
    id: "draft-1",
    status: "ready",
    mode: "rephrase",
    iteration_count: 0,
    last_error: null,
    source_proposal_id: null,
    current_title: "Mira the Merchant",
    current_pronouns: "",
    current_body: "A rewritten trader bio.",
    current_sidebar_fields: null,
    ...overrides,
  };
}

async function renderReview({ draft } = {}) {
  const entry = buildEntry();
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchLoreEntry.mockResolvedValue({ entry, relationships: [], sessions: [] });
  campaignsApi.fetchLoreEntries.mockResolvedValue([entry]);
  campaignsApi.fetchMembers.mockResolvedValue([{ user_id: "user-1", role: "gm", display_name: "GM" }]);
  campaignsApi.fetchLoreDraft.mockResolvedValue(draft ?? null);

  render(
    <MemoryRouter>
      <WikiDraftReview />
    </MemoryRouter>
  );

  await screen.findByText(entry.title);
}

describe("WikiDraftReview — stat block review (#130)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("does not render the stat block section for a plain rephrase draft", async () => {
    await renderReview({ draft: buildDraft({ current_sidebar_fields: null }) });

    expect(screen.queryByText("Proposed stat block")).not.toBeInTheDocument();
    // Existing body review still works.
    expect(screen.getByDisplayValue("A rewritten trader bio.")).toBeInTheDocument();
  });

  it("renders stat block rows with visibility defaulting to gm", async () => {
    await renderReview({
      draft: buildDraft({
        mode: "generate_statblock",
        current_sidebar_fields: [
          { label: "AC", value: "15", visibility: "gm" },
          { label: "HP", value: "22" }, // missing visibility — should default to gm
        ],
      }),
    });

    expect(await screen.findByText("Proposed stat block")).toBeInTheDocument();
    expect(screen.getByDisplayValue("AC")).toBeInTheDocument();
    expect(screen.getByDisplayValue("15")).toBeInTheDocument();
    expect(screen.getByDisplayValue("HP")).toBeInTheDocument();
    expect(screen.getByDisplayValue("22")).toBeInTheDocument();

    const visibilitySelects = screen.getAllByLabelText(/visibility/i);
    expect(visibilitySelects).toHaveLength(2);
    expect(visibilitySelects[0]).toHaveValue("gm");
    expect(visibilitySelects[1]).toHaveValue("gm");
  });

  it("persists a visibility toggle change through patchLoreDraft", async () => {
    const user = userEvent.setup();
    const draft = buildDraft({
      mode: "generate_statblock",
      current_sidebar_fields: [{ label: "AC", value: "15", visibility: "gm" }],
    });
    campaignsApi.patchLoreDraft.mockResolvedValue({
      ...draft,
      current_sidebar_fields: [{ label: "AC", value: "15", visibility: "public" }],
    });
    await renderReview({ draft });

    const visibilitySelect = await screen.findByLabelText(/visibility/i);
    await user.selectOptions(visibilitySelect, "public");

    await waitFor(() => {
      expect(campaignsApi.patchLoreDraft).toHaveBeenCalledWith(
        "campaign-1",
        "entry-1",
        "draft-1",
        expect.objectContaining({
          current_sidebar_fields: [{ label: "AC", value: "15", visibility: "public" }],
        })
      );
    }, { timeout: 3000 });
  });
});
