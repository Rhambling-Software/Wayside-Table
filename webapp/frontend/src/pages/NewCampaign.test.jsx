/**
 * New campaign, mounted through the real route table: the page is reached from
 * Home, and landing back on Home with the new card first is half of what it
 * promises (SH-054).
 */

/* A one-shot's time is entered in the zone the new campaign will keep, which
   is the GM's own (R1-7), so this file has to know where the GM is. */
process.env.TZ = "America/Chicago";

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { ThemeProvider } from "../hooks/useTheme.jsx";
import { routes } from "../App.jsx";

const api = vi.hoisted(() => ({
  fetchHome: vi.fn(),
  fetchAttention: vi.fn(),
  fetchStarWish: vi.fn(),
  sendStarWish: vi.fn(),
  dismissStarWish: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchCampaignLive: vi.fn(),
  joinCampaign: vi.fn(),
  restoreCampaign: vi.fn(),
  undeleteCampaign: vi.fn(),
  createCampaign: vi.fn(),
  importCampaign: vi.fn(),
  fetchImportJob: vi.fn(),
  fetchLatestImportJob: vi.fn(),
  fetchMeta: vi.fn(),
  searchCampaign: vi.fn(),
  fetchNotifications: vi.fn(),
  fetchUnreadCount: vi.fn(),
  markRead: vi.fn(),
  markAllRead: vi.fn(),
  fetchGameSystems: vi.fn(),
  fetchCampaignSetup: vi.fn(),
  cloneCampaign: vi.fn(),
  fetchAddon: vi.fn(),
  fetchAddonNotices: vi.fn(),
}));
vi.mock("../api/addon.js", () => ({
  fetchAddon: api.fetchAddon,
  fetchAddonNotices: api.fetchAddonNotices,
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({
    user: { id: "u1", display_name: "Dana", effective_display_name: "Dana" },
    loading: false,
    setUser: () => {},
    refreshUser: () => {},
  }),
}));
vi.mock("../components/AuthGuard.jsx", () => ({ default: ({ children }) => children }));

vi.mock("../api/users.js", () => ({
  fetchHome: api.fetchHome,
  fetchAttention: api.fetchAttention,
}));
vi.mock("../api/feedback.js", () => ({
  fetchStarWish: api.fetchStarWish,
  sendStarWish: api.sendStarWish,
  dismissStarWish: api.dismissStarWish,
}));
vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  fetchCampaignLive: api.fetchCampaignLive,
  joinCampaign: api.joinCampaign,
  restoreCampaign: api.restoreCampaign,
  undeleteCampaign: api.undeleteCampaign,
  createCampaign: api.createCampaign,
  importCampaign: api.importCampaign,
  fetchImportJob: api.fetchImportJob,
  fetchLatestImportJob: api.fetchLatestImportJob,
  fetchCampaignSetup: api.fetchCampaignSetup,
  cloneCampaign: api.cloneCampaign,
}));
vi.mock("../api/gameSystems.js", () => ({ fetchGameSystems: api.fetchGameSystems }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));
vi.mock("../api/search.js", () => ({ searchCampaign: api.searchCampaign }));
vi.mock("../api/notifications.js", () => ({
  fetchNotifications: api.fetchNotifications,
  fetchUnreadCount: api.fetchUnreadCount,
  markRead: api.markRead,
  markAllRead: api.markAllRead,
}));


const SYSTEMS = [
  { id: "sys-pf2e", key: "pf2e", name: "Pathfinder Second Edition", short_name: "PF2e" },
  { id: "sys-5e", key: "dnd5e", name: "Dungeons & Dragons 5e", short_name: "D&D 5e" },
];

function renderNew() {
  const router = createMemoryRouter(routes, { initialEntries: ["/campaigns/new"] });
  render(
    <ThemeProvider>
      <RouterProvider router={router} />
    </ThemeProvider>,
  );
  return router;
}

const form = () => document.querySelector(".qb-new");

/*
 * Load the page's module once, before any test waits on it. `App.jsx` imports
 * New campaign lazily, and nothing else in this file imports it, so the first
 * test to render the route paid the cold import inside its own wait and could
 * see the "Loading…" fallback instead of the page on a loaded runner. The same
 * warm-up Home's tests have.
 */
beforeAll(async () => {
  await import("./NewCampaign.jsx");
});

beforeEach(() => {
  api.fetchHome.mockResolvedValue({ campaigns: [], archived: [], bin: [] });
  api.fetchAddon.mockResolvedValue({ pages: [] });
  api.fetchAttention.mockResolvedValue({ items: [] });
  api.fetchStarWish.mockResolvedValue({ prompt: null });
  api.fetchCampaigns.mockResolvedValue([]);
  api.fetchCampaignSetup.mockResolvedValue({
    source_name: "The Amberwake Accord",
    groups: [],
    has_maps: false,
    map_count: 0,
    safety_entries: 0,
    packs: [],
    affirmation: { version: "v1", text: "", text_sha256: "x" },
    members: { players: 0, gms: 1 },
  });
  api.fetchCampaignLive.mockResolvedValue({ session: null, recording: { state: "none" } });
  api.fetchMeta.mockResolvedValue({ version: "4.5.0" });
  api.fetchUnreadCount.mockResolvedValue({ unread: 0 });
  api.fetchNotifications.mockResolvedValue({ items: [], unread: 0 });
  api.searchCampaign.mockResolvedValue({ items: [], total: 0 });
  api.fetchGameSystems.mockResolvedValue(SYSTEMS);
  api.fetchLatestImportJob.mockResolvedValue(null);
  localStorage.clear();
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The choice (IS-356) ──────────────────────────────────────────────────── */

describe("New campaign · how do you want to start", () => {
  it("opens on five ways in, each with what it means", async () => {
    renderNew();

    const choices = await screen.findByRole("group", { name: "How do you want to start?" });
    const radios = within(choices).getAllByRole("radio");
    expect(radios).toHaveLength(5);
    expect(radios.map((r) => r.value)).toEqual(["blank", "template", "oneshot", "file", "import"]);
    expect(
      within(choices).getByRole("radio", { name: /A name, a game, and you’re in\./ }),
    ).toBeChecked();
    expect(
      within(choices).getByRole("radio", {
        name: /1 session, penciled in, with lighter reminders and no arcs\./,
      }),
    ).toBeInTheDocument();
  });

  it("is a page inside the frame, under Home", async () => {
    renderNew();
    await screen.findByRole("heading", { name: "A new campaign", level: 1 });
    const crumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(crumb).toHaveTextContent("Home");
    expect(crumb).toHaveTextContent("New campaign");
    // Not inside a campaign called "new": the Contents is still Home's.
    expect(api.fetchCampaignLive).not.toHaveBeenCalled();
  });
});

/* ── Starting from nothing (SH-053) ───────────────────────────────────────── */

describe("New campaign · from nothing", () => {
  it("asks for a name, a game and what it is about, and creates it", async () => {
    api.createCampaign.mockResolvedValue({ id: "c9", name: "Tidewater Nights" });
    const router = renderNew();

    await userEvent.type(await screen.findByLabelText(/^Name/), "Tidewater Nights");
    await userEvent.selectOptions(screen.getByLabelText("Game"), "sys-pf2e");
    await userEvent.type(
      screen.getByLabelText(/What it’s about/),
      "Smugglers, and the tide.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));

    await waitFor(() =>
      expect(api.createCampaign).toHaveBeenCalledWith({
        name: "Tidewater Nights",
        game_system: null,
        game_system_id: "sys-pf2e",
        description: "Smugglers, and the tide.",
        // Off unless they turn it on (#1857).
        ai_enabled: false,
      }),
    );
    // Back to Home, where the new card is first (SH-054).
    await waitFor(() => expect(router.state.location.pathname).toBe("/dashboard"));
  });

  it("turns AI features on for the new campaign when asked (#1857)", async () => {
    api.createCampaign.mockResolvedValue({ id: "c9" });
    renderNew();
    await userEvent.type(await screen.findByRole("textbox", { name: /^Name/ }), "Tidewater Nights");
    await userEvent.click(screen.getByRole("switch", { name: "Use AI features" }));
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));
    await waitFor(() =>
      expect(api.createCampaign).toHaveBeenCalledWith(expect.objectContaining({ ai_enabled: true })),
    );
  });

  it("will not create a campaign with no name, and says so", async () => {
    renderNew();
    expect(await screen.findByText("Give the campaign a name.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));
    expect(api.createCampaign).not.toHaveBeenCalled();
  });

  it("waits, with an add-on's reason, when it says there is no room (#1145)", async () => {
    api.fetchAddon.mockResolvedValue({ pages: [], notices: true });
    api.fetchAddonNotices.mockResolvedValue([
      { kind: "warn", title: "There’s no room", action: { label: "Make room", href: "/addon/a" }, blocks: true },
    ]);
    renderNew();
    await userEvent.type(await screen.findByLabelText(/^Name/), "Hollow & Ash");
    expect(await screen.findByRole("link", { name: "Make room" })).toHaveAttribute("href", "/addon/a");
    expect(api.fetchAddonNotices).toHaveBeenCalledWith("new-campaign", expect.anything());
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));
    expect(api.createCampaign).not.toHaveBeenCalled();
  });

  it("says so when it did not work, and keeps what was typed", async () => {
    api.createCampaign.mockRejectedValue(new Error("nope"));
    renderNew();

    await userEvent.type(await screen.findByLabelText(/^Name/), "Tidewater Nights");
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));

    expect(await screen.findByText("Wayside Table couldn’t create the campaign")).toBeInTheDocument();
    expect(
      screen.getByText("Wayside Table didn’t answer, so it didn’t create it. Nothing was saved."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^Name/)).toHaveValue("Tidewater Nights");
  });
});

/* ── The game (SH-050, SH-051) ────────────────────────────────────────────── */

describe("New campaign · the game", () => {
  it("says the registry is still loading, and will not be used meanwhile", async () => {
    let settle;
    api.fetchGameSystems.mockReturnValue(new Promise((r) => (settle = r)));
    renderNew();

    const select = await screen.findByLabelText("Game");
    expect(select).toBeDisabled();
    expect(within(select).getByRole("option", { name: "Loading game systems…" })).toBeInTheDocument();
    settle(SYSTEMS);
    await waitFor(() => expect(screen.getByLabelText("Game")).toBeEnabled());
  });

  it("earns the Rules linked line only for a registry pick", async () => {
    renderNew();

    await waitFor(() => expect(screen.getByLabelText("Game")).toBeEnabled());
    const select = screen.getByLabelText("Game");
    expect(screen.queryByText(/Rules linked/)).toBeNull();
    // Nothing on the list: a free-text field appears instead.
    expect(screen.getByLabelText("Which game?")).toBeInTheDocument();

    await userEvent.selectOptions(select, "sys-5e");
    expect(screen.getByText(/Rules linked\./)).toBeInTheDocument();
    expect(screen.queryByLabelText("Which game?")).toBeNull();
  });

  it("is a name only where the instance has no registry", async () => {
    api.fetchGameSystems.mockResolvedValue([]);
    renderNew();

    expect(
      await screen.findByText("This server has no game systems. What you type here is for reference only."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Game" })).toBeNull();
  });

  it("sends what was typed when nothing on the list fits", async () => {
    api.createCampaign.mockResolvedValue({ id: "c9" });
    renderNew();

    await userEvent.type(await screen.findByLabelText(/^Name/), "Tidewater Nights");
    await userEvent.type(screen.getByLabelText("Which game?"), "Mothership");
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));

    await waitFor(() =>
      expect(api.createCampaign).toHaveBeenCalledWith(
        expect.objectContaining({ game_system: "Mothership", game_system_id: null }),
      ),
    );
  });
});

/* ── A one-shot (IS-223) ──────────────────────────────────────────────────── */

describe("New campaign · a one-shot", () => {
  async function chooseOneShot() {
    renderNew();
    await userEvent.click(await screen.findByRole("radio", { name: /A one-shot/ }));
  }

  /* R1-7, D107: "the 'when' field is a free text field, which is useless. It
     should be a calendar date to anchor what people are thinking of." */
  const when = () => within(screen.getByRole("group", { name: "When" }));

  it("asks for a day and, if you have one, a time — not words", async () => {
    await chooseOneShot();
    expect(when().getByLabelText("Day")).toHaveAttribute("type", "date");
    expect(when().getByLabelText("Hour")).toBeDisabled();
    expect(screen.queryByLabelText("When, roughly")).not.toBeInTheDocument();
    // The zone it is in, as the session form says it (D17).
    expect(screen.getByText(/America\/Chicago, the campaign’s own clock/)).toBeInTheDocument();
    expect(
      screen.getByText(/Penciled in: the date and time aren’t fixed yet./),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create the one-shot" })).toBeInTheDocument();
  });

  it("sends a day with no time as a day, and invents no time for it", async () => {
    api.createCampaign.mockResolvedValue({ id: "c9" });
    await chooseOneShot();

    await userEvent.type(screen.getByLabelText(/^Name/), "The Salt Chapel");
    fireEvent.change(when().getByLabelText("Day"), { target: { value: "2026-10-03" } });
    await userEvent.click(screen.getByRole("button", { name: "Create the one-shot" }));

    await waitFor(() =>
      expect(api.createCampaign).toHaveBeenCalledWith(
        expect.objectContaining({
          timezone: "America/Chicago",
          one_shot: { day: "2026-10-03", when: null },
        }),
      ),
    );
  });

  it("sends a day and a time as the instant it is in the campaign's zone", async () => {
    api.createCampaign.mockResolvedValue({ id: "c9" });
    await chooseOneShot();

    await userEvent.type(screen.getByLabelText(/^Name/), "The Salt Chapel");
    fireEvent.change(when().getByLabelText("Day"), { target: { value: "2026-10-03" } });
    await userEvent.selectOptions(when().getByLabelText("Hour"), "7");
    await userEvent.selectOptions(when().getByLabelText("Minute"), "30");
    // With its abbreviation, as every time is shown (D17).
    expect(screen.getByText(/7:30 PM CDT/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create the one-shot" }));

    await waitFor(() =>
      expect(api.createCampaign).toHaveBeenCalledWith(
        expect.objectContaining({
          timezone: "America/Chicago",
          // 7:30 PM in Chicago on 3 October is half past midnight UTC on the 4th.
          one_shot: { day: "2026-10-03", when: "2026-10-04T00:30:00.000Z" },
        }),
      ),
    );
  });
});

/* ── From a template (IS-222) ─────────────────────────────────────────────── */

describe("New campaign · from a template", () => {
  it("offers the three, and sends the one chosen", async () => {
    api.createCampaign.mockResolvedValue({ id: "c9" });
    renderNew();
    await userEvent.click(await screen.findByRole("radio", { name: /From a template/ }));

    const templates = screen.getByRole("group", { name: "Template" });
    expect(within(templates).getAllByRole("radio")).toHaveLength(3);
    await userEvent.click(
      within(templates).getByRole("radio", { name: /Every other week, voted/ }),
    );
    await userEvent.type(screen.getByLabelText(/^Name/), "Tidewater Nights");
    await userEvent.click(screen.getByRole("button", { name: "Create the campaign" }));

    await waitFor(() =>
      expect(api.createCampaign).toHaveBeenCalledWith(
        expect.objectContaining({ template: "biweekly_vote" }),
      ),
    );
  });

  it("says your campaigns didn't load, not that you run none (#1687)", async () => {
    api.fetchCampaigns.mockRejectedValue(new Error("lost"));
    renderNew();
    await userEvent.click(await screen.findByRole("radio", { name: /From a template/ }));
    await userEvent.click(screen.getByRole("radio", { name: /The setup of one of yours/ }));
    expect(await screen.findByText("Wayside Table couldn’t load your campaigns.")).toBeInTheDocument();
    expect(screen.queryByText(/You don’t run a campaign yet/)).toBeNull();
  });

  it("lists the campaigns you run when the template is one of yours", async () => {
    api.fetchCampaigns.mockResolvedValue([
      { id: "c1", name: "The Amberwake Accord", my_role: "gm", is_archived: false },
      { id: "c2", name: "Hollow & Ash", my_role: "player", is_archived: false },
      { id: "c3", name: "Summer one-shot", my_role: "gm", is_archived: true },
    ]);
    api.createCampaign.mockResolvedValue({ id: "c9" });
    renderNew();

    await userEvent.click(await screen.findByRole("radio", { name: /From a template/ }));
    await userEvent.click(screen.getByRole("radio", { name: /The setup of one of yours/ }));

    const which = await screen.findByLabelText("Which of yours");
    const options = within(which).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Choose a campaign…", "The Amberwake Accord"]);

    // Until one is chosen, the button says what it is waiting for.
    expect(screen.getByText("Choose which of yours to take the setup from.")).toBeInTheDocument();
    // The dialog asks for the name; the page does not.
    expect(screen.queryByLabelText(/^Name/)).not.toBeInTheDocument();
    await userEvent.selectOptions(which, "c1");
    await userEvent.click(screen.getByRole("button", { name: "Choose what to take" }));

    const dialog = await screen.findByRole("dialog", { name: "Start a new campaign from this one" });
    expect(within(dialog).getByLabelText(/Name of the new campaign/)).toBeInTheDocument();
    // The old settings-only copy is no longer asked for.
    expect(api.createCampaign).not.toHaveBeenCalled();

    // Closing it returns focus to the button that opened it.
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Choose what to take" })).toHaveFocus(),
    );
  });
});

/* ── Importing (SH-059, SH-060) ───────────────────────────────────────────── */

/** The import's job as the server answers it (#1054). */
const importJob = (status, more = {}) => ({
  id: "job-1",
  status,
  created_at: "2026-10-05T10:00:00Z",
  result: null,
  status_code: null,
  detail: null,
  ...more,
});
const importDone = (result) => importJob("done", { result });

describe("New campaign · importing a file", () => {
  async function chooseImport() {
    renderNew();
    await userEvent.click(await screen.findByRole("radio", { name: /Import a campaign/ }));
  }

  it("takes a setup file by the same path as an import (#125)", async () => {
    api.importCampaign.mockResolvedValue(importDone({ id: "c8", name: "Season two", unlinked_member_count: 0 }));
    renderNew();
    await userEvent.click(await screen.findByRole("radio", { name: /Start from a file/ }));
    const file = new File(["zip"], "setup.zip", { type: "application/zip" });
    await userEvent.upload(screen.getByLabelText("The export file"), file);
    await userEvent.click(screen.getByRole("button", { name: "Start the campaign" }));
    await waitFor(() => expect(api.importCampaign).toHaveBeenCalledWith(file));
  });

  it("waits for a file, and says it is waiting (SH-059)", async () => {
    await chooseImport();
    expect(screen.getByText(/An import is a new campaign that you own/)).toBeInTheDocument();
    expect(screen.getByText("Choose a .zip file first.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Import the campaign" }));
    expect(api.importCampaign).not.toHaveBeenCalled();
  });

  it("counts the members waiting to be claimed, properly (SH-060)", async () => {
    api.importCampaign.mockResolvedValue(
      importDone({ id: "c7", name: "The Amberwake Accord", unlinked_member_count: 4 }),
    );
    await chooseImport();

    const file = new File(["zip"], "amberwake-accord-2026-09-18.zip", { type: "application/zip" });
    await userEvent.upload(screen.getByLabelText("The export file"), file);
    await userEvent.click(screen.getByRole("button", { name: "Import the campaign" }));

    expect(await screen.findByText("Imported “The Amberwake Accord”")).toBeInTheDocument();
    expect(
      screen.getByText(
        "4 members are waiting to be claimed. Wayside Table asks each of them to link their account when they next sign in.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/campaigns/c7");
    // The form is done with: there is nothing left to submit.
    expect(screen.queryByRole("button", { name: "Import the campaign" })).toBeNull();
  });

  it("says one member in the singular", async () => {
    api.importCampaign.mockResolvedValue(
      importDone({ id: "c7", name: "A game", unlinked_member_count: 1 }),
    );
    await chooseImport();

    await userEvent.upload(
      screen.getByLabelText("The export file"),
      new File(["zip"], "a.zip", { type: "application/zip" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Import the campaign" }));

    expect(
      await screen.findByText(
        "1 member is waiting to be claimed. Wayside Table asks them to link their account when they next sign in.",
      ),
    ).toBeInTheDocument();
  });

  it("says what the server said when the file is over the limit (#991 part 2)", async () => {
    const detail =
      "This file is larger than the 1,024 MB limit on imports. An administrator can raise it in Admin → Import a campaign.";
    const refused = Object.assign(new Error(detail), { status: 413, body: { detail } });
    api.importCampaign.mockRejectedValue(refused);
    await chooseImport();

    await userEvent.upload(
      screen.getByLabelText("The export file"),
      new File(["zip"], "a.zip", { type: "application/zip" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Import the campaign" }));

    expect(await screen.findByText(detail)).toBeInTheDocument();
    expect(screen.getByText("Wayside Table didn’t import the file")).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong on our side/)).toBeNull();
  });

  it("says so when the file did not import", async () => {
    api.importCampaign.mockRejectedValue(new Error("nope"));
    await chooseImport();

    await userEvent.upload(
      screen.getByLabelText("The export file"),
      new File(["zip"], "a.zip", { type: "application/zip" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Import the campaign" }));

    expect(await screen.findByText("Wayside Table didn’t import the file")).toBeInTheDocument();
  });
});

/* ── The file is read after the upload (#1054, IS-492) ────────────────────── */

describe("New campaign · an import the server is still reading", () => {
  const zip = new File(["zip"], "a.zip", { type: "application/zip" });

  async function sendAFile() {
    renderNew();
    await userEvent.click(await screen.findByRole("radio", { name: /Import a campaign/ }));
    await userEvent.upload(screen.getByLabelText("The export file"), zip);
    await userEvent.click(screen.getByRole("button", { name: "Import the campaign" }));
  }

  it("says the file is waiting to be read, with nothing left to submit", async () => {
    api.importCampaign.mockResolvedValue(importJob("waiting"));
    api.fetchImportJob.mockResolvedValue(importJob("waiting"));
    await sendAFile();

    const line = await screen.findByRole("status");
    expect(line).toHaveTextContent(
      "The file is in, and waiting to be read. You can leave this page: the import carries on.",
    );
    expect(screen.queryByRole("button", { name: "Import the campaign" })).toBeNull();
    expect(screen.queryByLabelText("The export file")).toBeNull();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("says the file is being read", async () => {
    api.importCampaign.mockResolvedValue(importJob("working"));
    api.fetchImportJob.mockResolvedValue(importJob("working"));
    await sendAFile();
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Reading the file. You can leave this page: the import carries on.",
    );
  });

  it("ends on the imported banner, as it always did", async () => {
    api.importCampaign.mockResolvedValue(importJob("waiting"));
    api.fetchImportJob.mockResolvedValue(
      importDone({ id: "c7", name: "The Amberwake Accord", unlinked_member_count: 4 }),
    );
    await sendAFile();
    expect(
      await screen.findByText("Imported “The Amberwake Accord”", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open it" })).toHaveAttribute("href", "/campaigns/c7");
    expect(screen.queryByText(/waiting to be read|Reading the file/)).toBeNull();
  });

  it("ends on the refusal banner, in the server's words, with the file to choose again", async () => {
    const detail = "data.json is not a Wayside Table export: it must hold one object.";
    api.importCampaign.mockResolvedValue(importJob("waiting"));
    api.fetchImportJob.mockResolvedValue(importJob("failed", { status_code: 422, detail }));
    await sendAFile();
    expect(await screen.findByText(detail, {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByText("Wayside Table didn’t import the file")).toBeInTheDocument();
    expect(screen.getByLabelText("The export file")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import the campaign" })).toBeInTheDocument();
  });

  it("opens on the import when one was left under way, and says where it is", async () => {
    api.fetchLatestImportJob.mockResolvedValue(importJob("working"));
    api.fetchImportJob.mockResolvedValue(importJob("working"));
    renderNew();
    expect(await screen.findByRole("status")).toHaveTextContent("Reading the file.");
    expect(screen.getByRole("radio", { name: /Import a campaign/ })).toBeChecked();
    expect(api.importCampaign).not.toHaveBeenCalled();
    // Another way to start is still theirs to choose meanwhile.
    await userEvent.click(screen.getByRole("radio", { name: /Start from nothing/ }));
    expect(screen.queryByRole("status")).toBeNull();
    expect(screen.getByRole("button", { name: "Create the campaign" })).toBeInTheDocument();
  });

  it("shows the answer of an import that ended while they were away", async () => {
    api.fetchLatestImportJob.mockResolvedValue(
      importDone({
        id: "c7",
        name: "The Amberwake Accord",
        unlinked_member_count: 4,
        files_left_out: [{ kind: "map", name: "The coast", reason: "pixels", size_bytes: 1024 }],
      }),
    );
    renderNew();
    expect(await screen.findByText("Imported “The Amberwake Accord”")).toBeInTheDocument();
    expect(screen.getByText("1 file didn’t come over")).toBeInTheDocument();
  });
});

/* ── Leaving ──────────────────────────────────────────────────────────────── */

describe("New campaign · Cancel", () => {
  it("goes back to Home", async () => {
    const router = renderNew();
    await userEvent.click(await within(form()).findByRole("link", { name: "Cancel" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/dashboard"));
  });
});
