import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import CampaignDetail from "./CampaignDetail.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as gameSystemsApi from "../api/gameSystems.js";
import * as invitesApi from "../api/invites.js";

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

vi.mock("../components/DateTimePicker.jsx", () => ({
  default: ({ value = "", onChange = () => {} }) => (
    <input
      aria-label="date-time-picker"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

vi.mock("../api/users.js", () => ({
  sendTestNotify: vi.fn(),
  // The GM-only read that decides whether the per-campaign AI panel exists at
  // all (#128). Resolved with the feature off, which is the instance default
  // and keeps this file about everything else.
  fetchInstanceSettings: vi.fn(() =>
    Promise.resolve({ allow_campaign_ai_overrides: false }),
  ),
}));

vi.mock("../api/sessions.js", () => ({
  completeSession: vi.fn(),
  createSession: vi.fn(),
  fetchMyNotes: vi.fn(),
  fetchSessions: vi.fn(),
  fetchSessionsPage: vi.fn(),
  uncancelSession: vi.fn(),
  uncompleteSession: vi.fn(),
  upsertMyNote: vi.fn(),
}));

vi.mock("../api/loot.js", () => ({
  fetchLoot: vi.fn(),
  createLoot: vi.fn(),
  updateLoot: vi.fn(),
  transferLoot: vi.fn(),
  deleteLoot: vi.fn(),
  fetchXp: vi.fn(),
  createXp: vi.fn(),
  deleteXp: vi.fn(),
  fetchGold: vi.fn(),
  createGold: vi.fn(),
  deleteGold: vi.fn(),
  fetchLedgerTotals: vi.fn(),
}));

vi.mock("../api/planning.js", () => ({
  fetchQuests: vi.fn(),
}));

vi.mock("../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(),
}));

// The GM-only content packs panel (#553). Covered in ContentPacks.test.jsx;
// here it only has to resolve, so a player's page and a GM's both render.
vi.mock("../api/contentPacks.js", () => ({
  affirmationFromError: vi.fn(() => null),
  deletePack: vi.fn(),
  disablePack: vi.fn(),
  enablePack: vi.fn(),
  exportPackUrl: vi.fn(() => "/api/campaigns/campaign-1/content-packs/p1/export"),
  fetchAffirmation: vi.fn(() =>
    Promise.resolve({ version: "2026-09", text: "I confirm…", text_sha256: "x" }),
  ),
  fetchFormats: vi.fn(() => Promise.resolve([])),
  getPack: vi.fn(),
  importCampaignPack: vi.fn(),
  importInstancePack: vi.fn(),
  importStarter: vi.fn(),
  listPacks: vi.fn(() => Promise.resolve([])),
  listStarters: vi.fn(),
}));

// Invites and join requests (#643). The panel itself is covered in
// InvitePanel.test.jsx; here the page only has to wire it up and render the
// requests waiting for approval.
vi.mock("../api/invites.js", () => ({
  listCampaignInvites: vi.fn(),
  createCampaignInvite: vi.fn(),
  revokeCampaignInvite: vi.fn(),
  setJoinApproval: vi.fn(),
  listJoinRequests: vi.fn(),
  approveJoinRequest: vi.fn(),
  declineJoinRequest: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  // Ownership (#644).
  acceptOwnershipOffer: vi.fn(),
  cancelOwnershipOffer: vi.fn(),
  declineOwnershipOffer: vi.fn(),
  fetchOwnershipOffer: vi.fn(),
  offerOwnership: vi.fn(),
  setMemberRole: vi.fn(),
  activateCharacter: vi.fn(),
  addMember: vi.fn(),
  assignUnlinkedMember: vi.fn(),
  searchNonMembers: vi.fn(),
  approveLoreEntry: vi.fn(),
  archiveCampaign: vi.fn(),
  createCharacter: vi.fn(),
  createMilestone: vi.fn(),
  createLoreEntry: vi.fn(),
  createNpc: vi.fn(),
  deleteCampaign: vi.fn(),
  deleteCharacter: vi.fn(),
  deleteLoreEntry: vi.fn(),
  deleteMilestone: vi.fn(),
  deleteNpc: vi.fn(),
  eraseMemberRecordings: vi.fn(),
  exportCampaign: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchCampaignNotes: vi.fn(),
  fetchConvertStatsQueue: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreProposals: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
  fetchLoreVersions: vi.fn(),
  fetchMembers: vi.fn(),
  fetchMilestones: vi.fn(),
  fetchUnlinkedMembers: vi.fn(),
  fetchNpcs: vi.fn(),
  fetchSessionTitleSuggestions: vi.fn(),
  fetchTranscriptionLanguages: vi.fn(),
  leaveCampaign: vi.fn(),
  regenerateSessionTitleSuggestions: vi.fn(),
  removeMember: vi.fn(),
  restoreCampaign: vi.fn(),
  startLoreDraft: vi.fn(),
  testCampaignDiscord: vi.fn(),
  updateCampaign: vi.fn(),
  updateCharacter: vi.fn(),
  updateLoreEntry: vi.fn(),
  updateMember: vi.fn(),
  updateMilestone: vi.fn(),
  updateNpc: vi.fn(),
}));

const LIVE_INVITE = {
  id: "invite-1",
  code: "ABC123",
  label: null,
  created_at: "2026-01-01T00:00:00Z",
  expires_at: new Date(Date.now() + 7 * 24 * 60 * 60 * 1000).toISOString(),
  max_uses: null,
  use_count: 0,
  is_live: true,
};

function buildCampaign(overrides = {}) {
  return {
    id: "campaign-1",
    name: "Campaign One",
    // Owned by someone other than the signed-in user unless a test says so
    // (#644), so the owner-only controls are opt-in per test.
    owner: { id: "owner-1", display_name: "Olive Owner" },
    is_owner: false,
    has_gm: true,
    game_system: "PF2e",
    game_system_ref: null,
    description: null,
    discord_webhook_url: null,
    guild_id: null,
    notification_channel_id: null,
    discord_delivery_status: null,
    join_requires_approval: false,
    timezone: null,
    reminder_offsets_minutes: null,
    vote_notification_mode: null,
    vote_auto_close_hours: null,
    recap_email_enabled: false,
    players_can_add_loot: false,
    recap_in_reminder: true,
    audio_retention_mode: null,
    audio_retention_days: null,
    transcript_retention_mode: null,
    transcript_retention_months: null,
    analytics_share_token: null,
    is_archived: false,
    archived_at: null,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

async function renderPage(
  campaignOverrides = {},
  members = [],
  loreEntries = [],
  gameSystems = [],
  convertQueue = [],
  sessionsPage = { items: [], total: 0 },
  // #375 — the suggested-wiki-updates summary row has three states, and a
  // failed read is one of them, so the harness has to be able to fail.
  {
    loreProposals = [],
    relProposals = [],
    proposalsFail = false,
    invites = [LIVE_INVITE],
    joinRequests = [],
    ownershipOffer = null,
  } = {},
) {
  campaignsApi.fetchOwnershipOffer.mockResolvedValue(ownershipOffer);
  invitesApi.listCampaignInvites.mockResolvedValue(invites);
  invitesApi.listJoinRequests.mockResolvedValue(joinRequests);
  campaignsApi.fetchCampaign.mockResolvedValue(buildCampaign(campaignOverrides));
  campaignsApi.fetchMembers.mockResolvedValue(members);
  campaignsApi.fetchUnlinkedMembers.mockResolvedValue([]);
  campaignsApi.fetchCampaignNotes.mockResolvedValue([]);
  campaignsApi.fetchConvertStatsQueue.mockResolvedValue(convertQueue);
  campaignsApi.fetchLoreEntries.mockResolvedValue(loreEntries);
  if (proposalsFail) {
    campaignsApi.fetchLoreProposals.mockRejectedValue(new Error("network down"));
    campaignsApi.fetchRelationshipProposals.mockRejectedValue(new Error("network down"));
  } else {
    campaignsApi.fetchLoreProposals.mockResolvedValue(loreProposals);
    campaignsApi.fetchRelationshipProposals.mockResolvedValue(relProposals);
  }
  campaignsApi.fetchTranscriptionLanguages.mockResolvedValue({ languages: [] });
  campaignsApi.fetchLoreVersions.mockResolvedValue([]);
  campaignsApi.fetchMilestones.mockResolvedValue([]);
  campaignsApi.fetchNpcs.mockResolvedValue([]);
  campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: [], generated_at: null });
  gameSystemsApi.fetchGameSystems.mockResolvedValue(gameSystems);

  const { fetchSessionsPage } = await import("../api/sessions.js");
  fetchSessionsPage.mockResolvedValue(sessionsPage);

  const lootApi = await import("../api/loot.js");
  lootApi.fetchLoot.mockResolvedValue([]);
  lootApi.fetchXp.mockResolvedValue([]);
  lootApi.fetchGold.mockResolvedValue([]);
  lootApi.fetchLedgerTotals.mockResolvedValue({
    xp: { party_xp: 0, per_member: {} },
    loot: { party_pool: { count: 0, qty: 0 }, per_holder: {} },
    gold: { total: "0", party_fund: "0", per_member: {} },
  });

  const planningApi = await import("../api/planning.js");
  planningApi.fetchQuests.mockResolvedValue([]);

  return render(
    <MemoryRouter>
      <CampaignDetail />
    </MemoryRouter>
  );
}

describe("CampaignDetail", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows archive and delete to the owner on active campaigns", async () => {
    await renderPage(
      { is_owner: true, owner: { id: "user-1", display_name: "GM" } },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    expect(await screen.findByRole("button", { name: "Archive" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore Campaign" })).not.toBeInTheDocument();
  });

  // #644 — archiving and deleting moved from every GM to the owner.
  it("does not show archive or delete to a GM who is not the owner", async () => {
    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    expect(await screen.findByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("shows a restore action only for admins on archived campaigns", async () => {
    mockUser = { id: "admin-1", is_admin: true, display_name: "Admin" };
    await renderPage({ is_archived: true, archived_at: "2026-04-21T22:00:00Z" }, []);

    expect(await screen.findByText("Archived campaign")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restore Campaign" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
    // The admin has the button, so telling them to go and find an admin would
    // be silly.
    expect(screen.queryByText(/instance administrator/i)).not.toBeInTheDocument();
  });

  // #382 — the banner has to say who can undo an archive. Since #644 that is
  // the owner (and an instance admin), and the owner is named.
  it("names who can undo it, for the GM who cannot", async () => {
    await renderPage(
      { is_archived: true, archived_at: "2026-04-21T22:00:00Z" },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    expect(await screen.findByText("Archived campaign")).toBeInTheDocument();
    expect(
      screen.getByText(/Restoring it takes the campaign's owner, Olive Owner, or\s+an instance administrator/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore Campaign" })).not.toBeInTheDocument();
  });

  it("gives the owner the restore action on their archived campaign", async () => {
    await renderPage(
      {
        is_archived: true,
        archived_at: "2026-04-21T22:00:00Z",
        is_owner: true,
        owner: { id: "user-1", display_name: "Player" },
      },
      [{ user_id: "user-1", role: "player", display_name: "Player" }],
    );

    expect(await screen.findByRole("button", { name: "Restore Campaign" })).toBeInTheDocument();
    expect(screen.queryByText(/Restoring it takes/)).not.toBeInTheDocument();
  });

  it("says what archiving did to the sessions already on the calendar", async () => {
    await renderPage(
      { is_archived: true, archived_at: "2026-04-21T22:00:00Z" },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    expect(
      await screen.findByText(/Scheduled sessions stay put and stop sending reminders/),
    ).toBeInTheDocument();
  });

  // ── Player-vs-GM permission differences ───────────────────────────────────

  it("hides the Archive button for players", async () => {
    await renderPage({}, [{ user_id: "user-1", role: "player", display_name: "Player" }]);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
  });

  it("shows an empty-session message tailored to players", async () => {
    const { fetchSessionsPage } = await import("../api/sessions.js");
    fetchSessionsPage.mockResolvedValue({ items: [], total: 0 });

    await renderPage({}, [{ user_id: "user-1", role: "player", display_name: "Player" }]);

    expect(await screen.findByText("No upcoming sessions.")).toBeInTheDocument();
  });

  it("shows a GM-tailored empty-session message for GMs", async () => {
    const { fetchSessionsPage } = await import("../api/sessions.js");
    fetchSessionsPage.mockResolvedValue({ items: [], total: 0 });

    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    expect(
      await screen.findByText("No upcoming sessions. Create one above.")
    ).toBeInTheDocument();
  });

  // ── Content packs panel (#553) ─────────────────────────────────────────────
  //
  // Importing content is a GM action and the API says so; a player seeing the
  // panel would be an import form that answers 403.

  it("gives the GM a content packs panel for this campaign", async () => {
    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    expect(
      await screen.findByRole("heading", { name: "Content packs" }),
    ).toBeInTheDocument();
    const packsApi = await import("../api/contentPacks.js");
    // The heading renders before the panel's effect has called listPacks. Wait
    // for the call itself: asserting at once saw no call, and the effect then
    // fired after afterEach had cleared the mocks — inside the *next* test,
    // which is the player test below and failed for a call it never made (#604).
    await waitFor(() =>
      expect(packsApi.listPacks).toHaveBeenCalledWith(
        { scope: "campaign", campaignId: "campaign-1" },
        expect.anything(),
      ),
    );
  });

  it("does not show the content packs panel to players", async () => {
    await renderPage({}, [{ user_id: "user-1", role: "player", display_name: "Player" }]);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(
      screen.queryByRole("heading", { name: "Content packs" }),
    ).not.toBeInTheDocument();
    const packsApi = await import("../api/contentPacks.js");
    expect(packsApi.listPacks).not.toHaveBeenCalled();
  });

  // ── Reversible session transitions (#416) ──────────────────────────────────

  it("shows an Undo complete action for a completed session and calls the API", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const { uncompleteSession } = await import("../api/sessions.js");
    const completedSession = {
      id: "session-1",
      title: "Old Session",
      status: "completed",
      scheduling_mode: "direct",
      confirmed_time: "2026-04-21T20:00:00Z",
    };
    uncompleteSession.mockResolvedValue({ ...completedSession, status: "confirmed" });

    await renderPage(
      {},
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
      [],
      [],
      [],
      { items: [completedSession], total: 1 },
    );

    await user.click(await screen.findByRole("button", { name: /^Completed/ }));
    await user.click(await screen.findByRole("button", { name: "Undo complete" }));

    expect(uncompleteSession).toHaveBeenCalledWith("session-1");
  });

  it("uses the dashboard wiki tab as a launcher instead of an embedded entry list", async () => {
    await renderPage(
      {},
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
      [{ id: "entry-1", entry_type: "npc", title: "Mira the Merchant", body: "Trader" }],
    );

    expect(await screen.findByText("Enter the full wiki workspace")).toBeInTheDocument();
    expect(screen.queryByText("Mira the Merchant")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ New entry" })).not.toBeInTheDocument();

    // In this tab, not a new one (#378): the wiki tab is styled like the
    // journal tab beside it, and a new window broke the back button for the
    // whole wiki subtree.
    const wikiTab = screen.getByRole("link", { name: "Wiki" });
    expect(wikiTab).toHaveAttribute("href", "/campaigns/campaign-1/wiki");
    expect(wikiTab).not.toHaveAttribute("target");

    const launcher = screen.getByRole("link", { name: "Open wiki" });
    expect(launcher).toHaveAttribute("href", "/campaigns/campaign-1/wiki");
    expect(launcher).not.toHaveAttribute("target");
  });

  it("names the prep and highlights entry points the way the rest of the app does", async () => {
    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    // Not "GM Workbench" and not "Quote Board" (#379).
    expect(await screen.findByRole("link", { name: "Prep" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/planning",
    );
    expect(screen.getByRole("link", { name: "Highlights" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/highlights",
    );
  });

  it("gives each upcoming session its own way into Prep (#374)", async () => {
    // The campaign-level Prep link lands on a picker that has already chosen a
    // session for you, and it is rarely the one whose row you were reading.
    await renderPage(
      {},
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
      [],
      [],
      [],
      {
        items: [
          {
            id: "s1",
            title: "The Salt Marsh Job",
            status: "confirmed",
            scheduling_mode: "direct",
            confirmed_time: "2026-09-17T18:00:00Z",
          },
        ],
        total: 1,
      },
    );

    expect(
      await screen.findByRole("link", { name: "Prep The Salt Marsh Job" }),
    ).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/planning?tool=session_prep&session=s1",
    );
  });

  it("does not offer players a way into Prep from a session row", async () => {
    await renderPage(
      {},
      [{ user_id: "user-1", role: "player", display_name: "Player" }],
      [],
      [],
      [],
      {
        items: [
          {
            id: "s1",
            title: "The Salt Marsh Job",
            status: "confirmed",
            scheduling_mode: "direct",
            confirmed_time: "2026-09-17T18:00:00Z",
          },
        ],
        total: 1,
      },
    );

    await screen.findByText("The Salt Marsh Job");
    expect(
      screen.queryByRole("link", { name: "Prep The Salt Marsh Job" }),
    ).not.toBeInTheDocument();
  });

  it("allows GMs to add an optional fourth reminder", async () => {
    const user = userEvent.setup();
    await renderPage(
      { reminder_offsets_minutes: [1440, 60, 15] },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    expect(screen.getByText("Reminders (up to 4)")).toBeInTheDocument();
    const addFourth = screen.getByRole("button", { name: "+ Optional fourth reminder" });
    await user.click(addFourth);

    expect(screen.getAllByText("before session")).toHaveLength(4);
    expect(screen.queryByRole("button", { name: "+ Optional fourth reminder" })).not.toBeInTheDocument();
  });

  // ── Attendance auto-fill setting (#114) ────────────────────────────────────

  it("saves the attendance auto-fill setting chosen in the campaign edit form", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({ attendance_autofill: "auto_apply" })
    );
    await renderPage(
      { attendance_autofill: "propose" },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const select = screen.getByLabelText("Attendance auto-fill");
    expect(select).toHaveValue("propose");
    await user.selectOptions(select, "auto_apply");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ attendance_autofill: "auto_apply" })
    );
  });

  // ── "Previously on…" recap-in-reminder setting (#110) ──────────────────────

  it("saves the recap-in-reminder toggle from the campaign edit form", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({ recap_in_reminder: false })
    );
    await renderPage(
      { recap_in_reminder: true },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const checkbox = screen.getByLabelText('"Previously on…" recap in reminders');
    expect(checkbox).toBeChecked();
    await user.click(checkbox);
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ recap_in_reminder: false })
    );
  });

  // ── Data retention overrides (#119) ────────────────────────────────────────

  it("saves a per-campaign audio retention override with its day count", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({ audio_retention_mode: "retain_days", audio_retention_days: 45 })
    );
    await renderPage(
      { audio_retention_mode: null, audio_retention_days: null },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const select = screen.getByLabelText("Audio retention");
    expect(select).toHaveValue("");
    expect(screen.queryByPlaceholderText("Days")).not.toBeInTheDocument();
    await user.selectOptions(select, "retain_days");
    const daysInput = screen.getByPlaceholderText("Days");
    await user.type(daysInput, "45");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ audio_retention_mode: "retain_days", audio_retention_days: 45 })
    );
  });

  it("reverts a per-campaign audio retention override back to the instance default (null)", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({ audio_retention_mode: null, audio_retention_days: null })
    );
    await renderPage(
      { audio_retention_mode: "retain_days", audio_retention_days: 10 },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const select = screen.getByLabelText("Audio retention");
    expect(select).toHaveValue("retain_days");
    expect(screen.getByPlaceholderText("Days")).toHaveValue(10);
    await user.selectOptions(select, "");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ audio_retention_mode: null, audio_retention_days: null })
    );
  });

  it("saves a per-campaign transcript retention override with its month count", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({ transcript_retention_mode: "retain_months", transcript_retention_months: 9 })
    );
    await renderPage(
      { transcript_retention_mode: null, transcript_retention_months: null },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const select = screen.getByLabelText("Transcript retention");
    expect(select).toHaveValue("");
    expect(screen.queryByPlaceholderText("Months")).not.toBeInTheDocument();
    await user.selectOptions(select, "retain_months");
    const monthsInput = screen.getByPlaceholderText("Months");
    await user.type(monthsInput, "9");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ transcript_retention_mode: "retain_months", transcript_retention_months: 9 })
    );
  });

  // ── Erase member recordings (#118) ─────────────────────────────────────────

  it("shows an Erase recordings action to the GM on player rows", async () => {
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two" },
    ]);

    await screen.findByText("Player Two");
    expect(screen.getByRole("button", { name: "Erase recordings" })).toBeInTheDocument();
  });

  it("hides the Erase recordings action for players", async () => {
    mockUser = { id: "user-2", is_admin: false, display_name: "Player Two" };
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two" },
    ]);

    await screen.findByText("Player Two");
    expect(screen.queryByRole("button", { name: "Erase recordings" })).not.toBeInTheDocument();
  });

  it("keeps the confirm button disabled until the exact display name is typed", async () => {
    const user = userEvent.setup();
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two" },
    ]);

    await user.click(await screen.findByRole("button", { name: "Erase recordings" }));

    const confirmBtn = screen.getByRole("button", { name: "Confirm erasure" });
    expect(confirmBtn).toBeDisabled();

    const input = screen.getByLabelText("Type member name to confirm erasure");
    await user.type(input, "wrong name");
    expect(confirmBtn).toBeDisabled();

    await user.clear(input);
    await user.type(input, "Player Two");
    expect(confirmBtn).toBeEnabled();
  });

  it("calls eraseMemberRecordings with the regenerate flag on confirm and shows a queued message", async () => {
    const user = userEvent.setup();
    campaignsApi.eraseMemberRecordings.mockResolvedValue({ detail: "Erasure queued" });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two" },
    ]);

    await user.click(await screen.findByRole("button", { name: "Erase recordings" }));
    await user.type(screen.getByLabelText("Type member name to confirm erasure"), "Player Two");
    await user.click(screen.getByRole("checkbox", { name: /Regenerate session summaries/ }));

    const confirmBtn = screen.getByRole("button", { name: "Confirm erasure" });
    await user.click(confirmBtn);

    expect(campaignsApi.eraseMemberRecordings).toHaveBeenCalledWith(
      "campaign-1",
      "user-2",
      { regenerate_summaries: true }
    );
    expect(await screen.findByText(/Erasure queued — it runs in the background/)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Regenerate session summaries/ })).not.toBeInTheDocument();
  });

  it("surfaces the error message when erasure fails", async () => {
    const user = userEvent.setup();
    campaignsApi.eraseMemberRecordings.mockRejectedValue(new Error("Only the GM can do this"));
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two" },
    ]);

    await user.click(await screen.findByRole("button", { name: "Erase recordings" }));
    await user.type(screen.getByLabelText("Type member name to confirm erasure"), "Player Two");
    await user.click(screen.getByRole("button", { name: "Confirm erasure" }));

    expect(await screen.findByText("Only the GM can do this")).toBeInTheDocument();
  });
});

// ── Multiple characters per player (#330) ──────────────────────────────────

function buildCharacter(overrides = {}) {
  return {
    id: "char-1",
    name: "Aria Nightshade",
    pronouns: "she/her",
    lore_entry_id: null,
    sheet_url: null,
    sheet_notes: null,
    heard_as: [],
    is_active: true,
    position: 0,
    ...overrides,
  };
}

describe("CampaignDetail - characters (#330)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
    vi.unstubAllGlobals();
  });

  it("renders a single character the same way as before the multi-character UI", async () => {
    const character = buildCharacter({ sheet_url: "https://sheets.example/aria" });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [character] },
    ]);

    await screen.findByText("Aria Nightshade");
    expect(screen.getByText(/she\/her/)).toBeInTheDocument();
    const sheetLink = screen.getByRole("link", { name: "Sheet ↗" });
    expect(sheetLink).toHaveAttribute("href", "https://sheets.example/aria");
    expect(screen.getByRole("button", { name: "Edit character" })).toBeInTheDocument();

    // No list-UI chrome (active badge, per-character Edit/Make-active) for a
    // single character — it must not be forced through the multi-character view.
    expect(screen.queryByText("Active")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Edit Aria Nightshade$/ })).not.toBeInTheDocument();
  });

  it("shows both characters and marks which one is active when a member has two", async () => {
    const active = buildCharacter({ id: "char-1", name: "Aria", pronouns: "she/her", is_active: true, position: 0 });
    const inactive = buildCharacter({ id: "char-2", name: "Ravi", pronouns: "he/him", is_active: false, position: 1 });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [active, inactive] },
    ]);

    await screen.findByText("Aria");
    expect(screen.getByText("Ravi")).toBeInTheDocument();
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  it("activates a non-active character via the activate endpoint", async () => {
    const user = userEvent.setup();
    const active = buildCharacter({ id: "char-1", name: "Aria", is_active: true, position: 0 });
    const inactive = buildCharacter({ id: "char-2", name: "Ravi", is_active: false, position: 1 });
    campaignsApi.activateCharacter.mockResolvedValue({ ...inactive, is_active: true });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [active, inactive] },
    ]);

    await screen.findByText("Ravi");
    await user.click(screen.getByRole("button", { name: "Make Ravi active" }));

    expect(campaignsApi.activateCharacter).toHaveBeenCalledWith("campaign-1", "user-1", "char-2");
  });

  it("lets a player manage only their own characters, not another member's", async () => {
    mockUser = { id: "user-2", is_admin: false, display_name: "Player Two" };
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two", characters: [buildCharacter({ id: "char-p2", name: "Zara" })] },
      { user_id: "user-3", role: "player", display_name: "Player Three", characters: [buildCharacter({ id: "char-p3", name: "Bram" })] },
    ]);

    await screen.findByText("Player Two");
    expect(screen.getAllByRole("button", { name: "Edit character" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "+ Add character" })).toHaveLength(1);
  });

  it("lets a player with no character yet set one on their own row (#383)", async () => {
    const user = userEvent.setup();
    mockUser = { id: "user-2", is_admin: false, display_name: "Player Two" };
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two" },
    ]);

    await screen.findByText("Player Two");
    // No character exists yet, so the row must not silently hide the action —
    // the player still gets a way to set their own character name.
    expect(screen.queryByRole("button", { name: "Edit character" })).not.toBeInTheDocument();
    const addButton = screen.getByRole("button", { name: "+ Add character" });

    await user.click(addButton);
    expect(await screen.findByPlaceholderText("Character name")).toBeInTheDocument();
  });

  it("shows Edit character instead once the player's own row has one", async () => {
    mockUser = { id: "user-2", is_admin: false, display_name: "Player Two" };
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two", characters: [buildCharacter({ id: "char-p2", name: "Zara" })] },
    ]);

    await screen.findByText("Zara");
    expect(screen.getByRole("button", { name: "Edit character" })).toBeInTheDocument();
  });

  it("lets a GM manage every member's characters", async () => {
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player Two", characters: [buildCharacter({ id: "char-p2", name: "Zara" })] },
      { user_id: "user-3", role: "player", display_name: "Player Three", characters: [buildCharacter({ id: "char-p3", name: "Bram" })] },
    ]);

    await screen.findByText("Player Two");
    expect(screen.getAllByRole("button", { name: "+ Add character" })).toHaveLength(3);
    expect(screen.getAllByRole("button", { name: "Edit character" })).toHaveLength(2);
  });

  it("asks for confirmation before deleting a character", async () => {
    const user = userEvent.setup();
    const character = buildCharacter();
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [character] },
    ]);

    await user.click(await screen.findByRole("button", { name: "Edit character" }));

    vi.stubGlobal("confirm", vi.fn(() => false));
    await user.click(screen.getByRole("button", { name: "Delete character" }));
    expect(campaignsApi.deleteCharacter).not.toHaveBeenCalled();

    vi.stubGlobal("confirm", vi.fn(() => true));
    await user.click(screen.getByRole("button", { name: "Delete character" }));
    expect(campaignsApi.deleteCharacter).toHaveBeenCalledWith("campaign-1", "user-1", "char-1");
  });
});

// ── "Also heard as" (#579) ─────────────────────────────────────────────────
//
// A comma-separated box on the way in, a list on the wire, and small print on
// the card. The list is what the transcription pipeline snaps names with, so
// what this really has to pin is that the two representations do not drift: a
// box that sent its raw string, or a card that could not show what was stored,
// would leave a GM unable to tell whether the correction they typed took.

describe("CampaignDetail - also heard as (#579)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
    vi.unstubAllGlobals();
  });

  it("shows the aliases on the character card", async () => {
    const character = buildCharacter({ name: "Viquilonto", heard_as: ["Vic", "Vick"] });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [character] },
    ]);

    await screen.findByText("Viquilonto");
    expect(screen.getByText("also heard as Vic, Vick")).toBeInTheDocument();
  });

  it("says nothing when nothing is listed", async () => {
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [buildCharacter()] },
    ]);

    await screen.findByText("Aria Nightshade");
    expect(screen.queryByText(/also heard as/)).not.toBeInTheDocument();
  });

  it("sends the comma-separated box as a list when creating a character", async () => {
    const user = userEvent.setup();
    campaignsApi.createCharacter.mockResolvedValue(
      buildCharacter({ id: "char-9", name: "Viquilonto", heard_as: ["Vic", "Vick"] }),
    );
    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    await user.click(await screen.findByRole("button", { name: "+ Add character" }));
    await user.type(await screen.findByPlaceholderText("Character name"), "Viquilonto");
    // Spacing and a trailing comma are what a hand-typed list actually looks
    // like, and neither may reach the API.
    await user.type(
      screen.getByPlaceholderText("Also heard as (comma-separated)"),
      " Vic ,Vick, ",
    );
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(campaignsApi.createCharacter).toHaveBeenCalled());
    const payload = campaignsApi.createCharacter.mock.calls[0].at(-1);
    expect(payload.heard_as).toEqual(["Vic", "Vick"]);
  });

  it("round-trips the stored list back into the box when editing", async () => {
    const user = userEvent.setup();
    const character = buildCharacter({ name: "Viquilonto", heard_as: ["Vic", "Vick"] });
    campaignsApi.updateCharacter.mockResolvedValue({
      ...character,
      heard_as: ["Vic", "Vick", "Nick"],
    });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [character] },
    ]);

    await screen.findByText("Viquilonto");
    await user.click(screen.getByRole("button", { name: "Edit character" }));

    const box = await screen.findByPlaceholderText("Also heard as (comma-separated)");
    expect(box).toHaveValue("Vic, Vick");

    await user.type(box, ", Nick");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(campaignsApi.updateCharacter).toHaveBeenCalled());
    const payload = campaignsApi.updateCharacter.mock.calls[0].at(-1);
    expect(payload.heard_as).toEqual(["Vic", "Vick", "Nick"]);
  });

  it("sends an empty list when the box is cleared", async () => {
    // `[]` is how the list is cleared: the backend reads a null as "not
    // changing this", so an empty box that sent nothing could never remove the
    // last alias a GM wanted rid of.
    const user = userEvent.setup();
    const character = buildCharacter({ name: "Viquilonto", heard_as: ["Vic"] });
    campaignsApi.updateCharacter.mockResolvedValue({ ...character, heard_as: [] });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [character] },
    ]);

    await screen.findByText("Viquilonto");
    await user.click(screen.getByRole("button", { name: "Edit character" }));
    await user.clear(await screen.findByPlaceholderText("Also heard as (comma-separated)"));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(campaignsApi.updateCharacter).toHaveBeenCalled());
    const payload = campaignsApi.updateCharacter.mock.calls[0].at(-1);
    expect(payload.heard_as).toEqual([]);
  });

  it("explains what the field is for", async () => {
    const user = userEvent.setup();
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM", characters: [buildCharacter()] },
    ]);

    await screen.findByText("Aria Nightshade");
    await user.click(screen.getByRole("button", { name: "Edit character" }));

    expect(
      await screen.findByText(/corrected to the character’s name after transcription/),
    ).toBeInTheDocument();
  });
});

// ── Game system selector + suggested-match nudge (#135) ────────────────────

const GAME_SYSTEMS = [
  {
    id: "sys-dnd5e",
    key: "dnd5e",
    name: "Dungeons & Dragons 5th Edition",
    short_name: "D&D 5e",
    publisher: "Wizards of the Coast",
    aliases: ["5e", "dnd 5e", "dnd", "dnd5e"],
  },
  {
    id: "sys-pf2e",
    key: "pf2e",
    name: "Pathfinder Second Edition",
    short_name: "PF2e",
    publisher: "Paizo",
    aliases: ["pf2e", "pf2"],
  },
];

const GM_MEMBER = [{ user_id: "user-1", role: "gm", display_name: "GM" }];

describe("CampaignDetail - game system selector (#135)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("preselects the linked registry system in the edit form and hides the free-text input", async () => {
    const user = userEvent.setup();
    await renderPage(
      {
        game_system: "D&D 5e",
        game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "Dungeons & Dragons 5th Edition", short_name: "D&D 5e" },
      },
      GM_MEMBER,
      [],
      GAME_SYSTEMS,
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    // Scoped to the edit form: the content-packs panel (#553) has a game
    // system control of its own, for the pack rather than the campaign.
    const form = (await screen.findByRole("button", { name: "Save" })).closest("form");
    const select = within(form).getByLabelText(/Game system/);
    // The registry list arrives asynchronously; the select only reflects the
    // preselected value once its matching <option> exists.
    await waitFor(() => expect(select).toHaveValue("sys-dnd5e"));
    expect(screen.queryByPlaceholderText("Game system")).not.toBeInTheDocument();
  });

  it("shows a free-text input by default in the edit form for an unlinked campaign", async () => {
    const user = userEvent.setup();
    await renderPage({ game_system: "Homebrew", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const select = await screen.findByLabelText("Game system");
    expect(select).toHaveValue("");
    expect(screen.getByPlaceholderText("Game system")).toHaveValue("Homebrew");
  });

  it("saves the selected registry system id from the edit form", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({
        game_system: "PF2e",
        game_system_ref: { id: "sys-pf2e", key: "pf2e", name: "Pathfinder Second Edition", short_name: "PF2e" },
      })
    );
    await renderPage({ game_system: "", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const form = (await screen.findByRole("button", { name: "Save" })).closest("form");
    const select = within(form).getByLabelText("Game system");
    // Wait for the registry options to arrive before selecting one. Scoped to
    // the form: the content-packs panel (#553) lists the same registry.
    await waitFor(() =>
      expect(within(form).getByRole("option", { name: "PF2e" })).toBeInTheDocument(),
    );
    await user.selectOptions(select, "sys-pf2e");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith(
      "campaign-1",
      expect.objectContaining({ game_system_id: "sys-pf2e" })
    );
  });

  it("shows a subtle Linked badge next to the header game system when registry-linked", async () => {
    await renderPage(
      {
        game_system: "D&D 5e",
        game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "Dungeons & Dragons 5th Edition", short_name: "D&D 5e" },
      },
      GM_MEMBER,
      [],
      GAME_SYSTEMS,
    );

    // Both the header system name and the #145 conversion wizard render "D&D 5e",
    // so assert the header's linked state via the unique "Linked" badge.
    expect(await screen.findByText("Linked")).toBeInTheDocument();
  });
});

describe("CampaignDetail - suggested game system match nudge (#135)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the nudge when the free-text game system matches a registry alias", async () => {
    await renderPage({ game_system: "5e", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);

    // Scoped to the nudge: the GM's content-packs panel (#553) lists the same
    // registry, so "D&D 5e" is also an <option> elsewhere on the page.
    const nudge = await screen.findByText(/looks like/);
    expect(within(nudge).getByText("D&D 5e")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Link it" })).toBeInTheDocument();
  });

  it("does not show the nudge when the campaign is already linked", async () => {
    await renderPage(
      {
        game_system: "D&D 5e",
        game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "Dungeons & Dragons 5th Edition", short_name: "D&D 5e" },
      },
      GM_MEMBER,
      [],
      GAME_SYSTEMS,
    );

    await screen.findByRole("heading", { name: "Campaign One" });
    await waitFor(() => expect(gameSystemsApi.fetchGameSystems).toHaveBeenCalled());
    // Flush the resolved fetch + the resulting re-render before asserting
    // absence, since a false negative here (checking too early) would pass
    // for the wrong reason.
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByText(/looks like/)).not.toBeInTheDocument();
  });

  it("does not show the nudge for a non-matching free-text game system", async () => {
    await renderPage({ game_system: "Homebrew system", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);

    await screen.findByRole("heading", { name: "Campaign One" });
    await waitFor(() => expect(gameSystemsApi.fetchGameSystems).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByText(/looks like/)).not.toBeInTheDocument();
  });

  it("persists a nudge dismissal in localStorage and hides it across a remount", async () => {
    const user = userEvent.setup();
    const first = await renderPage({ game_system: "5e", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);

    await screen.findByText(/looks like/);
    await user.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(screen.queryByText(/looks like/)).not.toBeInTheDocument();
    expect(localStorage.getItem("qb:gameSystemNudgeDismissed:campaign-1")).toBe("1");

    first.unmount();

    await renderPage({ game_system: "5e", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);
    await screen.findByRole("heading", { name: "Campaign One" });
    await waitFor(() => expect(gameSystemsApi.fetchGameSystems).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.queryByText(/looks like/)).not.toBeInTheDocument();
  });

  it("accepting the nudge PATCHes only game_system_id, leaving free text untouched", async () => {
    const user = userEvent.setup();
    campaignsApi.updateCampaign.mockResolvedValue(
      buildCampaign({
        game_system: "D&D 5e",
        game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "Dungeons & Dragons 5th Edition", short_name: "D&D 5e" },
      })
    );
    await renderPage({ game_system: "5e", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS);

    await user.click(await screen.findByRole("button", { name: "Link it" }));

    expect(campaignsApi.updateCampaign).toHaveBeenCalledWith("campaign-1", { game_system_id: "sys-dnd5e" });
    expect(await screen.findByText("Linked")).toBeInTheDocument();
    expect(screen.queryByText(/looks like/)).not.toBeInTheDocument();
  });
});

// ── Stat conversion wizard (#145) ──────────────────────────────────────────

const LINKED_DND5E = {
  game_system: "D&D 5e",
  game_system_ref: {
    id: "sys-dnd5e",
    key: "dnd5e",
    name: "Dungeons & Dragons 5th Edition",
    short_name: "D&D 5e",
  },
};

describe("CampaignDetail - stat conversion wizard (#145)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("lists eligible entries and starts a convert_stats draft on Convert, then navigates to review", async () => {
    const user = userEvent.setup();
    campaignsApi.startLoreDraft.mockResolvedValue({ id: "draft-9" });
    await renderPage(LINKED_DND5E, GM_MEMBER, [], GAME_SYSTEMS, [
      { id: "npc-1", title: "Gorbag the Goblin", entry_type: "creature" },
      { id: "npc-2", title: "Mira the Merchant", entry_type: "npc" },
    ]);

    expect(await screen.findByText("Gorbag the Goblin")).toBeInTheDocument();
    expect(screen.getByText("Mira the Merchant")).toBeInTheDocument();
    expect(campaignsApi.fetchConvertStatsQueue).toHaveBeenCalledWith(
      "campaign-1",
      expect.anything()
    );

    const convertButtons = screen.getAllByRole("button", { name: "Convert" });
    expect(convertButtons).toHaveLength(2);
    await user.click(convertButtons[0]);

    expect(campaignsApi.startLoreDraft).toHaveBeenCalledWith("campaign-1", "npc-1", {
      mode: "convert_stats",
    });
    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1/wiki/npc-1/draft")
    );
  });

  it("shows an empty state when no entries need conversion", async () => {
    await renderPage(LINKED_DND5E, GM_MEMBER, [], GAME_SYSTEMS, []);

    expect(await screen.findByText("Stat conversion")).toBeInTheDocument();
    expect(await screen.findByText("No entries need conversion.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Convert" })).not.toBeInTheDocument();
  });

  it("does not show the wizard for an unlinked campaign", async () => {
    await renderPage({ game_system: "Homebrew", game_system_ref: null }, GM_MEMBER, [], GAME_SYSTEMS, []);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByText("Stat conversion")).not.toBeInTheDocument();
    expect(campaignsApi.fetchConvertStatsQueue).not.toHaveBeenCalled();
  });

  it("does not show the wizard to players even when the campaign is linked", async () => {
    mockUser = { id: "user-2", is_admin: false, display_name: "Player Two" };
    await renderPage(
      LINKED_DND5E,
      [
        { user_id: "user-1", role: "gm", display_name: "GM" },
        { user_id: "user-2", role: "player", display_name: "Player Two" },
      ],
      [],
      GAME_SYSTEMS,
      [{ id: "npc-1", title: "Gorbag the Goblin", entry_type: "creature" }],
    );

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByText("Stat conversion")).not.toBeInTheDocument();
    expect(campaignsApi.fetchConvertStatsQueue).not.toHaveBeenCalled();
  });
});

describe("CampaignDetail - the sheet belongs to the player (#330)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
    vi.unstubAllGlobals();
  });

  it("offers a GM no sheet fields when editing someone else's character", async () => {
    // The backend discards these from a GM acting on another member, so showing
    // them would silently throw away whatever the GM typed.
    const character = buildCharacter({ id: "char-1", name: "Aria" });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player", characters: [character] },
    ]);

    await screen.findByText("Aria");
    await userEvent.click(screen.getByRole("button", { name: "Edit character" }));

    expect(await screen.findByPlaceholderText("Character name")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Sheet URL (optional)")).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Character notes (optional)")).not.toBeInTheDocument();
  });

  it("offers a player the sheet fields on their own character", async () => {
    mockUser = { id: "user-2", is_admin: false, display_name: "Player" };
    const character = buildCharacter({ id: "char-1", name: "Aria" });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player", characters: [character] },
    ]);

    await screen.findByText("Aria");
    await userEvent.click(screen.getByRole("button", { name: "Edit character" }));

    expect(await screen.findByPlaceholderText("Sheet URL (optional)")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Character notes (optional)")).toBeInTheDocument();
  });

  it("does not send sheet fields when a GM saves another member's character", async () => {
    const character = buildCharacter({ id: "char-1", name: "Aria" });
    campaignsApi.updateCharacter.mockResolvedValue({ ...character, name: "Aria the Bold" });
    await renderPage({}, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "user-2", role: "player", display_name: "Player", characters: [character] },
    ]);

    await screen.findByText("Aria");
    await userEvent.click(screen.getByRole("button", { name: "Edit character" }));
    const nameInput = await screen.findByPlaceholderText("Character name");
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, "Aria the Bold");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(campaignsApi.updateCharacter).toHaveBeenCalled());
    const payload = campaignsApi.updateCharacter.mock.calls[0].at(-1);
    expect(payload).not.toHaveProperty("sheet_url");
    expect(payload).not.toHaveProperty("sheet_notes");
    expect(payload.name).toBe("Aria the Bold");
  });

  // ── Discord notifications that are going nowhere (#369) ────────────────────
  //
  // A wrong notification channel ID used to swallow every notification the
  // campaign would ever send, silently and for ever. The bot now records why,
  // and this page is where that record has to become visible.

  it("warns at the top of the page when Discord delivery is failing", async () => {
    await renderPage(
      {
        notification_channel_id: "123456789012345678",
        discord_delivery_status: {
          state: "failing",
          reason: "not_found",
          channel_id: "123456789012345678",
          event_type: "session_reminder",
          at: "2026-09-05T10:00:00Z",
          message: "Discord has no channel with that ID.",
        },
      },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("Discord notifications are failing");
    // The reason, not just the fact — the GM has to know which thing to fix.
    expect(banner).toHaveTextContent("Discord has no channel with that ID.");
    expect(banner).toHaveTextContent("Check the channel ID in Edit campaign.");
  });

  it("shows the warning to players too, not only the GM", async () => {
    // A player wondering why the reminders stopped is owed the same answer,
    // and the payload holds nothing secret.
    await renderPage(
      {
        discord_delivery_status: {
          state: "failing",
          reason: "forbidden",
          message: "The bot isn't allowed to see that channel.",
        },
      },
      [{ user_id: "user-1", role: "player", display_name: "Player" }],
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Discord notifications are failing",
    );
    // …but only a GM gets the button that opens the field.
    expect(
      screen.queryByRole("button", { name: "Fix the channel ID" }),
    ).not.toBeInTheDocument();
  });

  it("shows no warning when delivery is healthy", async () => {
    await renderPage(
      { discord_delivery_status: { state: "ok", message: "Posted successfully." } },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows no warning before anything has been tried", async () => {
    // NULL is not "ok" — but it is not a failure either, and claiming one
    // would train GMs to ignore the banner.
    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("tests the channel ID on its own, without the webhook", async () => {
    const user = userEvent.setup();
    const { testCampaignDiscord } = await import("../api/campaigns.js");
    testCampaignDiscord.mockResolvedValue({ ok: true });

    await renderPage(
      { notification_channel_id: "123456789012345678", discord_webhook_url: null },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(await screen.findByRole("button", { name: "Test channel" }));

    await waitFor(() => expect(testCampaignDiscord).toHaveBeenCalled());
    expect(testCampaignDiscord.mock.calls[0][1]).toMatchObject({
      target: "channel",
      channel_id: "123456789012345678",
    });
    expect(await screen.findByText("Message sent")).toBeInTheDocument();
  });

  it("tests the webhook on its own, without the channel", async () => {
    const user = userEvent.setup();
    const { testCampaignDiscord } = await import("../api/campaigns.js");
    testCampaignDiscord.mockResolvedValue({ ok: true });

    await renderPage(
      {
        discord_webhook_url: "https://discord.com/api/webhooks/1/abc",
        notification_channel_id: null,
      },
      [{ user_id: "user-1", role: "gm", display_name: "GM" }],
    );

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    expect(
      screen.queryByRole("button", { name: "Test channel" }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Test webhook" }));

    await waitFor(() => expect(testCampaignDiscord).toHaveBeenCalled());
    expect(testCampaignDiscord.mock.calls[0][1].target).toBe("webhook");
  });

  it("shows the real reason when a channel test fails", async () => {
    const user = userEvent.setup();
    const { testCampaignDiscord } = await import("../api/campaigns.js");
    testCampaignDiscord.mockResolvedValue({
      ok: false,
      error: "The bot isn't allowed to see that channel.",
    });

    await renderPage({ notification_channel_id: "123456789012345678" }, [
      { user_id: "user-1", role: "gm", display_name: "GM" },
    ]);

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    await user.click(await screen.findByRole("button", { name: "Test channel" }));

    expect(
      await screen.findByText("The bot isn't allowed to see that channel."),
    ).toBeInTheDocument();
  });

  it("flags a channel ID that cannot possibly be one before it is saved", async () => {
    const user = userEvent.setup();
    await renderPage({}, [{ user_id: "user-1", role: "gm", display_name: "GM" }]);

    await user.click(await screen.findByRole("button", { name: "Edit" }));
    const field = await screen.findByLabelText("Bot notification channel ID");
    await user.type(field, "#general");

    expect(
      await screen.findByText("A channel ID is 17–20 digits and nothing else."),
    ).toBeInTheDocument();
  });

  // ── Suggested wiki updates summary row (#375) ────────────────────────

  const GM = [{ user_id: "user-1", role: "gm", display_name: "GM" }];

  it("counts entry AND relationship suggestions in the summary row", async () => {
    await renderPage({}, GM, [], [], [], { items: [], total: 0 }, {
      loreProposals: [{ id: "p-1" }, { id: "p-2" }],
      relProposals: [{ id: "r-1" }],
    });

    expect(await screen.findByText("3 suggested wiki updates")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/proposals",
    );
  });

  it("still shows the row, and the way to the queue, when nothing is pending", async () => {
    await renderPage({}, GM);

    expect(await screen.findByText("No pending suggestions")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/proposals",
    );
  });

  it("says the suggestions could not be read rather than showing an empty queue", async () => {
    await renderPage({}, GM, [], [], [], { items: [], total: 0 }, { proposalsFail: true });

    expect(
      await screen.findByText("Couldn't load suggested wiki updates."),
    ).toBeInTheDocument();
    expect(screen.queryByText("No pending suggestions")).not.toBeInTheDocument();
  });

  it("no longer renders a second, truncated proposal queue on this page", async () => {
    await renderPage({}, GM, [], [], [], { items: [], total: 0 }, {
      loreProposals: [
        { id: "p-1", entry_type: "npc", title: "Mira the Merchant", body: "Sells things." },
      ],
    });

    await screen.findByText("1 suggested wiki updates");
    // The queue's own controls belong to the wiki proposals page now.
    expect(screen.queryByText("Mira the Merchant")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Discard" })).not.toBeInTheDocument();
  });
});

// ── Onboarding: the invite link and the first-run checklist (#387) ─────────────

const ONBOARDING_GM = [{ user_id: "user-1", role: "gm", display_name: "GM" }];
const ONBOARDING_PLAYER = [
  { user_id: "user-2", role: "gm", display_name: "Someone Else" },
  { user_id: "user-1", role: "player", display_name: "Me" },
];

describe("CampaignDetail - inviting players (#387)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("offers 'Invite players' from the member list header, not a hidden disclosure", async () => {
    await renderPage({}, ONBOARDING_GM);

    expect(await screen.findByRole("button", { name: "Invite players" })).toBeInTheDocument();
    expect(screen.queryByText(/Show invite code/)).not.toBeInTheDocument();
  });

  it("reveals the shareable link, with the code behind it", async () => {
    const user = userEvent.setup();
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "Invite players" }));

    expect(await screen.findByTestId("invite-link")).toHaveTextContent(
      `${window.location.origin}/join/ABC123`,
    );
    expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument();
    expect(invitesApi.listCampaignInvites).toHaveBeenCalledWith("campaign-1", expect.anything());
  });

  it("puts the approval toggle beside the links, and keeps the page's campaign in step", async () => {
    const user = userEvent.setup();
    invitesApi.setJoinApproval.mockResolvedValue(buildCampaign({ join_requires_approval: true }));
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "Invite players" }));
    const toggle = await screen.findByRole("checkbox", { name: /New members need my approval/ });
    await user.click(toggle);

    expect(invitesApi.setJoinApproval).toHaveBeenCalledWith("campaign-1", true);
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /New members need my approval/ }),
      ).toBeChecked(),
    );
  });

  it("no longer offers Regenerate", async () => {
    const user = userEvent.setup();
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "Invite players" }));
    await screen.findByTestId("invite-link");
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();
  });

  it("does not offer it to a player", async () => {
    await renderPage({}, ONBOARDING_PLAYER);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByRole("button", { name: "Invite players" })).not.toBeInTheDocument();
  });

  it("points a fruitless member search at the invite link", async () => {
    const user = userEvent.setup();
    campaignsApi.searchNonMembers.mockResolvedValue([]);
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "Add a member" }));
    await user.type(screen.getByPlaceholderText("Search by name…"), "nobody");

    expect(
      await screen.findByText(/No account found\. Share the invite link instead/),
    ).toBeInTheDocument();
    expect(await screen.findByTestId("invite-link")).toHaveTextContent(
      `${window.location.origin}/join/ABC123`,
    );
  });
});

describe("CampaignDetail - join requests (#643)", () => {
  const WAITING = [
    {
      id: "request-1",
      user_id: "user-9",
      display_name: "Sam",
      avatar_url: null,
      requested_at: "2026-09-13T10:00:00Z",
      invite_label: "for Sam",
    },
  ];

  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows a GM who is waiting, and through which link", async () => {
    await renderPage({}, ONBOARDING_GM, [], [], [], undefined, { joinRequests: WAITING });

    const row = await screen.findByTestId("join-request");
    expect(within(row).getByText("Sam")).toBeInTheDocument();
    expect(within(row).getByText("via for Sam")).toBeInTheDocument();
    expect(screen.getByText("Waiting for approval (1)")).toBeInTheDocument();
  });

  it("approves: the request goes and the member list is re-read", async () => {
    const user = userEvent.setup();
    invitesApi.approveJoinRequest.mockResolvedValue(null);
    await renderPage({}, ONBOARDING_GM, [], [], [], undefined, { joinRequests: WAITING });

    const row = await screen.findByTestId("join-request");
    campaignsApi.fetchMembers.mockResolvedValue([
      ...ONBOARDING_GM,
      { user_id: "user-9", role: "player", display_name: "Sam" },
    ]);
    await user.click(within(row).getByRole("button", { name: "Approve" }));

    expect(invitesApi.approveJoinRequest).toHaveBeenCalledWith("campaign-1", "request-1");
    await waitFor(() => expect(screen.queryByTestId("join-request")).not.toBeInTheDocument());
    expect(await screen.findByText("Members (2)")).toBeInTheDocument();
  });

  it("declines: the request goes and nobody is added", async () => {
    const user = userEvent.setup();
    invitesApi.declineJoinRequest.mockResolvedValue(null);
    await renderPage({}, ONBOARDING_GM, [], [], [], undefined, { joinRequests: WAITING });

    const row = await screen.findByTestId("join-request");
    await user.click(within(row).getByRole("button", { name: "Decline" }));

    expect(invitesApi.declineJoinRequest).toHaveBeenCalledWith("campaign-1", "request-1");
    await waitFor(() => expect(screen.queryByTestId("join-request")).not.toBeInTheDocument());
    expect(invitesApi.approveJoinRequest).not.toHaveBeenCalled();
    expect(screen.getByText("Members (1)")).toBeInTheDocument();
  });

  it("neither fetches nor shows requests for a player", async () => {
    await renderPage({}, ONBOARDING_PLAYER, [], [], [], undefined, { joinRequests: WAITING });

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByTestId("join-request")).not.toBeInTheDocument();
    expect(invitesApi.listJoinRequests).not.toHaveBeenCalled();
  });
});

describe("CampaignDetail - the first-run checklist (#387)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
    localStorage.clear();
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows a GM what a brand-new campaign still needs", async () => {
    await renderPage({}, ONBOARDING_GM);

    expect(
      await screen.findByRole("heading", { name: "Getting this campaign going" }),
    ).toBeInTheDocument();
    expect(screen.getByText("4 of 4 still to do.")).toBeInTheDocument();
  });

  it("stays away once the campaign is actually set up", async () => {
    await renderPage(
      { timezone: "Europe/London", guild_id: "123456789012345678" },
      [...ONBOARDING_GM, { user_id: "user-3", role: "player", display_name: "Player" }],
      [],
      [],
      [],
      { items: [{ id: "s-1", title: "Session One", status: "confirmed" }], total: 1 },
    );

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(
      screen.queryByRole("heading", { name: "Getting this campaign going" }),
    ).not.toBeInTheDocument();
  });

  it("is not shown to players", async () => {
    await renderPage({}, ONBOARDING_PLAYER);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(
      screen.queryByRole("heading", { name: "Getting this campaign going" }),
    ).not.toBeInTheDocument();
  });

  it("is not shown on an archived campaign", async () => {
    await renderPage({ is_archived: true }, ONBOARDING_GM);

    await screen.findByText("Archived campaign");
    expect(
      screen.queryByRole("heading", { name: "Getting this campaign going" }),
    ).not.toBeInTheDocument();
  });

  it("takes 'Get the invite link' to the invite control itself", async () => {
    const user = userEvent.setup();
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "Get the invite link" }));

    expect(await screen.findByTestId("invite-link")).toBeInTheDocument();
  });

  it("takes 'Set timezone' into the open edit form, at the timezone field", async () => {
    const user = userEvent.setup();
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "Set timezone" }));

    expect(await screen.findByLabelText("Campaign timezone")).toBeInTheDocument();
  });

  it("takes 'New session' to the new-session form", async () => {
    const user = userEvent.setup();
    await renderPage({}, ONBOARDING_GM);

    await user.click(await screen.findByRole("button", { name: "New session" }));

    expect(await screen.findByRole("heading", { name: "New Session" })).toBeInTheDocument();
  });

  it("stays gone once dismissed", async () => {
    const user = userEvent.setup();
    await renderPage({}, ONBOARDING_GM);

    await user.click(
      await screen.findByRole("button", { name: "Dismiss the setup checklist" }),
    );

    expect(
      screen.queryByRole("heading", { name: "Getting this campaign going" }),
    ).not.toBeInTheDocument();
    expect(localStorage.getItem("qb:firstRunDismissed:campaign-1")).toBe("1");
  });
});

describe("CampaignDetail - campaign ownership (#644)", () => {
  // user-1 owns the campaign as a player; user-2 runs it.
  const OWNED_AS_PLAYER = { is_owner: true, owner: { id: "user-1", display_name: "Me" } };
  const ME_PLAYER_THEM_GM = [
    { user_id: "user-2", role: "gm", display_name: "Gail GM" },
    { user_id: "user-1", role: "player", display_name: "Me" },
  ];
  const OFFER_TO_ME = {
    id: "offer-1",
    campaign_id: "campaign-1",
    from_user: { id: "owner-1", display_name: "Olive Owner" },
    to_user: { id: "user-1", display_name: "Me" },
    created_at: "2026-09-13T10:00:00Z",
    expires_at: "2026-09-20T10:00:00Z",
  };

  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "Me" };
    localStorage.clear();
    confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
  });

  let confirmSpy;

  afterEach(() => {
    confirmSpy.mockRestore();
    vi.clearAllMocks();
  });

  it("badges the owner in the member list", async () => {
    await renderPage(
      { owner: { id: "user-2", display_name: "Gail GM" } },
      ME_PLAYER_THEM_GM,
    );

    const badge = await screen.findByTestId("owner-badge");
    expect(badge.closest("li")).toHaveTextContent("Gail GM");
    expect(screen.getAllByTestId("owner-badge")).toHaveLength(1);
  });

  it("gives an owner who is a player the owner controls, and no GM ones", async () => {
    await renderPage(OWNED_AS_PLAYER, ME_PLAYER_THEM_GM);

    expect(await screen.findByRole("button", { name: "Archive" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove GM" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Make GM" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Transfer ownership…" })).toBeInTheDocument();
    // Membership is theirs to manage too…
    expect(screen.getByRole("button", { name: "Invite players" })).toBeInTheDocument();
    // …but owning shows nothing a player cannot see.
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Erase recordings" })).not.toBeInTheDocument();
    // And the owner cannot leave; they transfer first.
    expect(screen.queryByRole("button", { name: "Leave" })).not.toBeInTheDocument();
  });

  it("fetches join requests for an owner who is a player", async () => {
    await renderPage(OWNED_AS_PLAYER, ME_PLAYER_THEM_GM);

    await screen.findByRole("heading", { name: "Campaign One" });
    await waitFor(() => expect(invitesApi.listJoinRequests).toHaveBeenCalled());
  });

  it("offers a GM who is not the owner no role controls, but lets them leave", async () => {
    await renderPage(
      { owner: { id: "user-3", display_name: "Olive" } },
      [
        { user_id: "user-1", role: "gm", display_name: "Me" },
        { user_id: "user-2", role: "gm", display_name: "Co-GM" },
        { user_id: "user-3", role: "player", display_name: "Olive" },
        { user_id: "user-4", role: "player", display_name: "Pat" },
      ],
    );

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByRole("button", { name: "Make GM" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Transfer ownership…" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Leave" })).toBeInTheDocument();
    // A GM removes players — not another GM, and never the owner.
    const removable = screen
      .getAllByRole("button", { name: "Remove" })
      .map((button) => button.closest("li").textContent);
    expect(removable).toHaveLength(1);
    expect(removable[0]).toContain("Pat");
  });

  it("makes a member a GM through the role endpoint", async () => {
    const user = userEvent.setup();
    campaignsApi.setMemberRole.mockResolvedValue({
      user_id: "user-2",
      role: "gm",
      display_name: "Gail GM",
    });
    await renderPage(OWNED_AS_PLAYER, [
      { user_id: "user-1", role: "player", display_name: "Me" },
      { user_id: "user-2", role: "player", display_name: "Gail GM" },
    ]);

    const row = (await screen.findByText("Gail GM")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Make GM" }));

    expect(campaignsApi.setMemberRole).toHaveBeenCalledWith("campaign-1", "user-2", "gm");
    expect(await within(row).findByRole("button", { name: "Remove GM" })).toBeInTheDocument();
  });

  it("tells the owner the campaign has no GM, and clears it once they appoint one", async () => {
    const user = userEvent.setup();
    campaignsApi.setMemberRole.mockResolvedValue({
      user_id: "user-1",
      role: "gm",
      display_name: "Me",
    });
    await renderPage({ ...OWNED_AS_PLAYER, has_gm: false }, [
      { user_id: "user-1", role: "player", display_name: "Me" },
    ]);

    expect(await screen.findByTestId("no-gm-banner")).toHaveTextContent(
      "This campaign has no GM.",
    );
    await user.click(screen.getByRole("button", { name: "Make GM" }));

    await waitFor(() => expect(screen.queryByTestId("no-gm-banner")).not.toBeInTheDocument());
  });

  it("does not show the no-GM banner to someone who cannot fix it", async () => {
    await renderPage({ has_gm: false }, [
      { user_id: "user-1", role: "player", display_name: "Me" },
      { user_id: "owner-1", role: "player", display_name: "Olive Owner" },
    ]);

    await screen.findByRole("heading", { name: "Campaign One" });
    expect(screen.queryByTestId("no-gm-banner")).not.toBeInTheDocument();
  });

  it("offers ownership to a chosen member and shows the offer as pending", async () => {
    const user = userEvent.setup();
    campaignsApi.offerOwnership.mockResolvedValue({
      ...OFFER_TO_ME,
      from_user: { id: "user-1", display_name: "Me" },
      to_user: { id: "user-2", display_name: "Gail GM" },
    });
    campaignsApi.cancelOwnershipOffer.mockResolvedValue(null);
    await renderPage(OWNED_AS_PLAYER, ME_PLAYER_THEM_GM);

    await user.click(await screen.findByRole("button", { name: "Transfer ownership…" }));
    const picker = screen.getByLabelText("New owner");
    // The owner is not offered to themselves.
    expect(within(picker).queryByRole("option", { name: "Me" })).not.toBeInTheDocument();
    await user.selectOptions(picker, "user-2");
    await user.click(screen.getByRole("button", { name: "Offer ownership" }));

    expect(campaignsApi.offerOwnership).toHaveBeenCalledWith("campaign-1", "user-2");
    const pending = await screen.findByTestId("ownership-offer-pending");
    expect(pending).toHaveTextContent("Ownership offered to Gail GM");
    expect(screen.queryByRole("button", { name: "Transfer ownership…" })).not.toBeInTheDocument();

    await user.click(within(pending).getByRole("button", { name: "Cancel offer" }));
    expect(campaignsApi.cancelOwnershipOffer).toHaveBeenCalledWith("campaign-1");
    await waitFor(() =>
      expect(screen.queryByTestId("ownership-offer-pending")).not.toBeInTheDocument(),
    );
  });

  it("lets the recipient accept, after which they have the owner controls", async () => {
    const user = userEvent.setup();
    campaignsApi.acceptOwnershipOffer.mockResolvedValue(
      buildCampaign({ is_owner: true, owner: { id: "user-1", display_name: "Me" } }),
    );
    await renderPage({}, [
      { user_id: "owner-1", role: "gm", display_name: "Olive Owner" },
      { user_id: "user-1", role: "player", display_name: "Me" },
    ], [], [], [], undefined, { ownershipOffer: OFFER_TO_ME });

    const notice = await screen.findByTestId("ownership-offer-received");
    expect(notice).toHaveTextContent("Olive Owner has offered you ownership");
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();

    campaignsApi.fetchOwnershipOffer.mockResolvedValue(null);
    await user.click(within(notice).getByRole("button", { name: "Accept" }));

    expect(campaignsApi.acceptOwnershipOffer).toHaveBeenCalledWith("campaign-1");
    expect(await screen.findByRole("button", { name: "Archive" })).toBeInTheDocument();
    expect(screen.queryByTestId("ownership-offer-received")).not.toBeInTheDocument();
  });

  it("lets the recipient decline, and nothing else changes", async () => {
    const user = userEvent.setup();
    campaignsApi.declineOwnershipOffer.mockResolvedValue(null);
    await renderPage({}, [
      { user_id: "owner-1", role: "gm", display_name: "Olive Owner" },
      { user_id: "user-1", role: "player", display_name: "Me" },
    ], [], [], [], undefined, { ownershipOffer: OFFER_TO_ME });

    const notice = await screen.findByTestId("ownership-offer-received");
    await user.click(within(notice).getByRole("button", { name: "Decline" }));

    expect(campaignsApi.declineOwnershipOffer).toHaveBeenCalledWith("campaign-1");
    await waitFor(() =>
      expect(screen.queryByTestId("ownership-offer-received")).not.toBeInTheDocument(),
    );
    expect(screen.queryByRole("button", { name: "Archive" })).not.toBeInTheDocument();
  });
});
