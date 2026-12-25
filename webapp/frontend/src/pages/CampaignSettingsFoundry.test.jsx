/**
 * Settings → Foundry (CAMP-16), with the server stubbed.
 *
 * The four states lane 2b drew (not paired, a code made, connected, world
 * closed), who may remove whom and who may unpair, the code's failure, the
 * clipboard, and the polling that follows the page being shown or hidden.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsFoundry, { spellCode } from "./CampaignSettingsFoundry.jsx";

const api = vi.hoisted(() => ({ fetchCampaign: vi.fn(), fetchCampaigns: vi.fn() }));
const fdy = vi.hoisted(() => ({
  fetchFoundry: vi.fn(),
  makePairingCode: vi.fn(),
  removeFoundryGm: vi.fn(),
  unpairFoundry: vi.fn(),
  fetchFoundryCommands: vi.fn(),
  cancelFoundryCommand: vi.fn(),
  fetchFoundrySuggestions: vi.fn(async () => []),
  acceptFoundrySuggestion: vi.fn(),
  dismissFoundrySuggestion: vi.fn(),
  fetchPageFoundrySuggestions: vi.fn(),
  fetchPageLedgerItems: vi.fn(),
}));
const auth = vi.hoisted(() => ({ user: { id: "u-ryan", display_name: "Ryan" } }));

vi.mock("../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../api/foundry.js", () => fdy);
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: auth.user }) }));

const CAMPAIGN = "c1";
const URL_ = "https://questboard.example/api/foundry/module.json";
const WORLD = {
  world_id: "w",
  world_title: "The Amberwake Accord",
  system_id: "pf2e",
  system_version: "8.7.0",
  core_version: "14.369",
  module_version: "5.0.0",
  paired_at: "2026-11-07T10:00:00Z",
  last_seen_at: null,
};
const ME = { id: "u-ryan", display_name: "Ryan" };
const SAM = { id: "u-sam", display_name: "Sam Okafor" };
const gm = (id, name, by, last = null) => ({
  id,
  foundry_user_name: name,
  paired_by: by,
  created_at: "2026-11-07T10:00:00Z",
  last_seen_at: last,
});
const RYAN_GM = gm("t1", "Ryan", ME);
const TEST_GM = gm("t2", "Test-GM", SAM);

const status = (over = {}) => ({
  world: null,
  link: { state: "not_connected", holder: null, standby: 0 },
  gms: [],
  module: { manifest_url: URL_, version: "5.0.0" },
  can_unpair: true,
  ...over,
});
const connected = (over = {}) =>
  status({
    world: WORLD,
    link: { state: "connected", holder: { foundry_user_name: "Ryan", since: "x" }, standby: 1 },
    gms: [RYAN_GM, TEST_GM],
    ...over,
  });

function renderPage() {
  return render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/foundry`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/foundry" element={<CampaignSettingsFoundry />} />
      </Routes>
    </MemoryRouter>,
  );
}

let writeText;
beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue({
    id: CAMPAIGN,
    name: "The Amberwake Accord",
    is_owner: true,
    owner: ME,
  });
  fdy.fetchFoundry.mockResolvedValue(status());
  fdy.makePairingCode.mockResolvedValue({ code: "ABCD-EFGH", expires_at: "x" });
  fdy.removeFoundryGm.mockResolvedValue(undefined);
  fdy.unpairFoundry.mockResolvedValue(undefined);
  fdy.fetchFoundryCommands.mockResolvedValue({ commands: [] });
  fdy.cancelFoundryCommand.mockResolvedValue(undefined);
  writeText = vi.fn().mockResolvedValue(undefined);
});

/** setup() installs its own clipboard, so ours goes in after it. */
function setup() {
  const user = userEvent.setup();
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  return user;
}

/** The paired page has drawn (the loading line is a status too). */
const paired = () => screen.findByText("Foundry GMs paired");
afterEach(() => {
  vi.clearAllMocks();
  vi.useRealTimers();
});

describe("Foundry · not paired", () => {
  it("draws both steps and copies the manifest link", async () => {
    const user = setup();
    renderPage();
    expect(await screen.findByText("1. Add the Wayside Table module to Foundry")).toBeInTheDocument();
    expect(screen.getByText("2. Pair your world")).toBeInTheDocument();
    expect(screen.getByLabelText("Manifest URL")).toHaveValue(URL_);
    await user.click(screen.getByRole("button", { name: "Copy the manifest link" }));
    expect(writeText).toHaveBeenCalledWith(URL_);
  });

  it("makes a code, spells it out, and copies it", async () => {
    const user = setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Get a code" }));
    const code = await screen.findByRole("img", { name: "Pairing code A B C D, E F G H" });
    expect(code).toHaveTextContent("ABCD-EFGH");
    expect(fdy.makePairingCode).toHaveBeenCalledWith(CAMPAIGN);
    expect(
      screen.getByText(/It works once, for the next 10 minutes\./),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy the code" }));
    expect(writeText).toHaveBeenCalledWith("ABCD-EFGH");
    await user.click(screen.getByRole("button", { name: "Make a new code" }));
    await waitFor(() => expect(fdy.makePairingCode).toHaveBeenCalledTimes(2));
  });

  it("shows the server's sentence when a code cannot be made", async () => {
    const user = setup();
    fdy.makePairingCode.mockRejectedValue(
      Object.assign(new Error("Too many codes. Wait a minute."), { status: 429 }),
    );
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Get a code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many codes. Wait a minute.");
  });

  it("falls back to the plain sentence on a server error", async () => {
    const user = setup();
    fdy.makePairingCode.mockRejectedValue(Object.assign(new Error("boom"), { status: 500 }));
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Get a code" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Wayside Table couldn’t make a pairing code. Try again in a moment.",
    );
  });
});

describe("Foundry · paired", () => {
  it("connected: names the holder, the waiting GM (singular) and each row", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected());
    renderPage();
    await paired();
    const live = screen.getByRole("status");
    // Polled, so not from the client's cache.
    expect(fdy.fetchFoundry).toHaveBeenCalledWith(expect.anything(), { cache: false });
    expect(live).toHaveTextContent("Connected · Ryan’s browser holds the link · 1 more GM waiting");
    expect(screen.getByText("The Amberwake Accord")).toBeInTheDocument();
    const rows = screen.getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("RyanPaired by you on");
    expect(rows[0]).toHaveTextContent("Holds the link");
    expect(rows[1]).toHaveTextContent("Paired by Sam Okafor on");
    expect(rows[1]).toHaveTextContent("Waiting");
    expect(screen.getByText("Pair another GM")).toBeInTheDocument();
  });

  it("says GMs (plural) from two up, and nothing at none", async () => {
    fdy.fetchFoundry.mockResolvedValue(
      connected({ link: { state: "connected", holder: { foundry_user_name: "Ryan" }, standby: 2 } }),
    );
    const { unmount } = renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent("· 2 more GMs waiting");
    unmount();
    fdy.fetchFoundry.mockResolvedValue(
      connected({ link: { state: "connected", holder: { foundry_user_name: "Ryan" }, standby: 0 } }),
    );
    renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent("Connected · Ryan’s browser holds the link");
    expect(screen.getByRole("status")).not.toHaveTextContent("waiting");
  });

  it("world closed: says so, with last seen only when known", async () => {
    const seen = new Date(Date.now() - 3 * 3600 * 1000).toISOString();
    fdy.fetchFoundry.mockResolvedValue(
      connected({
        world: { ...WORLD, last_seen_at: seen },
        link: { state: "not_connected", holder: null, standby: 0 },
        gms: [gm("t1", "Ryan", ME, seen)],
      }),
    );
    const { unmount } = renderPage();
    await paired();
    const live = screen.getByRole("status");
    expect(live).toHaveTextContent("Not connected: open the world in Foundry. Last seen 3 hours ago.");
    expect(screen.getByRole("listitem")).toHaveTextContent("Last seen 3 hours ago");
    unmount();
    fdy.fetchFoundry.mockResolvedValue(
      connected({ link: { state: "not_connected", holder: null, standby: 0 } }),
    );
    renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent("Not connected: open the world in Foundry.");
    expect(screen.getByRole("status")).not.toHaveTextContent("Last seen");
  });

  it("an unknown pairer shows just the date", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ gms: [gm("t9", "Orphan", null)] }));
    renderPage();
    const row = await screen.findByRole("listitem");
    expect(row).toHaveTextContent(/^OrphanPaired on .+ · WaitingRemove$/);
    expect(row).not.toHaveTextContent("Paired by");
  });

  it("the owner removes any GM, then the status is read again", async () => {
    const user = setup();
    fdy.fetchFoundry.mockResolvedValue(connected());
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Remove Test-GM" }));
    expect(fdy.removeFoundryGm).toHaveBeenCalledWith(CAMPAIGN, "t2");
    await waitFor(() => expect(fdy.fetchFoundry).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("button", { name: "Remove Ryan" })).toBeInTheDocument();
  });

  it("a GM who is not the owner removes only the ones they paired, and cannot unpair", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ can_unpair: false }));
    renderPage();
    await paired();
    expect(screen.getByRole("button", { name: "Remove Ryan" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Test-GM" })).toBeNull();
    expect(screen.queryByText("Unpair this world")).toBeNull();
  });

  it("unpair asks first, then calls the endpoint and reads the status again", async () => {
    const user = setup();
    fdy.fetchFoundry.mockResolvedValueOnce(connected());
    fdy.fetchFoundry.mockResolvedValue(status());
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Unpair this world…" }));
    expect(fdy.unpairFoundry).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Unpair world" }));
    expect(fdy.unpairFoundry).toHaveBeenCalledWith(CAMPAIGN);
    expect(await screen.findByText("1. Add the Wayside Table module to Foundry")).toBeInTheDocument();
  });
});

describe("Foundry · polling", () => {
  it("asks every 15 seconds while visible, and stops while hidden", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    fdy.fetchFoundry.mockResolvedValue(connected());
    renderPage();
    await paired();
    const base = fdy.fetchFoundry.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(fdy.fetchFoundry.mock.calls.length).toBe(base + 1);

    let state = "hidden";
    Object.defineProperty(document, "visibilityState", { get: () => state, configurable: true });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(60000);
    });
    expect(fdy.fetchFoundry.mock.calls.length).toBe(base + 1);

    state = "visible";
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(fdy.fetchFoundry.mock.calls.length).toBe(base + 2);
    delete document.visibilityState;
  });
});

it("spells a code half by half", () => {
  expect(spellCode("ABCD-EFGH")).toBe("A B C D, E F G H");
});

/* ── Sending (#9): what is waiting, what failed, the mismatch ──────────────── */

const hoursAgo = (h) => new Date(Date.now() - h * 3600 * 1000).toISOString();
const cmd = (over = {}) => ({
  id: "c1",
  kind: "create_actor",
  label: "Aldous Pellow",
  status: "queued",
  attempts: 0,
  error_code: null,
  error: null,
  created_at: hoursAgo(3),
  done_at: null,
  ...over,
});
/** The two reads the page makes: the waiting list, and the recent ones. */
const commandsAre = ({ waiting = [], recent = [] } = {}) =>
  fdy.fetchFoundryCommands.mockImplementation(async (_id, which) => ({
    commands: which === "waiting" ? waiting : recent,
  }));

describe("Foundry · what is waiting", () => {
  it("says nothing at none", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 0 }));
    renderPage();
    await paired();
    expect(screen.queryByText(/waiting for Foundry/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "See them" })).not.toBeInTheDocument();
  });

  it("says one thing, singular, and then many, plural", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 1 }));
    const { unmount } = renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent("1 thing waiting for Foundry");
    unmount();
    fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 3 }));
    renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent("3 things waiting for Foundry");
  });

  it("See them lists each with when and status, and Cancel only on a queued one", async () => {
    const user = setup();
    fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 2 }));
    commandsAre({
      waiting: [cmd(), cmd({ id: "c2", label: "Wenna Stroud", status: "sent", created_at: hoursAgo(1) })],
    });
    renderPage();
    await paired();
    await user.click(screen.getByRole("button", { name: "See them" }));
    expect(await screen.findByText("Aldous Pellow · sent 3 hours ago · Waiting")).toBeInTheDocument();
    expect(screen.getByText("Wenna Stroud · sent 1 hour ago · Sending")).toBeInTheDocument();
    expect(fdy.fetchFoundryCommands).toHaveBeenCalledWith(CAMPAIGN, "waiting");
    expect(screen.getByRole("button", { name: "Cancel sending Aldous Pellow" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel sending Wenna Stroud" })).not.toBeInTheDocument();
  });

  it("Cancel deletes the command, then reads the list and the count again", async () => {
    const user = setup();
    fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 1 }));
    let waiting = [cmd()];
    fdy.fetchFoundryCommands.mockImplementation(async (_id, which) => ({
      commands: which === "waiting" ? waiting : [],
    }));
    fdy.cancelFoundryCommand.mockImplementation(async () => {
      waiting = [];
      fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 0 }));
    });
    renderPage();
    await paired();
    await user.click(screen.getByRole("button", { name: "See them" }));
    await user.click(await screen.findByRole("button", { name: "Cancel sending Aldous Pellow" }));
    expect(fdy.cancelFoundryCommand).toHaveBeenCalledWith(CAMPAIGN, "c1");
    await waitFor(() => expect(screen.queryByText(/Aldous Pellow/)).not.toBeInTheDocument());
    expect(screen.queryByText(/waiting for Foundry/)).not.toBeInTheDocument();
  });

  it("a Cancel that is refused shows the server's sentence", async () => {
    const user = setup();
    fdy.fetchFoundry.mockResolvedValue(connected({ waiting: 1 }));
    commandsAre({ waiting: [cmd()] });
    fdy.cancelFoundryCommand.mockRejectedValue(
      Object.assign(new Error("It has already been sent."), { status: 409 }),
    );
    renderPage();
    await paired();
    await user.click(screen.getByRole("button", { name: "See them" }));
    await user.click(await screen.findByRole("button", { name: "Cancel sending Aldous Pellow" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("It has already been sent.");
  });
});

describe("Foundry · recent failures", () => {
  it("lists a failure from the last 7 days, and leaves out an older one and a success", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected());
    commandsAre({
      recent: [
        cmd({ id: "f1", status: "failed", error: "The world has no such folder.", done_at: hoursAgo(5) }),
        cmd({ id: "f2", label: "Old One", status: "failed", error: "x", done_at: hoursAgo(24 * 8) }),
        cmd({ id: "d1", label: "Fine One", status: "done", done_at: hoursAgo(2) }),
      ],
    });
    renderPage();
    await paired();
    expect(await screen.findByText("Foundry couldn’t add Aldous Pellow: The world has no such folder.")).toBeInTheDocument();
    expect(screen.queryByText(/Old One/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Fine One/)).not.toBeInTheDocument();
    expect(fdy.fetchFoundryCommands).toHaveBeenCalledWith(CAMPAIGN, "recent");
  });

  it("an expired one has its own line", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected());
    commandsAre({
      recent: [cmd({ status: "failed", error_code: "expired", error: "expired", done_at: hoursAgo(1) })],
    });
    renderPage();
    await paired();
    expect(
      await screen.findByText(
        "Aldous Pellow · Wayside Table waited 14 days for the world to open, so it didn’t send it. Send it again from its page.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/couldn’t be added/)).not.toBeInTheDocument();
  });

  it("an expired handout waited minutes, and says so (#1776)", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected());
    commandsAre({
      recent: [cmd({ kind: "show_journal", label: "The warrant", status: "failed", error_code: "expired", error: "x", done_at: hoursAgo(1) })],
    });
    renderPage();
    await paired();
    expect(await screen.findByText(/^The warrant · Foundry didn’t open in time/)).toBeInTheDocument();
    expect(screen.queryByText(/14 days/)).not.toBeInTheDocument();
  });
});

describe("Foundry · the generic fallback (#10)", () => {
  const LINE =
    "This game system doesn\u2019t have full Foundry support yet: Send to Foundry adds the name and a journal page with the description.";

  it("says how much a send carries when the adapter is generic", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ adapter: "generic" }));
    renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent(LINE);
  });

  it("says nothing for a full adapter or none", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ adapter: "pf2e" }));
    renderPage();
    await paired();
    expect(screen.getByRole("status")).not.toHaveTextContent("full Foundry support");
  });
});

describe("Foundry · a system mismatch", () => {
  it("says what each plays, with the campaign's game by name", async () => {
    fdy.fetchFoundry.mockResolvedValue(
      connected({ world_system_mismatch: { campaign: "pf2e", world: "dnd5e" } }),
    );
    api.fetchCampaign.mockResolvedValue({
      id: CAMPAIGN,
      is_owner: true,
      owner: ME,
      game_system_ref: { id: "g", key: "pf2e", name: "Pathfinder 2e" },
    });
    renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent(
      "This campaign plays Pathfinder 2e, but the paired world runs dnd5e. Sending to Foundry is off until they match.",
    );
  });

  it("falls back to the key when the game has no name", async () => {
    fdy.fetchFoundry.mockResolvedValue(
      connected({ world_system_mismatch: { campaign: "pf2e", world: "dnd5e" } }),
    );
    renderPage();
    await paired();
    expect(screen.getByRole("status")).toHaveTextContent("This campaign plays pf2e, but");
  });

  it("is absent when they match", async () => {
    fdy.fetchFoundry.mockResolvedValue(connected({ world_system_mismatch: null }));
    renderPage();
    await paired();
    expect(screen.getByRole("status")).not.toHaveTextContent("Sending to Foundry is off");
  });
});
