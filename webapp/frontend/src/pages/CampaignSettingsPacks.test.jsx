/**
 * Settings → Content packs (CAMP-15), with the server stubbed.
 *
 * The list in each of its states, what a row offers in each of a pack's
 * states, the administrator's two controls (absent for an ordinary GM), and
 * the load form in every state the drawing draws: from a file, from an
 * address, the affirmation loading and re-armed after a 422, importing,
 * loaded, loading in the background, and would not load — including the rule
 * that a server failure never reaches the page as it came (`CA-003`).
 *
 * Nothing here reads the clock: the loading pack's timer is drawn by `Busy`
 * and only its words are checked.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsPacks from "./CampaignSettingsPacks.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  listPacks: vi.fn(),
  getPack: vi.fn(),
  fetchAffirmation: vi.fn(),
  fetchFormats: vi.fn(),
  importCampaignPack: vi.fn(),
  deletePack: vi.fn(),
  disablePack: vi.fn(),
  enablePack: vi.fn(),
  fetchGameSystems: vi.fn(),
}));
const auth = vi.hoisted(() => ({ user: { id: "u-dana", display_name: "Dana Whitlock", is_admin: false } }));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaign: api.fetchCampaign,
  fetchCampaigns: api.fetchCampaigns,
  fetchMembers: api.fetchMembers,
}));
vi.mock("../api/contentPacks.js", async (importOriginal) => ({
  ...(await importOriginal()),
  listPacks: api.listPacks,
  getPack: api.getPack,
  fetchAffirmation: api.fetchAffirmation,
  fetchFormats: api.fetchFormats,
  importCampaignPack: api.importCampaignPack,
  deletePack: api.deletePack,
  disablePack: api.disablePack,
  enablePack: api.enablePack,
}));
vi.mock("../api/gameSystems.js", () => ({ fetchGameSystems: api.fetchGameSystems }));
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

const CAMPAIGN = "c1";
const PF2E = { id: "gs-pf2e", key: "pf2e", short_name: "Pathfinder 2e", name: "Pathfinder Second Edition" };
const AFFIRMATION = { version: "3", text: "I own this content, or its licence lets me use it here." };

const pack = (over = {}) => ({
  id: "p1",
  name: "Tidewater Bestiary",
  version: "2.1",
  system_key: "pf2e",
  format: "qbpack",
  status: "active",
  status_detail: null,
  licence: { id: "cc-by-4.0", name: "CC BY 4.0", url: "https://creativecommons.org/licenses/by/4.0/" },
  counts: { records: 254, by_kind: { creature: 214, hazard: 40 } },
  imported_by: "u-dana",
  imported_at: "2026-08-02T18:00:00Z",
  ...over,
});
const HOUSE = pack({
  id: "p2",
  name: "Amberwake house rules",
  version: "1.0",
  licence: {},
  counts: { records: 24, by_kind: { rule: 18, condition: 6 } },
});
const LOADING = pack({ id: "p3", name: "Sallow Reach gazetteer", version: "0.3", status: "importing", counts: {} });
const REFUSED = pack({
  id: "p4",
  name: "Old SRD dump",
  version: "5.1",
  system_key: null,
  status: "failed",
  status_detail: "The file is not any format Wayside Table reads.",
  counts: {},
});
const OFF = pack({
  id: "p5",
  name: "Grimoire of Excess",
  version: "3.0",
  status: "disabled",
  status_detail: "Rightsholder asked us to, 12 Sept.",
  licence: { id: "ogl-1.0a", name: "OGL 1.0a" },
  counts: { records: 600, by_kind: { spell: 600 } },
});

const broke = () => Object.assign(new Error("Internal Server Error: IntegrityError (psycopg.errors.UniqueViolation)"), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/packs`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/packs" element={<CampaignSettingsPacks />} />
      </Routes>
    </MemoryRouter>,
  );
}

const rowFor = async (name) => (await screen.findByText(name)).closest("li");

beforeEach(() => {
  auth.user = { id: "u-dana", display_name: "Dana Whitlock", is_admin: false };
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, name: "The Amberwake Accord", is_owner: true });
  api.fetchMembers.mockResolvedValue([{ user_id: "u-dana", display_name: "Dana Whitlock" }]);
  api.listPacks.mockResolvedValue([pack(), HOUSE, LOADING, REFUSED, OFF]);
  api.getPack.mockImplementation(async (id) => ({ ...LOADING, id }));
  api.fetchAffirmation.mockResolvedValue(AFFIRMATION);
  api.fetchFormats.mockResolvedValue([
    { id: "qbpack", name: "Wayside Table pack" },
    { id: "foundry", name: "Foundry VTT" },
  ]);
  api.fetchGameSystems.mockResolvedValue([PF2E]);
  api.importCampaignPack.mockResolvedValue({ pack: pack(), mode: "imported", warnings: [] });
  api.deletePack.mockResolvedValue(null);
  api.disablePack.mockResolvedValue({});
  api.enablePack.mockResolvedValue({});
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── D&D rules editions (D371) ─────────────────────────────────────────────── */

describe("Content packs · D&D rules editions (D371)", () => {
  const DND = { id: "gs-5e", key: "dnd5e", short_name: "D&D 5e", name: "Dungeons & Dragons 5th Edition" };
  const NEW = pack({ id: "p6", name: "D&D 5e SRD 5.2.1 (2024)", system_key: "dnd5e", edition: "2024" });
  const OLD = pack({ id: "p7", name: "D&D 5e SRD 5.1 (2014)", system_key: "dnd5e", edition: "2014" });

  beforeEach(() => {
    api.fetchGameSystems.mockResolvedValue([PF2E, DND]);
    api.listPacks.mockResolvedValue([OLD, NEW]);
  });

  it("says which rules each 5e pack has", async () => {
    renderPage();
    expect(within(await rowFor("D&D 5e SRD 5.1 (2014)")).getByText(/2014 rules/)).toBeInTheDocument();
    expect(within(await rowFor("D&D 5e SRD 5.2.1 (2024)")).getByText(/2024 rules/)).toBeInTheDocument();
  });

  it("puts the campaign's own rules first, and labels the other without blocking it", async () => {
    api.fetchCampaign.mockResolvedValue({
      id: CAMPAIGN,
      name: "The Amberwake Accord",
      is_owner: true,
      game_system_ref: DND,
      dnd5e_rules: "2024",
    });
    renderPage();
    const old = await rowFor("D&D 5e SRD 5.1 (2014)");
    await waitFor(() =>
      expect(within(old).getByText(/Not this campaign’s rules: it has the 2014 rules/)).toBeInTheDocument(),
    );
    const names = screen.getAllByTestId("pack-row").map((li) => li.querySelector(".pk__name").textContent);
    expect(names).toEqual(["D&D 5e SRD 5.2.1 (2024)", "D&D 5e SRD 5.1 (2014)"]);
    expect(within(await rowFor("D&D 5e SRD 5.2.1 (2024)")).queryByText(/Not this campaign’s rules/)).toBeNull();
  });
});

/* ── The list ─────────────────────────────────────────────────────────────── */

describe("Content packs · the list (AD-144, CA-103)", () => {
  it("reads this campaign's packs, not the instance's", async () => {
    renderPage();
    await rowFor("Tidewater Bestiary");
    expect(api.listPacks).toHaveBeenCalledWith({ scope: "campaign", campaignId: CAMPAIGN });
  });

  it("draws a pack's name, version, state in words, what is in it, its licence and who loaded it", async () => {
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    expect(row).toHaveTextContent("v2.1");
    expect(row).toHaveTextContent("In use");
    // The system's name comes from the game systems read, which can land after
    // the packs too (the row reads "pf2e" until it does; seen 2026-11-28).
    await waitFor(() => expect(row).toHaveTextContent("Pathfinder 2e · 214 creatures, 40 hazards"));
    expect(within(row).getByRole("link", { name: "terms" })).toHaveAttribute(
      "href",
      "https://creativecommons.org/licenses/by/4.0/",
    );
    expect(row).toHaveTextContent("CC BY 4.0");
    // The importer's name comes from the members read, which can land after
    // the packs (seen on a busy CI runner, 2026-11-23).
    await waitFor(() => expect(row).toHaveTextContent("Loaded by Dana Whitlock"));
  });

  it("says in a sentence that a pack with no licence cannot be exported, and offers no Export (IS-315, IS-188)", async () => {
    renderPage();
    const row = await rowFor("Amberwake house rules");
    expect(row).toHaveTextContent("No license given. Nothing in this pack can be exported.");
    expect(within(row).queryByRole("link", { name: "Export" })).toBeNull();
    // No way to give it one: there is no server for that yet, and D36 says no dead buttons.
    expect(within(row).queryByRole("button", { name: /licence/i })).toBeNull();
  });

  it("gives a pack still loading its words and a Stop, and nothing else", async () => {
    renderPage();
    const row = await rowFor("Sallow Reach gazetteer");
    expect(row).toHaveTextContent("Loading");
    expect(row).toHaveTextContent("You can leave this page; it carries on.");
    expect(within(row).getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(within(row).queryByRole("link", { name: "Export" })).toBeNull();
  });

  it("says why a pack would not load, and offers only Remove", async () => {
    renderPage();
    const row = await rowFor("Old SRD dump");
    expect(row).toHaveTextContent("Would not load");
    expect(row).toHaveTextContent("The file is not any format Wayside Table reads.");
    expect(row).toHaveTextContent("Unknown system");
    expect(within(row).getAllByRole("button").map((b) => b.textContent)).toEqual(["Remove"]);
  });

  it("links Export to the campaign's own pack export", async () => {
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    expect(within(row).getByRole("link", { name: "Export" })).toHaveAttribute(
      "href",
      `/api/campaigns/${CAMPAIGN}/content-packs/p1/export`,
    );
  });

  it("says nothing is loaded yet", async () => {
    api.listPacks.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText(/Nothing loaded yet\./)).toBeInTheDocument();
  });

  it("says it is loading the list", async () => {
    api.listPacks.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the packs…")).toBeInTheDocument();
  });

  it("says the list would not load, in words, with Try again", async () => {
    api.listPacks.mockRejectedValueOnce(broke());
    renderPage();
    const banner = (await screen.findByText("The packs would not load")).closest(".banner");
    expect(banner).toHaveTextContent("Nothing has changed: everything loaded is still in use at the table.");
    expect(banner).not.toHaveTextContent("IntegrityError");
    await userEvent.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Tidewater Bestiary")).toBeInTheDocument();
  });
});

/* ── Removing ─────────────────────────────────────────────────────────────── */

describe("Content packs · removing one (AD-146, CA-109)", () => {
  it("asks first, saying how much goes, then removes it", async () => {
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    await userEvent.click(within(row).getByRole("button", { name: "Remove" }));

    const dialog = screen.getByRole("dialog", { name: "Remove Tidewater Bestiary?" });
    expect(dialog).toHaveTextContent("Its 254 records go from this campaign’s look-ups and from the table.");
    api.listPacks.mockResolvedValue([HOUSE]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove the pack" }));

    expect(api.deletePack).toHaveBeenCalledWith("p1", { campaignId: CAMPAIGN });
    await waitFor(() => expect(screen.queryByText("Tidewater Bestiary")).toBeNull());
  });

  it("says so when the removal fails, and keeps the pack", async () => {
    api.deletePack.mockRejectedValue(broke());
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    await userEvent.click(within(row).getByRole("button", { name: "Remove" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove the pack" }));

    expect(await within(dialog).findByText("It was not removed. Nothing changed; try again.")).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("IntegrityError");
    expect(screen.getByText("Tidewater Bestiary")).toBeInTheDocument();
  });

  it("calls stopping a pack still loading what it is", async () => {
    renderPage();
    const row = await rowFor("Sallow Reach gazetteer");
    await userEvent.click(within(row).getByRole("button", { name: "Stop" }));
    expect(screen.getByRole("dialog", { name: "Stop loading Sallow Reach gazetteer?" })).toBeInTheDocument();
  });
});

/* ── A newer version on its way (#1739) and licences by record (#1741) ───── */

describe("Content packs · a newer version of a loaded pack", () => {
  const reading = pack({ pending_update: { state: "reading", version: "2.2", at: "2026-12-24T10:00:00Z", detail: null } });

  it("keeps the pack in use, and says what is loading and that the old one stays", async () => {
    api.listPacks.mockResolvedValue([reading]);
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    expect(row).toHaveTextContent("In use");
    expect(row).toHaveTextContent("Loading v2.2. What was loaded before stays as it is until that’s done.");
  });

  it("reads the pack again until the update settles", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      api.listPacks.mockResolvedValue([reading]);
      api.getPack.mockResolvedValue(pack({ version: "2.2", pending_update: null }));
      renderPage();
      const row = await rowFor("Tidewater Bestiary");
      await vi.advanceTimersByTimeAsync(3100);
      await waitFor(() => expect(row).not.toHaveTextContent("Loading v2.2"));
      expect(api.getPack).toHaveBeenCalledWith("p1", { campaignId: CAMPAIGN });
      const reads = api.getPack.mock.calls.length;
      await vi.advanceTimersByTimeAsync(7000);
      expect(api.getPack).toHaveBeenCalledTimes(reads);
    } finally {
      vi.useRealTimers();
    }
  });

  it("says when it didn't load, why, and that the old one is still there", async () => {
    api.listPacks.mockResolvedValue([
      pack({ pending_update: { state: "failed", version: null, at: null, detail: "The file is not a zip archive." } }),
    ]);
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    expect(row).toHaveTextContent("In use");
    expect(row).toHaveTextContent(
      "A newer version didn’t load, so this is still the version from before. The file is not a zip archive.",
    );
  });
});

describe("Content packs · a pack whose records carry their own licences", () => {
  it("names them, holds their notices, and offers Export", async () => {
    api.listPacks.mockResolvedValue([
      pack({
        licence: {},
        record_licences: [
          { id: "ogl-1.0a", name: "OGL 1.0a", notice: "Tome of Tides © 2020 Example Press." },
          { id: "cc-by-4.0", name: "CC BY 4.0", notice: null },
        ],
      }),
    ]);
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    expect(row).toHaveTextContent("No license for the whole pack. Its entries carry their own: OGL 1.0a, CC BY 4.0.");
    await userEvent.click(within(row).getByText("The notices they carry"));
    expect(within(row).getByText("Tome of Tides © 2020 Example Press.")).toBeVisible();
    expect(within(row).getByRole("link", { name: "Export" })).toBeInTheDocument();
  });
});

describe("Content packs · one an administrator turned off", () => {
  it("offers a GM neither Export nor Remove, which the server would refuse", async () => {
    renderPage();
    const row = await rowFor("Grimoire of Excess");
    expect(within(row).queryByRole("link", { name: "Export" })).toBeNull();
    expect(within(row).queryByRole("button", { name: "Remove" })).toBeNull();
    // One in use has both.
    const used = await rowFor("Tidewater Bestiary");
    expect(within(used).getByRole("link", { name: "Export" })).toBeInTheDocument();
    expect(within(used).getByRole("button", { name: "Remove" })).toBeInTheDocument();
  });

  it("still offers both to an administrator", async () => {
    auth.user = { ...auth.user, is_admin: true };
    renderPage();
    const row = await rowFor("Grimoire of Excess");
    expect(within(row).getByRole("link", { name: "Export" })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Remove" })).toBeInTheDocument();
  });
});

/* ── The administrator's two controls (CA-110, CA-111, AD-145) ───────────── */

describe("Content packs · turning one off is an administrator's", () => {
  it("offers an ordinary GM neither, and says whose it is", async () => {
    renderPage();
    await rowFor("Tidewater Bestiary");
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Turn on" })).toBeNull();
    expect(screen.getByText("Turning a pack off, rather than removing it, is an administrator’s job.")).toBeInTheDocument();
    // The reason an administrator gave is still the GM's to read.
    expect(await rowFor("Grimoire of Excess")).toHaveTextContent(
      "Turned off by an administrator: “Rightsholder asked us to, 12 Sept.”",
    );
  });

  it("asks an administrator why, requires it, and records it", async () => {
    auth.user = { ...auth.user, is_admin: true };
    renderPage();
    const row = await rowFor("Tidewater Bestiary");
    await userEvent.click(within(row).getByRole("button", { name: "Turn off" }));

    const turn = within(row).getByRole("button", { name: "Turn it off" });
    expect(turn).toHaveAttribute("aria-disabled", "true");
    await userEvent.type(within(row).getByLabelText(/Why it is being turned off/), "Rightsholder asked us to");
    await userEvent.click(within(row).getByRole("button", { name: "Turn it off" }));

    expect(api.disablePack).toHaveBeenCalledWith("p1", "Rightsholder asked us to");
  });

  it("lets an administrator turn one back on, and says so beside it when that fails", async () => {
    auth.user = { ...auth.user, is_admin: true };
    api.enablePack.mockRejectedValue(broke());
    renderPage();
    const row = await rowFor("Grimoire of Excess");
    await userEvent.click(within(row).getByRole("button", { name: "Turn on" }));

    expect(await within(row).findByText("It was not turned back on. Nothing changed; try again.")).toBeInTheDocument();
    expect(api.enablePack).toHaveBeenCalledWith("p5");
  });

  it("says why turning one back on was refused", async () => {
    auth.user = { ...auth.user, is_admin: true };
    api.enablePack.mockRejectedValue(Object.assign(new Error("A newer version of this pack is already on."), { status: 409 }));
    renderPage();
    const row = await rowFor("Grimoire of Excess");
    await userEvent.click(within(row).getByRole("button", { name: "Turn on" }));

    expect(await within(row).findByText("It was not turned back on. A newer version of this pack is already on.")).toBeInTheDocument();
  });
});

/* ── Loading one (AD-147, CA-112–CA-120) ──────────────────────────────────── */

const loadButton = () => screen.getByRole("button", { name: /Load the pack|Importing…/ });

async function chooseFile(name = "tidewater-bestiary-2.1.qbpack") {
  const file = new File(["{}"], name, { type: "application/json" });
  await userEvent.upload(await screen.findByLabelText("The file"), file);
  return file;
}

describe("Content packs · the load form, in each of its states", () => {
  it("is From a file by default, and says which formats and how large", async () => {
    renderPage();
    const fileRow = (await screen.findByLabelText("The file")).closest(".form__row");
    await waitFor(() => expect(fileRow).toHaveTextContent("Wayside Table pack, Foundry VTT. Up to 50 MB."));
    expect(screen.getByRole("radio", { name: "A file" })).toHaveAttribute("aria-checked", "true");
  });

  it("from a web address, says the server fetches it and what it will take (CA-114)", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("radio", { name: "A web address" }));
    const field = screen.getByLabelText("The address");
    expect(field.closest(".form__row")).toHaveTextContent(
      "Wayside Table can download a JSON or Zip file from a URL, up to 50 MB.",
    );
  });

  it("offers two choices of who can look things up, and GM only is the default (CA-117, replaced)", async () => {
    renderPage();
    const group = await screen.findByRole("radiogroup", { name: "Who can look things up in it" });
    expect(within(group).getAllByRole("radio").map((r) => r.textContent)).toEqual(["GMs only", "Everyone here"]);
    expect(within(group).getByRole("radio", { name: "GMs only" })).toHaveAttribute("aria-checked", "true");
  });

  it("says it is fetching the affirmation, whose words are the server's (CA-118)", async () => {
    let answer;
    api.fetchAffirmation.mockReturnValue(new Promise((r) => (answer = r)));
    renderPage();
    expect(await screen.findByText("Loading the affirmation…")).toBeInTheDocument();
    answer(AFFIRMATION);
    expect(await screen.findByTestId("affirmation-text")).toHaveTextContent(AFFIRMATION.text);
    expect(screen.getByText("I have the right to load this")).toBeInTheDocument();
  });

  it("will not load until there is a file and the box is ticked, and says which is missing", async () => {
    renderPage();
    await screen.findByTestId("affirmation-text");
    expect(loadButton()).toHaveAccessibleDescription("Choose a file first.");
    await chooseFile();
    expect(loadButton()).toHaveAccessibleDescription("Tick the affirmation first.");
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    expect(loadButton()).not.toHaveAttribute("aria-disabled");
  });

  it("sends the file, the choices and the affirmation's version, then says it is in (CA-119)", async () => {
    let finish;
    api.importCampaignPack.mockReturnValue(new Promise((r) => (finish = r)));
    renderPage();
    await screen.findByTestId("affirmation-text");
    const file = await chooseFile();
    await userEvent.click(screen.getByRole("radio", { name: "Everyone here" }));
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());

    expect(await screen.findByRole("button", { name: "Importing…" })).toHaveAttribute("aria-busy", "true");
    expect(api.importCampaignPack).toHaveBeenCalledWith(CAMPAIGN, {
      file,
      url: null,
      systemKey: "",
      format: "",
      defaultVisibility: "members",
      affirmed: true,
      affirmationVersion: "3",
    });

    finish({ pack: pack(), mode: "imported", warnings: ["3 records were skipped: two had no name."] });
    expect(await screen.findByText("Tidewater Bestiary is in")).toBeInTheDocument();
    expect(screen.getByText("214 creatures, 40 hazards, ready to look up here and at the table.")).toBeInTheDocument();
    expect(screen.getByText("3 records were skipped: two had no name.")).toBeInTheDocument();
    // Affirming is per import: the box is clear again for the next one.
    expect(screen.getByRole("checkbox", { name: /I have the right to load this/ })).not.toBeChecked();
    expect(api.listPacks).toHaveBeenCalledTimes(2);
  });

  it("says a big one is loading in the background", async () => {
    api.importCampaignPack.mockResolvedValue({ pack: LOADING, mode: "queued", warnings: [] });
    renderPage();
    await screen.findByTestId("affirmation-text");
    await chooseFile();
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());
    expect(await screen.findByText("Sallow Reach gazetteer is loading in the background")).toBeInTheDocument();
    expect(screen.queryByText(/The version loaded before/)).toBeNull();
  });

  it.each([
    [
      "a newer version loading in the background leaves the one before it",
      { pack: pack({ pending_update: { state: "reading", version: "2.2" } }), mode: "queued", warnings: [] },
      "Tidewater Bestiary is loading in the background",
      /The version loaded before stays as it is until then\./,
    ],
    [
      "a pack that is turned off is loaded, not in use",
      { pack: pack({ status: "disabled" }), mode: "imported", warnings: [] },
      "Tidewater Bestiary is loaded, and still turned off",
      "Turn it on in the list above to look things up in it.",
    ],
  ])("says %s", async (_, answer, title, body) => {
    api.importCampaignPack.mockResolvedValue(answer);
    renderPage();
    await screen.findByTestId("affirmation-text");
    await chooseFile();
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());
    expect(await screen.findByText(title)).toBeInTheDocument();
    expect(screen.getByText(body)).toBeInTheDocument();
    expect(screen.queryByText("Tidewater Bestiary is in")).toBeNull();
  });

  it("re-arms with the new words when the affirmation changed under the page (a 422)", async () => {
    const changed = Object.assign(new Error("The affirmation has changed. Read it again."), {
      status: 422,
      body: { detail: "The affirmation has changed.", affirmation: { version: "4", text: "New words, from the server." } },
    });
    api.importCampaignPack.mockRejectedValueOnce(changed);
    renderPage();
    await screen.findByTestId("affirmation-text");
    await chooseFile();
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());

    expect(
      await screen.findByText(/The wording changed while this page was open\. Read it again and tick it again/),
    ).toBeInTheDocument();
    expect(screen.getByTestId("affirmation-text")).toHaveTextContent("New words, from the server.");
    expect(screen.getByRole("checkbox", { name: /I have the right to load this/ })).not.toBeChecked();

    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());
    expect(api.importCampaignPack).toHaveBeenLastCalledWith(CAMPAIGN, expect.objectContaining({ affirmationVersion: "4" }));
  });

  it("says why it would not load when the server says why (CA-120)", async () => {
    api.importCampaignPack.mockRejectedValue(
      Object.assign(new Error("That address answered with a web page, not a pack"), { status: 400 }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole("radio", { name: "A web address" }));
    await userEvent.type(screen.getByLabelText("The address"), "https://packs.example/sallow-reach.zip");
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());

    expect(
      await screen.findByText("Not loaded: That address answered with a web page, not a pack. Nothing was added."),
    ).toBeInTheDocument();
    expect(api.importCampaignPack).toHaveBeenCalledWith(
      CAMPAIGN,
      expect.objectContaining({ file: null, url: "https://packs.example/sallow-reach.zip" }),
    );
  });

  it("never shows a server failure as it came (CA-003)", async () => {
    api.importCampaignPack.mockRejectedValue(broke());
    renderPage();
    await screen.findByTestId("affirmation-text");
    await chooseFile();
    await userEvent.click(screen.getByRole("checkbox", { name: /I have the right to load this/ }));
    await userEvent.click(loadButton());

    expect(
      await screen.findByText("Not loaded — the server did not answer. Nothing was added; try again."),
    ).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("IntegrityError");
  });
});
