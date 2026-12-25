/**
 * Members & characters (CAMP-8), with the server stubbed.
 *
 * What is worth a test of its own here is the set of rules the page carries
 * rather than its layout: that a person's pronouns and their character's stay
 * apart (`IS-230`, #653), that the owner's step-down is there only while
 * somebody else is GM and the server's refusal is surfaced if it is not (D57),
 * that the last GM is *not* protected from being removed or from leaving
 * (#644), that the name search says what it can find before anything is typed
 * (D56), and that the erase asks for a typed name and will not go without it
 * (D12).
 *
 * **Nothing here reads the wall clock.** "2 hours ago" is computed from a
 * fixture offset against a `NOW` this file fixes, so the suite says the same
 * thing at midnight as at noon (`Home.test.jsx` had the other kind, fixed in
 * #755).
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Members, {
  FOUNDRY_NO_CHARACTERS,
  FOUNDRY_USERS_TITLE,
  FOUNDRY_USER_NOT_LINKED,
  agoText,
  eraseReach,
  leadFor,
  relationship,
  scopeLine,
} from "./Members.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchOwnershipOffer: vi.fn(),
  fetchUnlinkedMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  searchNonMembers: vi.fn(),
  addMember: vi.fn(),
  assignUnlinkedMember: vi.fn(),
  removeMember: vi.fn(),
  leaveCampaign: vi.fn(),
  setMemberRole: vi.fn(),
  offerOwnership: vi.fn(),
  cancelOwnershipOffer: vi.fn(),
  createCharacter: vi.fn(),
  updateCharacter: vi.fn(),
  deleteCharacter: vi.fn(),
  activateCharacter: vi.fn(),
  eraseMemberRecordings: vi.fn(),
  fetchMemberRecordings: vi.fn(),
}));

const invites = vi.hoisted(() => ({
  listCampaignInvites: vi.fn(),
  createCampaignInvite: vi.fn(),
  listJoinRequests: vi.fn(),
  approveJoinRequest: vi.fn(),
  declineJoinRequest: vi.fn(),
}));

const foundryApi = vi.hoisted(() => ({
  fetchFoundryActors: vi.fn(),
  refreshFoundryActors: vi.fn(),
  linkFoundryActor: vi.fn(),
  linkFoundryUser: vi.fn(),
}));

const sheetsApi = vi.hoisted(() => ({ fetchCreations: vi.fn() }));

const auth = vi.hoisted(() => ({ user: { value: null } }));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

vi.mock("../api/foundry.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...foundryApi,
}));

vi.mock("../api/sheets.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...sheetsApi,
}));

vi.mock("../api/invites.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...invites,
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: auth.user.value }),
}));

const CAMPAIGN = "c1";

/* ── The table (the brief's fiction) ──────────────────────────────────────── */

const DANA = { id: "u-dana", display_name: "Dana Whitlock" };
const PRIYA = { id: "u-priya", display_name: "Priya Raghunathan" };
const MARCUS = { id: "u-marcus", display_name: "Marcus Vane" };
const ADE = { id: "u-ade", display_name: "Ade Bankole" };

const character = (over) => ({
  id: "ch",
  name: "A character",
  pronouns: null,
  lore_entry_id: null,
  sheet_url: null,
  sheet_notes: null,
  heard_as: [],
  is_active: true,
  position: 0,
  ...over,
});

const OSSIAN = character({
  id: "ch-ossian",
  name: "Ossian Vale",
  pronouns: "he/him",
  lore_entry_id: "e-ossian",
  sheet_url: "https://sheets.example/ossian-vale",
  heard_as: ["Oz", "Ossie"],
});
const WREN = character({
  id: "ch-wren",
  name: "Wren Halloway",
  pronouns: "she/her",
  lore_entry_id: "e-wren",
  heard_as: ["Wren, the druid"],
});
const HESSA = character({
  id: "ch-hessa",
  name: "Hessa Dunn",
  pronouns: "she/her",
  is_active: false,
  position: 1,
});
const QUILL = character({ id: "ch-quill", name: "Sister Quill", pronouns: "she/her" });

const member = (person, over) => ({
  user_id: person.id,
  display_name: person.display_name,
  pronouns: null,
  email: null,
  avatar_url: null,
  role: "player",
  characters: [],
  joined_at: "2026-01-01T00:00:00Z",
  ...over,
});

const MEMBERS = [
  member(DANA, { role: "gm", pronouns: "she/her" }),
  member(PRIYA, { pronouns: "she/her", characters: [OSSIAN] }),
  member(MARCUS, { pronouns: "he/him", characters: [WREN, HESSA] }),
  member(ADE, { pronouns: "she/her", characters: [QUILL] }),
];

const CAMPAIGN_ROW = {
  id: CAMPAIGN,
  name: "The Amberwake Accord",
  owner: DANA,
  is_owner: true,
  has_gm: true,
  join_requires_approval: true,
  member_search_scope: "played_with",
};

const ENTRIES = [
  { id: "e-ossian", title: "Ossian Vale", pronouns: "he/him", entry_type: "player_character" },
  { id: "e-wren", title: "Wren Halloway", pronouns: "she/her", entry_type: "player_character" },
];

/**
 * One `now`, taken once, and every fixture timestamp an offset from it — so
 * "2 hours ago" is a fact about the fixture rather than about the hour the
 * suite happened to run in. Two hours and thirty are nowhere near the
 * boundaries the wording turns on, so the cushion is hours wide.
 */
const NOW = Date.now();
const ago = (ms) => new Date(NOW - ms).toISOString();
const HOUR = 3_600_000;

const REQUESTS = [
  {
    id: "jr-jonah",
    user_id: "u-jonah",
    display_name: "Jonah Reed",
    avatar_url: null,
    invite_label: "Autumn table",
    requested_at: ago(2 * HOUR),
  },
  {
    id: "jr-saoirse",
    user_id: "u-saoirse",
    display_name: "Saoirse Bell",
    avatar_url: null,
    invite_label: null,
    requested_at: ago(30 * HOUR),
  },
];

const STUB = {
  id: "st-halvard",
  display_name: "Halvard Crane",
  role: "player",
  character_name: "Halvard Crane",
  character_pronouns: "he/him",
  // The import gave the character a wiki page, and attaching the stub to an
  // account carries it across (CA-048).
  character_lore_entry_id: "e-halvard",
  owner_assignments: [
    { lore_entry_id: "e-house", lore_entry_title: "House Crane", owner_role: "player" },
  ],
};

const INVITE = {
  id: "inv-1",
  code: "7fk2qa-amber",
  label: "Autumn table",
  created_at: ago(24 * HOUR),
  expires_at: new Date(NOW + 6 * 24 * HOUR).toISOString(),
  max_uses: null,
  use_count: 2,
  is_live: true,
};

const broke = (detail = "Server error") => Object.assign(new Error(detail), { status: 500 });

/** What the erase's own plan says it would take from Ade (#778). */
const REACH = { sessions: 11, recordings: 11, transcripts: 9, quotes: 2 };

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/members`]}>
      <Routes>
        <Route path="/campaigns/:id/members" element={<Members />} />
      </Routes>
    </MemoryRouter>,
  );
}

/** The row a person's name sits in. */
const rowFor = async (name) => (await screen.findByText(name)).closest(".mem");

beforeEach(() => {
  auth.user.value = DANA;
  api.fetchCampaign.mockResolvedValue(CAMPAIGN_ROW);
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchOwnershipOffer.mockResolvedValue(null);
  foundryApi.fetchFoundryActors.mockRejectedValue(Object.assign(new Error("Not found"), { status: 404 }));
  api.fetchUnlinkedMembers.mockResolvedValue([]);
  api.fetchLoreEntries.mockResolvedValue(ENTRIES);
  sheetsApi.fetchCreations.mockResolvedValue([]);
  api.searchNonMembers.mockResolvedValue([]);
  api.fetchMemberRecordings.mockResolvedValue(REACH);
  invites.listJoinRequests.mockResolvedValue([]);
  invites.listCampaignInvites.mockResolvedValue([INVITE]);
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The roster ───────────────────────────────────────────────────────────── */

describe("Members · who is at this table (IS-200, CA-025)", () => {
  it("counts the table in its own heading", async () => {
    renderPage();
    expect(
      await screen.findByRole("heading", { name: "At this table · 4" }),
    ).toBeInTheDocument();
  });

  it("says what the table is, without explaining itself (D20)", async () => {
    renderPage();
    await screen.findByText("Dana Whitlock");
    expect(
      screen.getByText(
        "4 people, 3 of them playing a character, and 1 character who is no longer played.",
      ),
    ).toBeInTheDocument();
    // The drawing's second sentence explains the page to itself, on the
    // surface a player opens most often.
    expect(screen.queryByText(/separate facts/)).toBeNull();
  });

  it("marks the GM, the owner and you (CA-034, CA-035, CA-036)", async () => {
    renderPage();
    const dana = await rowFor("Dana Whitlock");
    expect(within(dana).getByText("GM")).toBeInTheDocument();
    expect(within(dana).getByText("Owner")).toBeInTheDocument();
    expect(within(dana).getByText("(you)")).toBeInTheDocument();

    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByText("Player")).toBeInTheDocument();
    expect(within(priya).queryByText("Owner")).toBeNull();
  });

  // #653, the whole reason this page exists as a page.
  it("keeps a person's pronouns and their character's apart (IS-230)", async () => {
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    // The person, beside the name.
    expect(within(marcus).getByText("he/him")).toHaveClass("mem__pron");
    // The character, on its own line, with its own.
    const wren = within(marcus).getByText("Wren Halloway").closest(".char");
    expect(within(wren).getByText(/she\/her/)).toBeInTheDocument();
  });

  it("says nothing where a person has said nothing", async () => {
    api.fetchMembers.mockResolvedValue([
      member(DANA, { role: "gm" }),
      member(PRIYA, { characters: [OSSIAN] }),
    ]);
    renderPage();
    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).queryByText("she/her")).toBeNull();
    // Never borrowed from the character below, which has its own.
    expect(within(priya).getByText(/he\/him/)).toHaveClass("char__meta");
  });
});

describe("Members · their addresses (D290, #1116)", () => {
  const withMail = () => [
    member(DANA, { role: "gm", email: "dana@example.org" }),
    member(PRIYA, { email: "priya@example.org" }),
    member(MARCUS, { email: null }),
  ];

  it("shows a GM every address as a link that starts an email", async () => {
    api.fetchMembers.mockResolvedValue(withMail());
    renderPage();
    const priya = await rowFor("Priya Raghunathan");
    const link = within(priya).getByRole("link", { name: "priya@example.org" });
    expect(link).toHaveAttribute("href", "mailto:priya@example.org");
    expect(screen.getByRole("link", { name: "dana@example.org" })).toBeInTheDocument();
  });

  it("shows the owner who only plays the addresses too", async () => {
    api.fetchMembers.mockResolvedValue([
      member(DANA, { role: "player", email: "dana@example.org" }),
      member(PRIYA, { role: "gm", email: "priya@example.org" }),
    ]);
    renderPage();
    expect(await screen.findByRole("link", { name: "priya@example.org" })).toHaveAttribute(
      "href",
      "mailto:priya@example.org",
    );
  });

  it("shows a plain player none, their own included", async () => {
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    api.fetchMembers.mockResolvedValue(withMail());
    renderPage();
    await rowFor("Priya Raghunathan");
    expect(document.querySelector('a[href^="mailto:"]')).toBeNull();
    expect(screen.queryByText("priya@example.org")).toBeNull();
  });

  it("adds nothing under a member who has no address", async () => {
    api.fetchMembers.mockResolvedValue(withMail());
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    expect(marcus.querySelector(".qb-mem__mail")).toBeNull();
    expect(within(marcus).queryByText("—")).toBeNull();
  });
});

/* ── Characters ───────────────────────────────────────────────────────────── */

describe("Members · characters (CA-037, CA-038, CA-039)", () => {
  it("links a character to its wiki page, and leaves the rest as text", async () => {
    renderPage();
    expect(await screen.findByRole("link", { name: "Ossian Vale" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/wiki/e-ossian`,
    );
    // Sister Quill has no entry to link to, so she is a name and not a dead end.
    expect(screen.queryByRole("link", { name: "Sister Quill" })).toBeNull();
    expect(screen.getByText("Sister Quill")).toBeInTheDocument();
  });

  it("offers the sheet somebody typed in (IS-276)", async () => {
    renderPage();
    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByRole("link", { name: "Sheet ↗" })).toHaveAttribute(
      "href",
      "https://sheets.example/ossian-vale",
    );
  });

  it("opens a character's sheet where its page has one (CAMP-8, lane 11 PR 14)", async () => {
    auth.user.value = ADE; // anyone at the table, not only who may edit it
    // The page carries the sheet (PR 15); the list's `sheet_id` alone opens nothing.
    api.fetchLoreEntries.mockResolvedValue([
      { ...ENTRIES[0], sheet: { id: "s-ossian", entity_kind: "character", status: "active", can_edit: false } },
      ENTRIES[1],
    ]);
    api.fetchMembers.mockResolvedValue([
      member(DANA, { role: "gm" }),
      member(PRIYA, { characters: [{ ...OSSIAN, sheet_id: "s-ossian" }] }),
      member(MARCUS, { characters: [WREN, { ...HESSA, lore_entry_id: "e-ossian", sheet_id: "s-x" }] }),
      // A sheet on a page this reader can't open is not offered.
      member(ADE, { characters: [{ ...QUILL, lore_entry_id: "e-hidden", sheet_id: "s-quill" }] }),
    ]);
    renderPage();
    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByRole("link", { name: "Open the sheet, Ossian Vale" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/wiki/e-ossian/sheet`,
    );
    const marcus = await rowFor("Marcus Vane");
    // Wren's page has no sheet; a past character's is not offered.
    expect(within(marcus).queryByRole("link", { name: /Open the sheet/ })).toBeNull();
    const ade = await rowFor("Ade Bankole");
    expect(within(ade).queryByRole("link", { name: /Open the sheet/ })).toBeNull();
  });

  it("says what the transcript answers to as well", async () => {
    renderPage();
    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByText(/also heard as Oz, Ossie/)).toBeInTheDocument();
  });

  it("marks which of two is being played, and which is not", async () => {
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    expect(within(marcus).getByText("Playing now")).toBeInTheDocument();
    expect(within(marcus).getByText("Past character")).toBeInTheDocument();
  });

  it("offers Play this one on a past character only", async () => {
    const user = userEvent.setup();
    api.activateCharacter.mockResolvedValue({ ...HESSA, is_active: true });
    renderPage();

    const hessa = (await screen.findByText("Hessa Dunn")).closest(".char");
    await user.click(within(hessa).getByRole("button", { name: "Play this one" }));

    await waitFor(() =>
      expect(api.activateCharacter).toHaveBeenCalledWith(CAMPAIGN, MARCUS.id, "ch-hessa"),
    );
    const wren = screen.getByText("Wren Halloway").closest(".char");
    expect(within(wren).queryByText("Playing now")).toBeNull();
  });

  it("gives a member with none the way to add one", async () => {
    renderPage();
    const dana = await rowFor("Dana Whitlock");
    expect(within(dana).getByText("Runs the table. No character.")).toBeInTheDocument();
    expect(within(dana).getByRole("button", { name: "+ Add a character" })).toBeInTheDocument();
  });
});

describe("Members · editing a character (CA-043 to CA-046)", () => {
  it("opens the form under the character it edits, and saves it", async () => {
    const user = userEvent.setup();
    api.updateCharacter.mockResolvedValue({ ...OSSIAN, name: "Ossian Vale the Second" });
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    renderPage();

    const ossian = (await screen.findByText("Ossian Vale")).closest(".char");
    await user.click(within(ossian).getByRole("button", { name: "Edit character" }));

    const name = await screen.findByLabelText(/Character’s name/);
    expect(name).toHaveValue("Ossian Vale");
    await user.clear(name);
    await user.type(name, "Ossian Vale the Second");
    await user.click(screen.getByRole("button", { name: "Save character" }));

    await waitFor(() =>
      expect(api.updateCharacter).toHaveBeenCalledWith(
        CAMPAIGN,
        PRIYA.id,
        "ch-ossian",
        expect.objectContaining({ name: "Ossian Vale the Second", heard_as: ["Oz", "Ossie"] }),
      ),
    );
  });

  it("lets a player set their own sheet and notes, and nobody else", async () => {
    const user = userEvent.setup();
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    renderPage();

    const ossian = (await screen.findByText("Ossian Vale")).closest(".char");
    await user.click(within(ossian).getByRole("button", { name: "Edit character" }));

    expect(await screen.findByLabelText("Character sheet")).toHaveValue(
      "https://sheets.example/ossian-vale",
    );
    expect(screen.getByLabelText("Notes")).toBeInTheDocument();
    expect(screen.queryByLabelText("Wiki page")).toBeNull();
  });

  // CA-045. The server discards a sheet URL sent by anyone but its owner, so
  // the field is not there rather than quietly thrown away.
  it("gives the GM the wiki page instead, and says whose the rest is", async () => {
    const user = userEvent.setup();
    renderPage();

    const wren = (await screen.findByText("Wren Halloway")).closest(".char");
    await user.click(within(wren).getByRole("button", { name: "Edit character" }));

    const wiki = await screen.findByLabelText("Wiki page");
    expect(wiki).toHaveValue("e-wren");
    expect(screen.queryByLabelText("Character sheet")).toBeNull();
    expect(screen.getByText("The sheet link and notes are Marcus Vane’s to set.")).toBeInTheDocument();
  });

  it("adds one, with no Delete on a character that does not exist yet", async () => {
    const user = userEvent.setup();
    api.createCharacter.mockResolvedValue(character({ id: "ch-new", name: "Bastian Crowe" }));
    renderPage();

    const dana = await rowFor("Dana Whitlock");
    await user.click(within(dana).getByRole("button", { name: "+ Add a character" }));

    expect(screen.queryByRole("button", { name: "Delete character" })).toBeNull();
    await user.type(await screen.findByLabelText(/Character’s name/), "Bastian Crowe");
    await user.click(screen.getByRole("button", { name: "Save character" }));

    await waitFor(() =>
      expect(api.createCharacter).toHaveBeenCalledWith(
        CAMPAIGN,
        DANA.id,
        expect.objectContaining({ name: "Bastian Crowe" }),
      ),
    );
  });

  it("says what a deletion takes with it before it takes it", async () => {
    const user = userEvent.setup();
    api.deleteCharacter.mockResolvedValue(undefined);
    renderPage();

    const hessa = (await screen.findByText("Hessa Dunn")).closest(".char");
    await user.click(within(hessa).getByRole("button", { name: "Edit character" }));
    await user.click(await screen.findByRole("button", { name: "Delete character" }));

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "Hessa Dunn comes off Marcus Vane’s list, and their downtime and party history go for good. The wiki page is no longer linked to them. The page itself stays, and so does every transcript that names Hessa Dunn.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Delete the character" }));
    await waitFor(() =>
      expect(api.deleteCharacter).toHaveBeenCalledWith(CAMPAIGN, MARCUS.id, "ch-hessa"),
    );
  });

  it("closes the form on Cancel without writing anything", async () => {
    const user = userEvent.setup();
    renderPage();

    const quill = (await screen.findByText("Sister Quill")).closest(".char");
    await user.click(within(quill).getByRole("button", { name: "Edit character" }));
    await user.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByLabelText(/Character’s name/)).toBeNull());
    expect(api.updateCharacter).not.toHaveBeenCalled();
  });
});

/* ── Roles, and who cannot be removed ─────────────────────────────────────── */

describe("Members · roles (CA-040, CA-042, D57, #644)", () => {
  it("lets the owner make somebody a GM, and says so while it goes through", async () => {
    const user = userEvent.setup();
    let release;
    api.setMemberRole.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve({ ...member(MARCUS, { role: "gm" }) });
      }),
    );
    renderPage();

    const marcus = await rowFor("Marcus Vane");
    await user.click(within(marcus).getByRole("button", { name: "Make GM" }));
    expect(await screen.findByRole("button", { name: /Making GM…/ })).toBeInTheDocument();

    release();
    await waitFor(() =>
      expect(api.setMemberRole).toHaveBeenCalledWith(CAMPAIGN, MARCUS.id, "gm"),
    );
  });

  // #644: a campaign with no GM is a legitimate state, so the last GM's row
  // keeps Remove GM. Re-adding a guard here would be the bug.
  it("does not protect the last GM from having the role taken away", async () => {
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: true, owner: PRIYA });
    renderPage();

    const dana = await rowFor("Dana Whitlock");
    expect(within(dana).getByRole("button", { name: "Remove GM" })).toBeEnabled();
  });

  it("never offers to remove the owner, or you", async () => {
    renderPage();
    const dana = await rowFor("Dana Whitlock");
    expect(within(dana).queryByRole("button", { name: "Remove Dana Whitlock" })).toBeNull();
    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByRole("button", { name: "Remove Priya Raghunathan" })).toBeInTheDocument();
  });

  it("lets a GM who is not the owner remove a player but not another GM", async () => {
    auth.user.value = MARCUS;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    api.fetchMembers.mockResolvedValue(
      MEMBERS.map((m) => (m.user_id === MARCUS.id ? { ...m, role: "gm" } : m)),
    );
    renderPage();

    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByRole("button", { name: "Remove Priya Raghunathan" })).toBeInTheDocument();
    const dana = await rowFor("Dana Whitlock");
    expect(within(dana).queryByRole("button", { name: "Remove Dana Whitlock" })).toBeNull();
    // Roles are the owner's, so a GM sees no Make GM / Remove GM at all.
    expect(screen.queryByRole("button", { name: "Make GM" })).toBeNull();
  });

  it("says what removing somebody costs, then removes them", async () => {
    const user = userEvent.setup();
    api.removeMember.mockResolvedValue(undefined);
    renderPage();

    const ade = await rowFor("Ade Bankole");
    await user.click(within(ade).getByRole("button", { name: "Remove Ade Bankole" }));
    const dialog = await screen.findByRole("dialog", { name: "Remove Ade Bankole?" });
    // Once they have gone there is nobody to erase (#1582).
    expect(dialog).toHaveTextContent(
      "What they’ve written stays, and so do recordings of them. To erase those, do it before you remove them.",
    );
    expect(dialog).toHaveTextContent("They lose access to this campaign at once");

    await user.click(within(dialog).getByRole("button", { name: "Remove Ade Bankole" }));
    await waitFor(() => expect(api.removeMember).toHaveBeenCalledWith(CAMPAIGN, ADE.id));
    await waitFor(() => expect(screen.queryByText("Ade Bankole")).toBeNull());
  });
});

describe("Members · the owner stepping down (D57, IS-383)", () => {
  it("is absent while nobody else is GM", async () => {
    renderPage();
    await screen.findByText("Dana Whitlock");
    expect(screen.queryByRole("button", { name: "Step down as GM" })).toBeNull();
  });

  it("is offered once another member is GM, and says what it changes", async () => {
    const user = userEvent.setup();
    api.fetchMembers.mockResolvedValue(
      MEMBERS.map((m) => (m.user_id === MARCUS.id ? { ...m, role: "gm" } : m)),
    );
    api.setMemberRole.mockResolvedValue(member(DANA, { role: "player" }));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Step down as GM" }));
    const dialog = await screen.findByRole("dialog", { name: "Step down as GM?" });
    expect(dialog).toHaveTextContent(
      "Marcus Vane stays GM and runs the table. You stay the owner and can make yourself GM again.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Step down as GM" }));
    await waitFor(() =>
      expect(api.setMemberRole).toHaveBeenCalledWith(CAMPAIGN, DANA.id, "player"),
    );
  });

  // The hiding above is the guarantee; this is the backstop. If the two ever
  // disagree the server's sentence is what the owner reads.
  it("surfaces the server's refusal rather than swallowing it", async () => {
    const user = userEvent.setup();
    api.fetchMembers.mockResolvedValue(
      MEMBERS.map((m) => (m.user_id === MARCUS.id ? { ...m, role: "gm" } : m)),
    );
    // A refusal is a 4xx carrying the server's own sentence, which is shown;
    // a 500's words never are (SH-7, CA-003).
    api.setMemberRole.mockRejectedValue(
      Object.assign(new Error("You are the only GM. Make someone else a GM first."), { status: 409 }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Step down as GM" }));
    const dialog = await screen.findByRole("dialog", { name: "Step down as GM?" });
    await user.click(within(dialog).getByRole("button", { name: "Step down as GM" }));

    expect(
      await screen.findByText("You are the only GM. Make someone else a GM first."),
    ).toBeInTheDocument();
  });

  it("keeps the control off a GM who does not own the campaign", async () => {
    auth.user.value = MARCUS;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    api.fetchMembers.mockResolvedValue(
      MEMBERS.map((m) => (m.user_id === MARCUS.id ? { ...m, role: "gm" } : m)),
    );
    renderPage();

    await screen.findByText("Marcus Vane");
    expect(screen.queryByRole("button", { name: "Step down as GM" })).toBeNull();
  });
});

/* ── Ownership ────────────────────────────────────────────────────────────── */

describe("Members · handing the campaign over (CA-029)", () => {
  it("offers it to somebody at the table, and nothing changes until they accept", async () => {
    const user = userEvent.setup();
    api.offerOwnership.mockResolvedValue({
      id: "of-1",
      to_user: PRIYA,
      from_user: DANA,
      expires_at: new Date(NOW + 7 * 24 * HOUR).toISOString(),
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Hand over ownership…" }));
    await user.selectOptions(await screen.findByLabelText("Offer the campaign to"), PRIYA.id);
    await user.click(screen.getByRole("button", { name: "Offer ownership" }));

    await waitFor(() => expect(api.offerOwnership).toHaveBeenCalledWith(CAMPAIGN, PRIYA.id));
    expect(
      await screen.findByText("You’ve offered this campaign to Priya Raghunathan"),
    ).toBeInTheDocument();
  });

  it("has nobody to hand it to when the owner is alone, and says so", async () => {
    api.fetchMembers.mockResolvedValue([member(DANA, { role: "gm", pronouns: "she/her" })]);
    renderPage();

    await screen.findByText("Dana Whitlock");
    expect(screen.getByText("Add another member first.")).toBeInTheDocument();
    expect(screen.getByText(/Only you so far/)).toBeInTheDocument();
  });

  it("takes the button away while an offer is out, and cancels it from the notice", async () => {
    const user = userEvent.setup();
    api.fetchOwnershipOffer.mockResolvedValue({
      id: "of-1",
      to_user: PRIYA,
      from_user: DANA,
      expires_at: new Date(NOW + 5 * 24 * HOUR).toISOString(),
    });
    api.cancelOwnershipOffer.mockResolvedValue(undefined);
    renderPage();

    expect(
      await screen.findByText("You’ve offered this campaign to Priya Raghunathan"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hand over ownership…" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "Cancel offer" }));
    await waitFor(() => expect(api.cancelOwnershipOffer).toHaveBeenCalledWith(CAMPAIGN));
    expect(await screen.findByRole("button", { name: "Hand over ownership…" })).toBeInTheDocument();
  });
});

/* ── Adding people ────────────────────────────────────────────────────────── */

describe("Members · the name search, in its four states (CA-033, D56)", () => {
  const openAdd = async (user) => {
    await user.click(await screen.findByRole("button", { name: "Add someone" }));
    return screen.findByLabelText("Add someone who already has an account");
  };

  it("says what it can find on a hosted server, before anything is typed", async () => {
    const user = userEvent.setup();
    renderPage();
    await openAdd(user);
    expect(
      screen.getByText(
        "Finds people you’ve played with in another campaign. Anyone else joins with a link.",
      ),
    ).toBeInTheDocument();
  });

  it("…and what it can find on a self-hosted one", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, member_search_scope: "anyone" });
    renderPage();
    await openAdd(user);
    expect(screen.getByText("Finds anyone with an account on this server.")).toBeInTheDocument();
  });

  it("asks once the typing stops, not once a keystroke (#778)", async () => {
    const user = userEvent.setup();
    renderPage();
    const box = await openAdd(user);

    // Three keystrokes in one go, with no pause between them.
    fireEvent.change(box, { target: { value: "j" } });
    fireEvent.change(box, { target: { value: "jo" } });
    fireEvent.change(box, { target: { value: "jon" } });

    await waitFor(() => expect(api.searchNonMembers).toHaveBeenCalled());
    expect(api.searchNonMembers).toHaveBeenCalledTimes(1);
    expect(api.searchNonMembers.mock.calls[0].slice(0, 2)).toEqual([CAMPAIGN, "jon"]);
  });

  it("does not ask for one letter, and says nothing about it (#702)", async () => {
    const user = userEvent.setup();
    renderPage();
    const box = await openAdd(user);

    fireEvent.change(box, { target: { value: "j" } });
    await new Promise((resolve) => setTimeout(resolve, 600));

    expect(api.searchNonMembers).not.toHaveBeenCalled();
    expect(screen.queryByText("Looking…")).not.toBeInTheDocument();
    expect(screen.queryByText("The search didn’t answer.")).not.toBeInTheDocument();
  });

  it("asks at two letters (#702)", async () => {
    const user = userEvent.setup();
    renderPage();
    const box = await openAdd(user);

    fireEvent.change(box, { target: { value: " jo " } });

    await waitFor(() => expect(api.searchNonMembers).toHaveBeenCalledTimes(1));
    expect(api.searchNonMembers.mock.calls[0].slice(0, 2)).toEqual([CAMPAIGN, "jo"]);
  });

  it("never shows an older answer as the answer to what is typed now", async () => {
    const user = userEvent.setup();
    let answerJo;
    api.searchNonMembers.mockImplementation((_id, text) =>
      text === "jo"
        ? new Promise((resolve) => {
            answerJo = () =>
              resolve([
                { user_id: "u-jo", display_name: "Jo Old", avatar_url: null, shared_campaign: null },
              ]);
          })
        : Promise.resolve([
            { user_id: "u-jon", display_name: "Jonah Reed", avatar_url: null, shared_campaign: null },
          ]),
    );
    renderPage();
    const box = await openAdd(user);

    fireEvent.change(box, { target: { value: "jo" } });
    await waitFor(() => expect(answerJo).toBeTypeOf("function"));
    fireEvent.change(box, { target: { value: "jonah" } });
    expect(await screen.findByText("Jonah Reed")).toBeInTheDocument();
    await act(async () => answerJo());
    expect(screen.queryByText("Jo Old")).toBeNull();
  });

  it("says it is looking while it looks", async () => {
    const user = userEvent.setup();
    api.searchNonMembers.mockReturnValue(new Promise(() => {}));
    renderPage();
    await user.type(await openAdd(user), "jo");
    expect(await screen.findByText("Looking…")).toBeInTheDocument();
    expect(screen.getByText("Looking…").closest("[role=status]")).not.toBeNull();
  });

  it("says what each person found is to you (#764)", async () => {
    const user = userEvent.setup();
    api.searchNonMembers.mockResolvedValue([
      {
        user_id: "u-jonah",
        display_name: "Jonah Reed",
        avatar_url: null,
        shared_campaign: { id: "c-lt", name: "Low Tide", is_one_shot: true, is_archived: true },
      },
      {
        user_id: "u-josie",
        display_name: "Josie Hart",
        avatar_url: null,
        shared_campaign: {
          id: "c-bc",
          name: "The Bramble Court",
          is_one_shot: false,
          is_archived: false,
        },
      },
      { user_id: "u-jordi", display_name: "Jordi Vance", avatar_url: null, shared_campaign: null },
    ]);
    renderPage();
    await user.type(await openAdd(user), "jo");

    expect(
      await screen.findByText("Played with you in “Low Tide”, a one-shot"),
    ).toBeInTheDocument();
    expect(screen.getByText("Plays in “The Bramble Court”, with you")).toBeInTheDocument();
    expect(screen.getByText("Not in any of your campaigns")).toBeInTheDocument();
    // How many came back is read out too (#1686).
    expect(screen.getByText("3 people found.").closest("[role=status]")).not.toBeNull();
  });

  it("adds the person on the spot, with no invite and no approval", async () => {
    const user = userEvent.setup();
    api.searchNonMembers.mockResolvedValue([
      { user_id: "u-jonah", display_name: "Jonah Reed", avatar_url: null, shared_campaign: null },
    ]);
    api.addMember.mockResolvedValue(member({ id: "u-jonah", display_name: "Jonah Reed" }));
    renderPage();
    await user.type(await openAdd(user), "jo");
    await user.click(await screen.findByRole("button", { name: "Add" }));

    await waitFor(() => expect(api.addMember).toHaveBeenCalledWith(CAMPAIGN, "u-jonah"));
    expect(await screen.findByText("Jonah Reed")).toBeInTheDocument();
  });

  // CA-225: the one thing this search can never find is somebody who has no
  // account yet, which is most of the people a GM is trying to invite.
  it("offers the link when nobody is found", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(await openAdd(user), "saoirse");

    expect(
      await screen.findByText(
        "No account found for “saoirse”. Send the link instead: they can make an account when they open it.",
      ),
    ).toBeInTheDocument();
    expect(await screen.findByTestId("invite-link")).toHaveTextContent("/join/7fk2qa-amber");
  });
});

describe("Members · the invite link (CA-026, CA-031, CA-012)", () => {
  it("opens the newest link ready to copy, and closes again", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Invite players" }));
    expect(await screen.findByTestId("invite-link")).toHaveTextContent("/join/7fk2qa-amber");
    expect(screen.getByText(/“Autumn table”/)).toBeInTheDocument();
    expect(
      screen.getByText(
        "Anyone with it can ask to join. You approve each person before they see anything.",
      ),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Hide invite" }));
    await waitFor(() => expect(screen.queryByTestId("invite-link")).toBeNull());
  });

  it("says a link is used straight away when nobody has to be approved", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, join_requires_approval: false });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Invite players" }));
    expect(await screen.findByText("Anyone with it joins straight away.")).toBeInTheDocument();
  });

  it("offers to make the first one when there is none", async () => {
    const user = userEvent.setup();
    invites.listCampaignInvites.mockResolvedValue([]);
    invites.createCampaignInvite.mockResolvedValue(INVITE);
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Invite players" }));
    await user.click(await screen.findByRole("button", { name: "Create an invite link" }));

    await waitFor(() => expect(invites.createCampaignInvite).toHaveBeenCalled());
    expect(await screen.findByTestId("invite-link")).toBeInTheDocument();
  });
});

describe("Members · waiting for you to approve (CA-032)", () => {
  beforeEach(() => {
    invites.listJoinRequests.mockResolvedValue(REQUESTS);
  });

  it("lists them apart from the members, with how long they have waited", async () => {
    renderPage();
    expect(
      await screen.findByRole("heading", { name: "Waiting for you to approve · 2" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Used the link labeled “Autumn table” · 2 hours ago"),
    ).toBeInTheDocument();
    expect(screen.getByText("Used an invite link · yesterday")).toBeInTheDocument();
    expect(
      screen.getByText(
        "You haven’t approved them to view the campaign yet.",
      ),
    ).toBeInTheDocument();
  });

  it("approves one, and the row says so while it goes through", async () => {
    const user = userEvent.setup();
    let release;
    invites.approveJoinRequest.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve(undefined);
      }),
    );
    renderPage();

    const row = (await screen.findByText("Jonah Reed")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Approve" }));
    expect(await within(row).findByRole("button", { name: /Approving…/ })).toBeInTheDocument();
    // The other row still works.
    const other = screen.getByText("Saoirse Bell").closest("li");
    expect(within(other).getByRole("button", { name: "Approve" })).toBeEnabled();

    release();
    await waitFor(() => expect(invites.approveJoinRequest).toHaveBeenCalledWith(CAMPAIGN, "jr-jonah"));
  });

  it("declines one without adding them", async () => {
    const user = userEvent.setup();
    invites.declineJoinRequest.mockResolvedValue(undefined);
    renderPage();

    const row = (await screen.findByText("Saoirse Bell")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Decline" }));

    await waitFor(() =>
      expect(invites.declineJoinRequest).toHaveBeenCalledWith(CAMPAIGN, "jr-saoirse"),
    );
    await waitFor(() => expect(screen.queryByText("Saoirse Bell")).toBeNull());
    expect(api.fetchMembers).toHaveBeenCalledTimes(1);
  });
});

/* ── An import that never finished ────────────────────────────────────────── */

describe("Members · imported, with nobody attached (CA-047 to CA-050)", () => {
  beforeEach(() => {
    api.fetchUnlinkedMembers.mockResolvedValue([STUB]);
  });

  it("names what the file said was theirs, and links the page it named", async () => {
    renderPage();
    expect(
      await screen.findByRole("heading", { name: "Imported, with nobody attached · 1" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Player owner of “House Crane”")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Halvard Crane" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/wiki/e-halvard`,
    );
  });

  it("attaches the stub to an account through the same search", async () => {
    const user = userEvent.setup();
    api.searchNonMembers.mockResolvedValue([
      {
        user_id: "u-hal",
        display_name: "Hal Brennan",
        avatar_url: null,
        shared_campaign: { id: "c-lt", name: "Low Tide", is_one_shot: true, is_archived: true },
      },
    ]);
    api.assignUnlinkedMember.mockResolvedValue(
      member({ id: "u-hal", display_name: "Hal Brennan" }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Attach to an account" }));
    await user.type(await screen.findByLabelText("Whose account is Halvard Crane?"), "hal");
    await user.click(await screen.findByRole("button", { name: "Attach" }));

    await waitFor(() =>
      expect(api.assignUnlinkedMember).toHaveBeenCalledWith(CAMPAIGN, "st-halvard", "u-hal"),
    );
    expect(await screen.findByText("Hal Brennan")).toBeInTheDocument();
  });

  it("says so when nobody by that name is outside this table", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Attach to an account" }));
    await user.type(await screen.findByLabelText("Whose account is Halvard Crane?"), "zed");

    expect(
      await screen.findByText(
        "Nobody by that name who isn’t already at this table. They may need an invite first.",
      ),
    ).toBeInTheDocument();
  });

  it("is the GM's alone", async () => {
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    renderPage();
    await screen.findByText("Dana Whitlock");
    expect(api.fetchUnlinkedMembers).not.toHaveBeenCalled();
    expect(screen.queryByText("Halvard Crane")).toBeNull();
  });
});

/* ── Erasing somebody's recordings ────────────────────────────────────────── */

describe("Members · how far an erase reaches, in words (#778)", () => {
  it("names each thing it takes, and only what it takes", () => {
    expect(eraseReach("Ade", { sessions: 11, recordings: 11, transcripts: 0, quotes: 0 })).toBe(
      "It can’t be undone: it takes Ade’s audio from 11 sessions.",
    );
    expect(eraseReach("Ade", { sessions: 3, recordings: 0, transcripts: 3, quotes: 1 })).toBe(
      "It can’t be undone: it takes Ade’s lines from 3 transcripts and 1 quote attributed to them.",
    );
    expect(eraseReach("Ade", { sessions: 1, recordings: 1, transcripts: 1, quotes: 0 })).toBe(
      "It can’t be undone: it takes Ade’s audio from 1 session and their lines from 1 transcript.",
    );
  });

  const none = { sessions: 0, recordings: 0, transcripts: 0, quotes: 0 };

  it("says a room recording goes with everyone in it, before it is agreed to (#1584)", () => {
    expect(eraseReach("Ade", { ...none, sessions: 1, transcripts: 1, room_recordings: 1 })).toBe(
      "It can’t be undone: it takes Ade’s lines from 1 transcript. All the audio of 1 recording of the whole room goes too, with everyone’s voices in it.",
    );
  });

  it("counts what they typed in Foundry", () => {
    expect(eraseReach("Ade", { ...none, sessions: 1, foundry_chat: 2 })).toBe(
      "It can’t be undone: it takes 2 messages Ade typed in Foundry.",
    );
    expect(eraseReach("Ade", { ...none, sessions: 1, quotes: 1, foundry_chat: 1 })).toBe(
      "It can’t be undone: it takes 1 quote attributed to Ade and 1 message they typed in Foundry.",
    );
  });

  it("never says there is nothing when something was left for a person to check", () => {
    const check =
      "Lines, quotes and messages that may be somebody else’s stay. Check those by hand afterwards.";
    for (const left of ["quotes_withheld", "sessions_to_review", "foundry_chat_withheld"]) {
      expect(eraseReach("Ade", { ...none, [left]: 1 })).toBe(check);
    }
    expect(eraseReach("Ade", { ...none, recordings_not_ready: 1 })).toBe(
      "1 recording with Ade’s voice isn’t ready to erase yet. Erase again once it’s transcribed.",
    );
  });

  it("says what it always said while there is no count", () => {
    expect(eraseReach("Ade", null)).toBe(
      "It can’t be undone, and it runs across every session this campaign has recorded.",
    );
  });
});

describe("Members · erasing a member's recordings (CA-203 to CA-206, CA-004)", () => {
  const openErase = async (user) => {
    const ade = await rowFor("Ade Bankole");
    await user.click(within(ade).getByRole("button", { name: "Erase recordings" }));
    return screen.findByRole("dialog");
  };

  it("is never offered on your own row (CA-041)", async () => {
    renderPage();
    const dana = await rowFor("Dana Whitlock");
    expect(within(dana).queryByRole("button", { name: "Erase recordings" })).toBeNull();
  });

  it("says exactly what it reaches, counted by the erase itself (#778)", async () => {
    const user = userEvent.setup();
    renderPage();
    const dialog = await openErase(user);

    expect(dialog).toHaveTextContent(
      "This removes Ade Bankole’s voice from every recording this campaign holds, redacts their lines from every transcript, and deletes any quote attributed to them.",
    );
    await waitFor(() =>
      expect(dialog).toHaveTextContent(
        "It can’t be undone: it takes Ade Bankole’s audio from 11 sessions, their lines from 9 transcripts and 2 quotes attributed to them.",
      ),
    );
    expect(api.fetchMemberRecordings).toHaveBeenCalledWith(CAMPAIGN, ADE.id);
  });

  it("says what it has always said until the count is in", async () => {
    const user = userEvent.setup();
    api.fetchMemberRecordings.mockReturnValue(new Promise(() => {}));
    renderPage();
    const dialog = await openErase(user);

    expect(dialog).toHaveTextContent(
      "It can’t be undone, and it runs across every session this campaign has recorded.",
    );
  });

  it("…and if the count cannot be had, rather than a number it does not know", async () => {
    const user = userEvent.setup();
    api.fetchMemberRecordings.mockRejectedValue(broke());
    renderPage();
    const dialog = await openErase(user);

    await waitFor(() => expect(api.fetchMemberRecordings).toHaveBeenCalled());
    await act(async () => {});
    expect(dialog).toHaveTextContent(
      "It can’t be undone, and it runs across every session this campaign has recorded.",
    );
  });

  it("says so when nothing this campaign holds has them in it", async () => {
    const user = userEvent.setup();
    api.fetchMemberRecordings.mockResolvedValue({
      sessions: 0,
      recordings: 0,
      transcripts: 0,
      quotes: 0,
    });
    renderPage();
    const dialog = await openErase(user);

    await waitFor(() =>
      expect(dialog).toHaveTextContent(
        "Nothing this campaign still holds has Ade Bankole in it: no recording of their voice, no line in a transcript and no quote.",
      ),
    );
  });

  // D12's third tier: the name has to be typed, and a near miss is not it.
  it("will not go until the name is typed exactly", async () => {
    const user = userEvent.setup();
    renderPage();
    const dialog = await openErase(user);

    const go = within(dialog).getByRole("button", { name: "Erase the recordings" });
    expect(go).toHaveAttribute("aria-disabled", "true");
    expect(dialog).toHaveTextContent("Type “Ade Bankole” to continue.");

    await user.type(within(dialog).getByLabelText(/Type/), "Ade");
    await user.click(go);
    expect(api.eraseMemberRecordings).not.toHaveBeenCalled();

    await user.type(within(dialog).getByLabelText(/Type/), " Bankole");
    await user.click(within(dialog).getByRole("button", { name: "Erase the recordings" }));
    await waitFor(() =>
      expect(api.eraseMemberRecordings).toHaveBeenCalledWith(CAMPAIGN, ADE.id),
    );
  });

  // D94, #797: erasure never regenerates summaries — recaps stay as written,
  // and there is nothing left for a GM to toggle.
  it("says recaps stay as written, and offers no regenerate control", async () => {
    const user = userEvent.setup();
    renderPage();
    const dialog = await openErase(user);

    expect(dialog).toHaveTextContent(
      "Recaps and summaries stay as written, so the story that was told stays whole.",
    );
    expect(
      within(dialog).queryByRole("switch", { name: "Rewrite the summaries afterwards" }),
    ).toBeNull();
  });

  // CA-004: it runs in the background, so the page says so and lets the GM go.
  it("says it is queued, and keeps saying so", async () => {
    const user = userEvent.setup();
    api.eraseMemberRecordings.mockResolvedValue(undefined);
    renderPage();
    const dialog = await openErase(user);
    await user.type(within(dialog).getByLabelText(/Type/), "Ade Bankole");
    await user.click(within(dialog).getByRole("button", { name: "Erase the recordings" }));

    expect(await screen.findByText("Erasure queued")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Wayside Table is removing Ade Bankole’s voice from every recorded session. It continues if you leave this page.",
      ),
    ).toBeInTheDocument();
  });

  it("says when it did not start, and changes nothing (CA-206)", async () => {
    const user = userEvent.setup();
    api.eraseMemberRecordings.mockRejectedValue(broke("Internal server error"));
    renderPage();
    const dialog = await openErase(user);
    await user.type(within(dialog).getByLabelText(/Type/), "Ade Bankole");
    await user.click(within(dialog).getByRole("button", { name: "Erase the recordings" }));

    expect(
      await screen.findByText("Wayside Table couldn’t start the erasure. Nothing has changed. Try again."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Internal server error/)).toBeNull();
    expect(screen.queryByText("Erasure queued")).toBeNull();
  });
});

/* ── Leaving ──────────────────────────────────────────────────────────────── */

describe("Members · leaving (CA-028, #644)", () => {
  it("is never offered to the owner, who hands the campaign over first", async () => {
    renderPage();
    await screen.findByText("Dana Whitlock");
    expect(screen.queryByRole("button", { name: "Leave the campaign" })).toBeNull();
  });

  it("is offered to a player", async () => {
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    renderPage();
    expect(
      await screen.findByRole("button", { name: "Leave the campaign" }),
    ).toBeInTheDocument();
  });

  // #644 again, from the other side: the last GM may go.
  it("is offered to a GM who does not own the campaign", async () => {
    auth.user.value = MARCUS;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    api.fetchMembers.mockResolvedValue(
      MEMBERS.map((m) =>
        m.user_id === MARCUS.id
          ? { ...m, role: "gm" }
          : m.user_id === DANA.id
            ? { ...m, role: "player" }
            : m,
      ),
    );
    renderPage();
    expect(
      await screen.findByRole("button", { name: "Leave the campaign" }),
    ).toBeInTheDocument();
  });

  it("asks before it goes", async () => {
    const user = userEvent.setup();
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    api.leaveCampaign.mockResolvedValue(undefined);
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Leave the campaign" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("You’d need a new invite to come back.");

    expect(dialog).toHaveTextContent(
      "What you’ve written stays, and so do recordings of you. To have those erased, ask a GM before you leave.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Leave the campaign" }));
    await waitFor(() => expect(api.leaveCampaign).toHaveBeenCalledWith(CAMPAIGN));
  });
});

/* ── What a player gets ───────────────────────────────────────────────────── */

describe("Members · what a player gets", () => {
  beforeEach(() => {
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
  });

  it("is the same page with the controls gone", async () => {
    renderPage();
    await screen.findByText("Dana Whitlock");
    for (const name of ["Make GM", "Remove Ade Bankole", "Erase recordings", "Add someone", "Invite players"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(invites.listJoinRequests).not.toHaveBeenCalled();
  });

  it("can still edit their own character and nobody else's", async () => {
    renderPage();
    const ossian = (await screen.findByText("Ossian Vale")).closest(".char");
    expect(within(ossian).getByRole("button", { name: "Edit character" })).toBeInTheDocument();
    const wren = screen.getByText("Wren Halloway").closest(".char");
    expect(within(wren).queryByRole("button", { name: "Edit character" })).toBeNull();
  });
});

/* ── When something goes wrong ────────────────────────────────────────────── */

describe("Members · when it does not work (CA-003)", () => {
  it("says what did not happen, in the server's own words, and dismisses", async () => {
    const user = userEvent.setup();
    api.removeMember.mockRejectedValue(Object.assign(new Error("That member is the campaign's owner."), { status: 403 }));
    renderPage();

    const ade = await rowFor("Ade Bankole");
    await user.click(within(ade).getByRole("button", { name: "Remove Ade Bankole" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Remove Ade Bankole" }));

    const banner = (await screen.findByText("Wayside Table couldn’t remove Ade Bankole")).closest(".banner");
    expect(banner).toHaveTextContent("That member is the campaign's owner.");
    // Nothing has changed: she is still on the roster.
    expect(screen.getByText("Ade Bankole")).toBeInTheDocument();

    await user.click(within(banner).getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(screen.queryByText("Wayside Table couldn’t remove Ade Bankole")).toBeNull());
  });

  it("says what it is waiting for", async () => {
    api.fetchMembers.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Reading who’s at this table…")).toBeInTheDocument();
  });

  it("offers Try again when the table will not load", async () => {
    const user = userEvent.setup();
    api.fetchMembers.mockRejectedValueOnce(broke());
    renderPage();

    const banner = (await screen.findByText("Wayside Table couldn’t load who’s at this table")).closest(".banner");
    expect(banner).toHaveTextContent("Try again in a moment.");

    api.fetchMembers.mockResolvedValue(MEMBERS);
    await user.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Dana Whitlock")).toBeInTheDocument();
  });
});

/* ── The sentences, on their own ──────────────────────────────────────────── */

describe("the words this page computes", () => {
  it("counts the table without explaining it", () => {
    expect(leadFor({ total: 6, playing: 5, past: 1 })).toBe(
      "6 people, 5 of them playing a character, and 1 character who is no longer played.",
    );
    expect(leadFor({ total: 2, playing: 0, past: 0 })).toBe(
      "2 people, none of them playing a character yet.",
    );
    expect(leadFor({ total: 1, playing: 0, past: 0, alone: true })).toMatch(/^Only you so far/);
  });

  it("turns a shared campaign into a sentence (D56, #764)", () => {
    expect(relationship(null)).toBe("Not in any of your campaigns");
    // `is_archived`, not "current": a member row is hard-deleted, so "still in
    // it" was always true. What the sentence turns on is whether it is over.
    expect(relationship({ name: "Low Tide", is_one_shot: true, is_archived: true })).toBe(
      "Played with you in “Low Tide”, a one-shot",
    );
    expect(relationship({ name: "The Bramble Court", is_one_shot: false, is_archived: false })).toBe(
      "Plays in “The Bramble Court”, with you",
    );
  });

  it("names every campaign you share, running ones first, not just the newest (owner, 2026-12-11)", () => {
    const c = (name, is_archived = false) => ({ name, is_one_shot: false, is_archived });
    expect(relationship([c("Demo Campaign"), c("A Merry Band of Thieves")])).toBe(
      "Plays in “Demo Campaign” and “A Merry Band of Thieves”, with you",
    );
    expect(relationship([c("Demo Campaign"), c("World Quest"), c("Low Tide", true)])).toBe(
      "Plays in “Demo Campaign” and “World Quest”, with you; played with you in “Low Tide”",
    );
    expect(relationship([c("Low Tide", true), c("Salt Road", true)])).toBe("Played with you in “Low Tide” and “Salt Road”");
    expect(relationship([c("A"), c("B"), c("C"), c("D"), c("E")])).toBe("Plays in “A”, “B”, “C” and 2 more, with you");
    expect(relationship([])).toBe("Not in any of your campaigns");
  });

  it("says which instance rule is in force", () => {
    expect(scopeLine("anyone")).toMatch(/anyone with an account on this server/);
    expect(scopeLine("played_with")).toMatch(/people you’ve played with/);
  });

  it("measures a wait against a given now, never the clock", () => {
    expect(agoText(ago(30_000), NOW)).toBe("just now");
    expect(agoText(ago(90_000), NOW)).toBe("a minute ago");
    expect(agoText(ago(2 * HOUR), NOW)).toBe("2 hours ago");
    expect(agoText(ago(30 * HOUR), NOW)).toBe("yesterday");
    expect(agoText(ago(72 * HOUR), NOW)).toBe("3 days ago");
    expect(agoText(null, NOW)).toBeNull();
  });
});

/* ── Lane 11 PR 15: the sheet, and starting a character ─────────────────── */

describe("Members · the sheet and starting a character (IS-416, Q7)", () => {
  const WITH_SHEET = [
    { ...ENTRIES[0], sheet: { id: "s-ossian", entity_kind: "character", status: "active", can_edit: true } },
    ENTRIES[1],
  ];

  it("opens the sheet of a character that has one, and only that one", async () => {
    api.fetchLoreEntries.mockResolvedValue(WITH_SHEET);
    renderPage();
    const link = await screen.findByRole("link", { name: "Open the sheet, Ossian Vale" });
    expect(link).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/wiki/e-ossian/sheet`);
    expect(screen.getAllByRole("link", { name: /^Open the sheet/ })).toHaveLength(1);
  });

  it("does not offer the sheet of a character still being started", async () => {
    api.fetchLoreEntries.mockResolvedValue([
      { ...ENTRIES[0], sheet: { id: "s-ossian", entity_kind: "character", status: "creating", can_edit: true } },
      ENTRIES[1],
    ]);
    renderPage();
    await screen.findByText("Ossian Vale");
    expect(screen.queryByRole("link", { name: /^Open the sheet/ })).not.toBeInTheDocument();
  });

  it("offers a GM a start for anyone, and a player one for themselves only", async () => {
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    const start = within(marcus).getByRole("link", { name: "Start a character for Marcus Vane" });
    expect(start).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/characters/new?for=u-marcus`);
  });

  it("gives a player their own row's Start a character, and no one else's", async () => {
    auth.user.value = PRIYA;
    renderPage();
    const priya = await rowFor("Priya Raghunathan");
    expect(within(priya).getByRole("link", { name: "Start a character" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/characters/new`,
    );
    const marcus = await rowFor("Marcus Vane");
    expect(within(marcus).queryByRole("link", { name: /Start a character/ })).not.toBeInTheDocument();
  });

  it("offers Import from Pathbuilder beside Start a character only in a Pathfinder 2e campaign (#1388)", async () => {
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    expect(within(marcus).queryByRole("button", { name: /Import from Pathbuilder/ })).not.toBeInTheDocument();
  });

  it("opens the new-character import for that member (#1388)", async () => {
    api.fetchCampaign.mockResolvedValue({
      ...CAMPAIGN_ROW,
      game_system_ref: { id: "gs-pf2e", key: "pf2e", name: "Pathfinder Second Edition", short_name: "PF2e" },
    });
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    await userEvent.click(within(marcus).getByRole("button", { name: "Import from Pathbuilder for Marcus Vane…" }));
    expect(await screen.findByRole("dialog", { name: "Import from Pathbuilder" })).toBeInTheDocument();
  });

  it("carries on with a character left half-made, under the person it is for", async () => {
    sheetsApi.fetchCreations.mockResolvedValue([
      { sheet_id: "s-tam", name: "Tam Ridley", for_user_id: "u-marcus", for_name: "Marcus Vane" },
      { sheet_id: "s-new", name: null, for_user_id: "u-ade", for_name: "Ade Bankole" },
    ]);
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    const carry = await within(marcus).findByRole("link", { name: "Continue with Tam Ridley" });
    expect(carry).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/sheets/s-tam/start`);
    const ade = await rowFor("Ade Bankole");
    expect(within(ade).getByRole("link", { name: "Continue with a new character" })).toBeInTheDocument();
    expect(within(await rowFor("Priya Raghunathan")).queryByRole("link", { name: /^Carry on/ })).not.toBeInTheDocument();
  });

  it("still draws the page when the waiting list wouldn’t load", async () => {
    sheetsApi.fetchCreations.mockRejectedValue(new Error("no"));
    renderPage();
    expect(await screen.findByText("Marcus Vane")).toBeInTheDocument();
  });
});

describe("Members · Carry on sits under the character it is for", () => {
  it("puts it inside that character's own block", async () => {
    sheetsApi.fetchCreations.mockResolvedValue([
      { sheet_id: "s-wren", name: "Wren Halloway", for_user_id: "u-marcus", character_id: "ch-wren", lore_entry_id: null },
    ]);
    renderPage();
    const carry = await screen.findByRole("link", { name: "Continue with Wren Halloway" });
    const block = carry.closest(".chars > div");
    expect(within(block).getByText("Wren Halloway", { selector: ".char__name" })).toBeInTheDocument();
    expect(within(block).queryByText("Hessa Dunn")).not.toBeInTheDocument();
  });
});

describe("Members · Start a character on an existing character", () => {
  it("carries the character's id, and whose it is when the GM starts it for someone else", async () => {
    renderPage();
    const marcus = await rowFor("Marcus Vane");
    const link = within(marcus).getByRole("link", { name: "Start a character for Wren Halloway" });
    expect(link).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/characters/new?character=ch-wren&for=u-marcus`);
  });

  it("is not offered for a character that has a sheet, a past one, or one being started", async () => {
    api.fetchLoreEntries.mockResolvedValue([
      { ...ENTRIES[0], sheet: { id: "s-ossian", entity_kind: "character", status: "active", can_edit: true } },
      ENTRIES[1],
    ]);
    sheetsApi.fetchCreations.mockResolvedValue([
      { sheet_id: "s-wren", name: "Wren Halloway", for_user_id: "u-marcus", character_id: "ch-wren", lore_entry_id: null },
    ]);
    renderPage();
    await screen.findByText("Marcus Vane");
    await screen.findByRole("link", { name: "Continue with Wren Halloway" });
    expect(screen.queryByRole("link", { name: "Start a character for Ossian Vale" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Start a character for Wren Halloway" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Start a character for Hessa Dunn" })).not.toBeInTheDocument();
  });
});

/* ── Foundry (#8): the line under a character and the GM's block ──────────── */

describe("Members · Foundry characters (#8)", () => {
  const SUMMARY = { level: 8, class: "Investigator", ancestry: "Skeleton", hp: { value: 106, max: 106 }, ac: 23 };
  const FOUNDRY = { document_id: "a1", summary: SUMMARY, synced_at: ago(5 * 60_000), in_world: true };
  const withFoundry = (foundry) => [
    member(DANA, { role: "gm" }),
    member(PRIYA, { characters: [{ ...OSSIAN, foundry }] }),
    member(ADE, { characters: [QUILL] }),
  ];
  const ACTORS = (over = {}) => ({
    synced_at: ago(5 * 60_000),
    connected: true,
    supported: true,
    actors: [
      { document_id: "a1", name: "Ossian", owners: [], summary: SUMMARY, character_id: "ch-ossian" },
      { document_id: "a2", name: "Skell Eton", owners: [], summary: null, character_id: null },
    ],
    ...over,
  });

  it("prints the line under a character that has one", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    renderPage();
    expect(
      await screen.findByText(
        "Foundry: Level 8 Investigator · Skeleton · HP 106/106 · AC 23 · refreshed 5 minutes ago",
      ),
    ).toBeInTheDocument();
  });

  it("leaves out the parts that are missing", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry({ ...FOUNDRY, summary: { level: 3, ac: 17 } }));
    renderPage();
    expect(await screen.findByText("Foundry: Level 3 · AC 17 · refreshed 5 minutes ago")).toBeInTheDocument();
  });

  it("prints a Honey Heist bear's two stats", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry({ ...FOUNDRY, summary: { bear: 4, criminal: 2 } }));
    renderPage();
    expect(await screen.findByText("Foundry: Bear 4 · Criminal 2 · refreshed 5 minutes ago")).toBeInTheDocument();
  });

  it("says so when the actor is not in the world", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry({ ...FOUNDRY, in_world: false }));
    renderPage();
    expect(await screen.findByText("Foundry: not in the world now")).toBeInTheDocument();
  });

  it("prints no line when there is no foundry", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(null));
    renderPage();
    await screen.findByText("Ossian Vale");
    expect(screen.queryByText(/^Foundry:/)).toBeNull();
  });

  it("hides the GM block from a player, and without asking", async () => {
    auth.user.value = PRIYA;
    // The previous test's GM page can ask once more after the mocks are
    // cleared and before it is torn down; that call is not this page's.
    foundryApi.fetchFoundryActors.mockClear();
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    renderPage();
    await screen.findByText(/^Foundry: Level 8/);
    expect(foundryApi.fetchFoundryActors).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Refresh characters" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Unlink/ })).toBeNull();
  });

  it("hides the block when the adapter does not support members", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS({ supported: false }));
    renderPage();
    await screen.findByText(/^Foundry: Level 8/);
    await waitFor(() => expect(foundryApi.fetchFoundryActors).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Refresh characters" })).toBeNull();
  });

  it("shows the GM the block with when it was refreshed", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    renderPage();
    expect(await screen.findByRole("button", { name: "Refresh characters" })).toBeInTheDocument();
    expect(screen.getByText("refreshed 5 minutes ago", { selector: ".char__meta" })).toBeInTheDocument();
  });

  it("says not refreshed yet before the first snapshot", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(null));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS({ synced_at: null, actors: [] }));
    renderPage();
    expect(await screen.findByText("not refreshed yet")).toBeInTheDocument();
  });

  it("reloads the members after a refresh, so a newly linked character shows its line", async () => {
    api.fetchMembers.mockResolvedValueOnce(withFoundry(null));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    foundryApi.refreshFoundryActors.mockResolvedValue({ detail: "Wayside Table asked the Foundry world for its characters." });
    renderPage();
    await screen.findByText("Ossian Vale");
    const button = await screen.findByRole("button", { name: "Refresh characters" });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
      fireEvent.click(button);
      await screen.findByText("Wayside Table asked the Foundry world for its characters.");
      expect(screen.queryByText(/^Foundry: Level 8/)).toBeNull();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3500);
      });
    } finally {
      vi.useRealTimers();
    }
    expect(await screen.findByText(/^Foundry: Level 8/)).toBeInTheDocument();
  });

  it("says the world has no player characters when it answered with none", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(null));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS({ actors: [] }));
    renderPage();
    expect(await screen.findByText(FOUNDRY_NO_CHARACTERS)).toBeInTheDocument();
  });

  it("does not say so when there are actors", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(null));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    renderPage();
    await screen.findByRole("button", { name: "Refresh characters" });
    expect(screen.queryByText(FOUNDRY_NO_CHARACTERS)).toBeNull();
  });

  it("does not say so before the first snapshot", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(null));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS({ synced_at: null, actors: [] }));
    renderPage();
    await screen.findByText("not refreshed yet");
    expect(screen.queryByText(FOUNDRY_NO_CHARACTERS)).toBeNull();
  });

  it("says the world was asked on a 202", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    foundryApi.refreshFoundryActors.mockResolvedValue({ detail: "Wayside Table asked the Foundry world for its characters." });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Refresh characters" }));
    expect(await screen.findByText("Wayside Table asked the Foundry world for its characters.")).toBeInTheDocument();
    expect(foundryApi.refreshFoundryActors).toHaveBeenCalledWith(CAMPAIGN);
  });

  it("shows the server's words on a 409", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    foundryApi.refreshFoundryActors.mockRejectedValue(
      Object.assign(new Error("The Foundry world isn't open. Open it, and the characters refresh by themselves."), {
        status: 409,
      }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Refresh characters" }));
    expect(await screen.findByText(/The Foundry world isn't open/)).toBeInTheDocument();
  });

  it("counts the unlinked ones, singular and plural", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    renderPage();
    expect(await screen.findByText("1 Foundry character isn’t linked:")).toBeInTheDocument();
    expect(screen.getByText("Skell Eton")).toBeInTheDocument();
  });

  it("uses the plural for two", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(
      ACTORS({
        actors: [
          { document_id: "a2", name: "Skell Eton", owners: [], summary: null, character_id: null },
          { document_id: "a3", name: "Brenna", owners: [], summary: null, character_id: null },
        ],
      }),
    );
    renderPage();
    expect(await screen.findByText("2 Foundry characters aren’t linked:")).toBeInTheDocument();
  });

  it("links an actor to the chosen character", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    foundryApi.linkFoundryActor.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Link to… Skell Eton" }));
    await userEvent.selectOptions(screen.getByLabelText("Choose a character for Skell Eton"), "ch-quill");
    await userEvent.click(screen.getByRole("button", { name: "Link" }));
    await waitFor(() =>
      expect(foundryApi.linkFoundryActor).toHaveBeenCalledWith(CAMPAIGN, "ch-quill", "a2"),
    );
    await waitFor(() => expect(api.fetchMembers).toHaveBeenCalledTimes(2));
  });

  it("unlinks with null", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    foundryApi.linkFoundryActor.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Unlink, Ossian Vale" }));
    await waitFor(() =>
      expect(foundryApi.linkFoundryActor).toHaveBeenCalledWith(CAMPAIGN, "ch-ossian", null),
    );
  });

  it("changes a link to another actor", async () => {
    api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
    foundryApi.fetchFoundryActors.mockResolvedValue(ACTORS());
    foundryApi.linkFoundryActor.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Change, Ossian Vale" }));
    await userEvent.selectOptions(screen.getByLabelText("Choose a Foundry character for Ossian Vale"), "a2");
    await userEvent.click(screen.getByRole("button", { name: "Link" }));
    await waitFor(() =>
      expect(foundryApi.linkFoundryActor).toHaveBeenCalledWith(CAMPAIGN, "ch-ossian", "a2"),
    );
  });
  describe("Foundry users (#1427)", () => {
    const WITH_USERS = (users) => ACTORS({ users });
    const USERS = [
      { user_id: "U1", name: "annie", is_gm: false, member_id: "u-priya", link_source: "auto" },
      { user_id: "U2", name: "lurker", is_gm: false, member_id: null, link_source: null },
      { user_id: "G1", name: "Dana", is_gm: true, member_id: "u-dana", link_source: "gm" },
    ];

    it("lists each Foundry user with its member and the GM's actions", async () => {
      api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
      foundryApi.fetchFoundryActors.mockResolvedValue(WITH_USERS(USERS));
      renderPage();
      expect(await screen.findByText(FOUNDRY_USERS_TITLE)).toBeInTheDocument();
      expect(screen.getByText("Dana (GM)")).toBeInTheDocument();
      expect(screen.getByText(FOUNDRY_USER_NOT_LINKED)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Change, annie" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Unlink, annie" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Link to…, lurker" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Unlink, lurker" })).toBeNull();
    });

    it("says nothing when the world sent no users", async () => {
      api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
      foundryApi.fetchFoundryActors.mockResolvedValue(WITH_USERS([]));
      renderPage();
      await screen.findByRole("button", { name: "Refresh characters" });
      expect(screen.queryByText(FOUNDRY_USERS_TITLE)).toBeNull();
    });

    it("links a Foundry user to the chosen member", async () => {
      api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
      foundryApi.fetchFoundryActors.mockResolvedValue(WITH_USERS(USERS));
      foundryApi.linkFoundryUser.mockResolvedValue({});
      renderPage();
      await userEvent.click(await screen.findByRole("button", { name: "Link to…, lurker" }));
      await userEvent.selectOptions(screen.getByLabelText("Choose a member for lurker"), "u-ade");
      await userEvent.click(screen.getByRole("button", { name: "Link" }));
      await waitFor(() => expect(foundryApi.linkFoundryUser).toHaveBeenCalledWith(CAMPAIGN, "U2", "u-ade"));
    });

    it("unlinks a Foundry user", async () => {
      api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
      foundryApi.fetchFoundryActors.mockResolvedValue(WITH_USERS(USERS));
      foundryApi.linkFoundryUser.mockResolvedValue({});
      renderPage();
      await userEvent.click(await screen.findByRole("button", { name: "Unlink, annie" }));
      await waitFor(() => expect(foundryApi.linkFoundryUser).toHaveBeenCalledWith(CAMPAIGN, "U1", null));
    });

    it("shows the failure in words", async () => {
      api.fetchMembers.mockResolvedValue(withFoundry(FOUNDRY));
      foundryApi.fetchFoundryActors.mockResolvedValue(WITH_USERS(USERS));
      foundryApi.linkFoundryUser.mockRejectedValue(new Error("boom"));
      renderPage();
      await userEvent.click(await screen.findByRole("button", { name: "Unlink, annie" }));
      expect(await screen.findByText(/boom|Wayside Table couldn’t link the Foundry user/)).toBeInTheDocument();
    });
  });
});

describe("failures and races on this page (#1681, #1682)", () => {
  const openForm = async (user) => {
    const [first] = await screen.findAllByRole("button", { name: /^Edit character/ });
    await user.click(first);
    return screen.findByLabelText(/Character’s name/);
  };

  it("asks before another character’s form discards this one’s changes", async () => {
    const user = userEvent.setup();
    renderPage();

    const box = await openForm(user);
    await user.type(box, " the Bold");
    await user.click(screen.getAllByRole("button", { name: "+ Add a character" })[0]);

    const dialog = await screen.findByRole("dialog", { name: "Discard your changes?" });
    expect(screen.getByLabelText(/Character’s name/).value).toMatch(/the Bold$/);
    await user.click(within(dialog).getByRole("button", { name: "Discard the changes" }));
    expect(screen.getByLabelText(/Character’s name/)).toHaveValue("");
  });

  it("keeps the form open on what was typed while its save was on its way", async () => {
    let finish;
    api.updateCharacter.mockImplementation(
      (_campaign, _user, id, body) =>
        new Promise((resolve) => {
          finish = () => resolve({ ...WREN, ...body, id });
        }),
    );
    const user = userEvent.setup();
    renderPage();

    const box = await openForm(user);
    await user.type(box, " One");
    await user.click(screen.getByRole("button", { name: "Save character" }));
    await waitFor(() => expect(finish).toBeTruthy());
    fireEvent.change(box, { target: { value: "Typed later" } });
    await act(async () => finish());

    expect(screen.getByLabelText(/Character’s name/)).toHaveValue("Typed later");
  });

  it("says declining on the button that was pressed", async () => {
    invites.listJoinRequests.mockResolvedValue(REQUESTS);
    invites.declineJoinRequest.mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();
    renderPage();

    const row = (await screen.findByText("Jonah Reed")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Decline" }));
    expect(await within(row).findByText("Declining…")).toBeVisible();
    expect(within(row).queryByText("Approving…")).not.toBeInTheDocument();
  });

  it("doesn’t call an approval refused when only the list failed to load again", async () => {
    invites.listJoinRequests.mockResolvedValue(REQUESTS);
    const user = userEvent.setup();
    renderPage();

    const row = (await screen.findByText("Jonah Reed")).closest("li");
    api.fetchMembers.mockRejectedValue(broke());
    await user.click(within(row).getByRole("button", { name: "Approve" }));

    expect(await screen.findByText("Jonah Reed is in, but isn’t in the list below yet")).toBeVisible();
    expect(screen.queryByText(/couldn’t approve/)).not.toBeInTheDocument();
  });

  it("says inside the question that leaving was refused", async () => {
    auth.user.value = PRIYA;
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    api.leaveCampaign.mockRejectedValue(broke());
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Leave the campaign" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Leave the campaign" }));
    expect(await within(dialog).findByText(/You’re still in it\.$/)).toBeVisible();
  });
});
