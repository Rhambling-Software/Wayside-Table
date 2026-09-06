/**
 * Tests for WikiDraftReview's stat-block review surface (#130): a
 * generate_statblock draft's current_sidebar_fields rows must render with a
 * per-row visibility toggle (defaulting to gm) and persist edits through
 * patchLoreDraft. Non-statblock drafts (current_sidebar_fields null) must
 * render exactly as before.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import WikiDraftReview from "./WikiDraftReview.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as gameSystemsApi from "../api/gameSystems.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", is_admin: false, display_name: "GM" };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1", entryId: "entry-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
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
  resetLoreDraft: vi.fn(),
}));

vi.mock("../api/gameSystems.js", () => ({
  fetchGameSystemSchema: vi.fn(),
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

async function renderReview({ draft, campaign, entry: entryOverride } = {}) {
  const entry = entryOverride ?? buildEntry();
  campaignsApi.fetchCampaign.mockResolvedValue(campaign ?? { id: "campaign-1", name: "Campaign One" });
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

// ── Stuck-draft reset (#416) ────────────────────────────────────────────────

describe("WikiDraftReview — stuck-draft reset (#416)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("does not show the reset action for a ready draft", async () => {
    await renderReview({ draft: buildDraft({ status: "ready" }) });

    expect(screen.queryByRole("button", { name: "This looks stuck — reset" })).not.toBeInTheDocument();
  });

  it("shows a reset action for a generating draft and calls the API", async () => {
    const user = userEvent.setup();
    campaignsApi.resetLoreDraft.mockResolvedValue(
      buildDraft({ status: "failed", last_error: "Reset by GM" })
    );
    await renderReview({ draft: buildDraft({ status: "generating" }) });

    await user.click(await screen.findByRole("button", { name: "This looks stuck — reset" }));

    expect(campaignsApi.resetLoreDraft).toHaveBeenCalledWith("campaign-1", "entry-1", "draft-1");
  });

  it("shows the backend's detail message inline on a 409 instead of the page-level error banner", async () => {
    const user = userEvent.setup();
    campaignsApi.resetLoreDraft.mockRejectedValue(
      new Error("This draft has only been generating for 4 minutes — wait a bit longer before resetting.")
    );
    await renderReview({ draft: buildDraft({ status: "generating" }) });

    await user.click(await screen.findByRole("button", { name: "This looks stuck — reset" }));

    expect(await screen.findByText(/wait a bit longer before resetting/)).toBeInTheDocument();
  });
});

// ── convert_stats mapping review (#145) ────────────────────────────────────

const LINKED_CAMPAIGN = {
  id: "campaign-1",
  name: "Campaign One",
  game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "D&D 5e", short_name: "D&D 5e" },
};

const DND5E_SCHEMA = {
  system_key: "dnd5e",
  version: 1,
  definition: {
    npc: {
      groups: [
        {
          key: "defenses",
          label: "Defenses",
          fields: [
            { key: "armor_class", label: "Armor Class", type: "int" },
            { key: "hit_points", label: "Hit Points", type: "int" },
          ],
        },
      ],
    },
  },
};

function buildConvertDraft(overrides = {}) {
  return buildDraft({
    mode: "convert_stats",
    // Prose is seeded unchanged for this mode.
    current_body: "A trader in the market district.",
    current_sidebar_fields: null,
    current_stats: {
      system: "dnd5e",
      schema_version: 1,
      values: { armor_class: 15, hit_points: 22 },
      visibility: "gm",
    },
    current_stats_notes: [
      { key: "armor_class", confidence: "high", source: "sidebar: AC 15" },
      { key: "hit_points", confidence: "medium", source: "described as sturdy" },
    ],
    ...overrides,
  });
}

describe("WikiDraftReview — convert_stats mapping review (#145)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    gameSystemsApi.fetchGameSystemSchema.mockResolvedValue(DND5E_SCHEMA);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders the mapped stat block as an editable typed form with confidence and source", async () => {
    await renderReview({ draft: buildConvertDraft(), campaign: LINKED_CAMPAIGN });

    expect(
      await screen.findByText("Proposed stat block (mapped from existing text)")
    ).toBeInTheDocument();

    // Fields render as editable, schema-typed inputs prefilled with the mapping
    // (#213), labelled via the fetched schema.
    expect(await screen.findByText("Armor Class")).toBeInTheDocument();
    expect(screen.getByText("Hit Points")).toBeInTheDocument();
    expect(screen.getByLabelText("Armor Class")).toHaveValue(15);
    expect(screen.getByDisplayValue("22")).toBeInTheDocument();

    // Per-field provenance is still shown for review.
    expect(screen.getByText("high")).toBeInTheDocument();
    expect(screen.getByText(/sidebar: AC 15/)).toBeInTheDocument();
    expect(screen.getByText("medium")).toBeInTheDocument();

    // Prose is NOT rewritten: no editable body / "Proposed draft" column, just a
    // read-only reference panel.
    expect(screen.getByText("Article text (unchanged)")).toBeInTheDocument();
    expect(screen.queryByText("Proposed draft")).not.toBeInTheDocument();
  });

  it("autosaves an edited stat value through patchLoreDraft with current_stats", async () => {
    const user = userEvent.setup();
    const draft = buildConvertDraft();
    campaignsApi.patchLoreDraft.mockResolvedValue({
      ...draft,
      current_stats: { ...draft.current_stats, values: { armor_class: 18, hit_points: 22 } },
    });
    await renderReview({ draft, campaign: LINKED_CAMPAIGN });

    const acInput = await screen.findByLabelText("Armor Class");
    await user.clear(acInput);
    await user.type(acInput, "18");

    await waitFor(
      () => {
        expect(campaignsApi.patchLoreDraft).toHaveBeenCalledWith(
          "campaign-1",
          "entry-1",
          "draft-1",
          expect.objectContaining({
            current_stats: expect.objectContaining({
              values: expect.objectContaining({ armor_class: 18 }),
            }),
          })
        );
      },
      { timeout: 3000 }
    );
  });

  it("surfaces a server 400 when an edited stat value is rejected", async () => {
    const user = userEvent.setup();
    campaignsApi.patchLoreDraft.mockRejectedValue(
      new Error("Unknown stat field 'armor_class'")
    );
    await renderReview({ draft: buildConvertDraft(), campaign: LINKED_CAMPAIGN });

    const acInput = await screen.findByLabelText("Armor Class");
    await user.clear(acInput);
    await user.type(acInput, "18");

    expect(await screen.findByText(/Autosave failed/, {}, { timeout: 3000 })).toBeInTheDocument();
  });

  it("approves a convert_stats draft and returns to the article", async () => {
    const user = userEvent.setup();
    campaignsApi.approveLoreDraft.mockResolvedValue({});
    await renderReview({ draft: buildConvertDraft(), campaign: LINKED_CAMPAIGN });

    const approveBtn = await screen.findByRole("button", { name: "Approve stat block" });
    await user.click(approveBtn);

    await waitFor(() =>
      expect(campaignsApi.approveLoreDraft).toHaveBeenCalledWith("campaign-1", "entry-1", "draft-1")
    );
    // Append-only stats write: approve must not PATCH the (unchanged) body.
    expect(campaignsApi.patchLoreDraft).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1/wiki/entry-1")
    );
  });

  it("shows an empty-mapping message when the LLM found no stats to map", async () => {
    await renderReview({
      draft: buildConvertDraft({
        current_stats: { system: "dnd5e", schema_version: 1, values: {}, visibility: "gm" },
        current_stats_notes: [],
      }),
      campaign: LINKED_CAMPAIGN,
    });

    expect(
      await screen.findByText(/did not find any stats to map/)
    ).toBeInTheDocument();
  });
});

describe("WikiDraftReview — the draft says what it is and what approving does (#385)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  // Every non-merge, non-convert draft used to read "LLM rephrase of" and offer
  // "Approve and replace article" — including the two flows that replace
  // nothing, and the generated backstory the article page had just promised
  // would be *added*.
  const cases = [
    ["rephrase",           { mode: "rephrase" },           "LLM rephrase of",          "Approve and replace article"],
    ["expand_backstory",   { mode: "expand_backstory" },   "Generated backstory for",  "Approve and add to article"],
    ["generate_statblock", { mode: "generate_statblock" }, "Generated stat block for", "Approve stat block"],
    ["promote",            { mode: "promote" },            "Cleaned-up article for",   "Approve and replace article"],
    [
      "merge",
      { mode: "merge", source_proposal_id: "prop-1" },
      "Merging a suggestion into",
      "Approve merged article",
    ],
    [
      "a pre-#130 merge draft whose mode defaulted to rephrase",
      { mode: "rephrase", source_proposal_id: "prop-1" },
      "Merging a suggestion into",
      "Approve merged article",
    ],
  ];

  it.each(cases)("labels %s and names its approve button", async (_name, overrides, label, approve) => {
    await renderReview({ draft: buildDraft(overrides) });

    expect(screen.getByText(label)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: approve })).toBeInTheDocument();
  });

  it("promises an append for a backstory draft, matching the article page's wording", async () => {
    await renderReview({ draft: buildDraft({ mode: "expand_backstory" }) });

    expect(screen.getByText(/nothing has been taken out/i)).toBeInTheDocument();
    expect(screen.queryByText(/approve it to replace the article/i)).not.toBeInTheDocument();
  });

  it("says a stat-block draft leaves the article text alone", async () => {
    await renderReview({ draft: buildDraft({ mode: "generate_statblock" }) });

    expect(screen.getByText(/the article's text is not rewritten/i)).toBeInTheDocument();
  });

  it("tells the GM a merge draft is the whole article, not just the new part", async () => {
    await renderReview({ draft: buildDraft({ mode: "merge", source_proposal_id: "prop-1" }) });

    expect(screen.getByText(/the whole article, not just the new part/i)).toBeInTheDocument();
  });
});

describe("WikiDraftReview — the generation poll gives up honestly (#395)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it("says a poll failed instead of swallowing everything that is not a 404", async () => {
    await renderReview({ draft: buildDraft({ status: "generating" }) });
    campaignsApi.fetchLoreDraft.mockRejectedValue(new Error("500 Internal Server Error"));

    expect(
      await screen.findByText(/couldn't check on the draft/i, {}, { timeout: 20000 })
    ).toBeInTheDocument();
    expect(screen.getByText(/500 Internal Server Error/)).toBeInTheDocument();
    // It has not given up yet — it is still saying the LLM is working.
    expect(screen.getByText("The LLM is working on this draft.")).toBeInTheDocument();
  }, 30000);

  it("recovers when the GM checks again", async () => {
    await renderReview({ draft: buildDraft({ status: "generating" }) });
    campaignsApi.fetchLoreDraft.mockRejectedValue(new Error("500 Internal Server Error"));
    await screen.findByText(/couldn't check on the draft/i, {}, { timeout: 20000 });

    campaignsApi.fetchLoreDraft.mockResolvedValue(buildDraft({ status: "ready" }));
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));

    expect(
      await screen.findByRole("button", { name: "Approve and replace article" })
    ).toBeInTheDocument();
    expect(screen.queryByText(/couldn't check on the draft/i)).not.toBeInTheDocument();
  }, 30000);

  // Only Date is faked: setInterval stays real so the poll (and
  // testing-library's own waiting) behave normally, while the clock can jump
  // past the give-up deadline.
  it("stops claiming the draft is generating once it has waited too long", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    await renderReview({ draft: buildDraft({ status: "generating" }) });

    // The poll's deadline is `Date.now()` captured when its effect mounts, and
    // a passive effect can flush *after* renderReview has resolved on a slow
    // runner. Jumping the clock before that point makes the deadline
    // unreachable: the effect then starts at the jumped time and nothing is
    // ever "over 3 minutes". So wait for the first real poll tick, which
    // proves the deadline exists, and only then move the clock. Widening the
    // final wait (the previous fix for this flake) could never close that gap.
    const pollsBefore = campaignsApi.fetchLoreDraft.mock.calls.length;
    await waitFor(
      () => expect(campaignsApi.fetchLoreDraft.mock.calls.length).toBeGreaterThan(pollsBefore),
      { timeout: 10000 }
    );

    vi.setSystemTime(Date.now() + 10 * 60 * 1000);

    // The give-up check runs on the next real 2 s interval tick.
    expect(
      await screen.findByText(/this page has stopped waiting/i, {}, { timeout: 20000 })
    ).toBeInTheDocument();
    expect(screen.getByText(/no longer refreshing itself/i)).toBeInTheDocument();
    expect(screen.queryByText("Generating draft…")).not.toBeInTheDocument();
  }, 30000);
});

// #382 — "Only the GM can review wiki drafts." and nothing else on the page.
describe("WikiDraftReview — the blocked state has a way out (#382)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "player-9", is_admin: false, display_name: "Player" };
  });
  afterEach(() => vi.clearAllMocks());

  it("says what a draft is and links back to the article and the wiki", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
    campaignsApi.fetchLoreEntry.mockResolvedValue({
      entry: buildEntry(),
      relationships: [],
      sessions: [],
    });
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "player-9", role: "player", display_name: "Player" },
    ]);
    campaignsApi.fetchLoreDraft.mockResolvedValue(null);

    render(
      <MemoryRouter>
        <WikiDraftReview />
      </MemoryRouter>
    );

    expect(
      await screen.findByText("Only the GM can review a wiki draft."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the article" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1",
    );
    expect(screen.getByRole("link", { name: "Back to the wiki" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to dashboard" })).toBeInTheDocument();
  });
});
