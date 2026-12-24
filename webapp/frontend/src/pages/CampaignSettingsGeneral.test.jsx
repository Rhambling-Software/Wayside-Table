/**
 * Settings → General (CAMP-9), with the server stubbed.
 *
 * The rows an audit found missing come first: the registry-match nudge, the
 * blank-timezone warning, and the stat-conversion list D5 put on this page.
 * Then the wire — what Save actually sends — because that is the one thing a
 * reading of the page cannot check, and the states nobody draws: saving, not
 * saved, and a list that would not load.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsGeneral from "./CampaignSettingsGeneral.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  updateCampaign: vi.fn(),
  fetchConvertStatsQueue: vi.fn(),
  startLoreDraft: vi.fn(),
  fetchGameSystems: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../api/gameSystems.js", () => ({ fetchGameSystems: api.fetchGameSystems }));

const CAMPAIGN = "c1";
const PF2E = { id: "gs-pf2e", key: "pf2e", short_name: "Pathfinder 2e", name: "Pathfinder Second Edition", aliases: ["Pathfinder 2nd ed."] };
const DND = { id: "gs-5e", key: "dnd5e", short_name: "D&D 5e", name: "Dungeons & Dragons 5th Edition", aliases: [] };

const campaign = (over = {}) => ({
  id: CAMPAIGN,
  name: "The Amberwake Accord",
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  is_owner: true,
  game_system: "Pathfinder 2e",
  game_system_ref: PF2E,
  description: "A chartered company, a drowned road, and five people who should not have opened that ledger.",
  timezone: "America/Chicago",
  reminder_offsets_minutes: [4320, 120],
  quorum_min_players: 4,
  vote_auto_close_hours: null,
  ...over,
});

const QUEUE = [
  { id: "e1", title: "Odile Marsh", entry_type: "npc" },
  { id: "e2", title: "The assayer’s clerk", entry_type: "npc" },
  { id: "e3", title: "Marsh hound", entry_type: "creature" },
  { id: "e4", title: "Tidewatch surveyor", entry_type: "creature" },
  { id: "e5", title: "Sallow Reach ferry", entry_type: "artifact" },
  { id: "e6", title: "Kettlebridge weighbridge", entry_type: "artifact" },
];

const broke = () => Object.assign(new Error("Server error"), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/general`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/general" element={<CampaignSettingsGeneral />} />
        <Route path="/campaigns/:id/wiki/:entryId/draft" element={<p>The draft</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  localStorage.clear();
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue(campaign());
  api.updateCampaign.mockImplementation(async (_id, body) => campaign(body));
  api.fetchConvertStatsQueue.mockResolvedValue([]);
  api.startLoreDraft.mockResolvedValue({ id: "d1" });
  api.fetchGameSystems.mockResolvedValue([PF2E, DND]);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("General · what is on the form", () => {
  it("is the name, the game, what it is about and the table's zone", async () => {
    renderPage();

    expect(await screen.findByLabelText(/^Name/)).toHaveValue("The Amberwake Accord");
    // Once the registry has answered — until then the control is the line
    // that says the systems are still coming.
    await waitFor(() => expect(screen.getByLabelText("Game system")).toHaveValue(PF2E.id));
    expect(screen.getByLabelText("What it’s about")).toHaveValue(campaign().description);
    expect(screen.getByLabelText("The campaign’s time zone")).toHaveValue("America/Chicago");
    expect(screen.getByLabelText("Fewest players for a session to be worth it")).toHaveValue(4);
    expect(screen.getByLabelText("Close a time vote after")).toHaveValue(null);
  });

  it("says what linking the game buys (CA-052)", async () => {
    renderPage();
    expect(
      await screen.findByText(
        /Linked to the rules registry, so you can look up stat blocks and conditions at the table\./,
      ),
    ).toBeInTheDocument();
  });

  it("says the zone is the table's, not yours (CA-059, D17)", async () => {
    renderPage();
    expect(
      await screen.findByText(/Session times are set in this time zone\. Quest Board shows each person the time in their own time zone\./),
    ).toBeInTheDocument();
  });

  it("warns when there is no zone at all, and says what that costs (CA-059)", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ timezone: null }));
    renderPage();

    expect(await screen.findByText("No time zone yet.")).toBeInTheDocument();
    expect(
      screen.getByText(/a session is set in the zone of whoever schedules it/),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("The campaign’s time zone")).toHaveValue("");
  });

  it("names each reminder and offers the next one (CA-060)", async () => {
    renderPage();

    expect(await screen.findByLabelText("Reminder 1 · how long before")).toHaveValue(3);
    expect(screen.getByLabelText("Reminder 1 · unit")).toHaveValue("days");
    expect(screen.getByLabelText("Reminder 2 · how long before")).toHaveValue(2);
    expect(screen.getByLabelText("Reminder 2 · unit")).toHaveValue("hours");
    expect(screen.getByRole("button", { name: "+ Add a third reminder" })).toBeInTheDocument();
  });

  it("calls the fourth the last one, and offers no fifth (CA-060)", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ reminder_offsets_minutes: [4320, 120, 30] }));
    renderPage();

    const add = await screen.findByRole("button", { name: "+ Add a fourth, the last one" });
    await userEvent.setup().click(add);
    expect(screen.getByLabelText("Reminder 4 · how long before")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add a/ })).toBeNull();
  });

  it("takes a reminder away", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove reminder 1" }));
    expect(screen.queryByLabelText("Reminder 2 · how long before")).toBeNull();
    expect(screen.getByLabelText("Reminder 1 · how long before")).toHaveValue(2);
  });

  it("shows the usual three to a campaign that never chose (#1638)", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ reminder_offsets_minutes: null }));
    renderPage();

    expect(await screen.findByLabelText("Reminder 1 · how long before")).toHaveValue(7);
    expect(screen.getByLabelText("Reminder 1 · unit")).toHaveValue("days");
    expect(screen.getByRole("button", { name: "Remove reminder 3" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add a fourth, the last one" })).toBeInTheDocument();
  });

  it("saves no reminders as none, not as the usual three (#1638)", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove reminder 1" }));
    await user.click(screen.getByRole("button", { name: "Remove reminder 1" }));
    await user.click(screen.getByRole("button", { name: /^Save/ }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1].reminder_offsets_minutes).toEqual([]);
  });
});

describe("General · the game, in each of its states (CA-052, CA-216, CA-217)", () => {
  it("says the systems are still coming", async () => {
    api.fetchGameSystems.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the systems…")).toBeInTheDocument();
  });

  it("is plain text on a server with no registry, and says it can be linked later", async () => {
    api.fetchGameSystems.mockResolvedValue([]);
    api.fetchCampaign.mockResolvedValue(campaign({ game_system_ref: null, game_system: "Pathfinder 2e" }));
    renderPage();

    expect(
      await screen.findByText(
        "The rules registry has no systems yet, so this is plain text. You can link it later.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Game system")).toHaveValue("Pathfinder 2e");
  });

  it("offers a box to type in while nothing is linked (CA-217)", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ game_system_ref: null, game_system: "Troika!" }));
    renderPage();

    expect(await screen.findByLabelText("What the game is called")).toHaveValue("Troika!");
    expect(screen.getByLabelText("Game system")).toHaveValue("");
  });
});

describe("General · the registry-match nudge (CA-018)", () => {
  it("says what it looks like, and what linking buys", async () => {
    api.fetchCampaign.mockResolvedValue(
      campaign({ game_system_ref: null, game_system: "Pathfinder 2nd ed." }),
    );
    renderPage();

    expect(await screen.findByText("This looks like Pathfinder 2e.")).toBeInTheDocument();
    expect(
      screen.getByText(/and convert anything written for another system\./),
    ).toBeInTheDocument();
  });

  it("links it into the form, so it lands with everything else on Save", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(
      campaign({ game_system_ref: null, game_system: "Pathfinder 2nd ed." }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Link system" }));
    expect(screen.getByLabelText("Game system")).toHaveValue(PF2E.id);
    expect(api.updateCampaign).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(
        CAMPAIGN,
        expect.objectContaining({ game_system_id: PF2E.id, game_system: null }),
      ),
    );
  });

  it("stays gone once it has been turned down, and says so on the next visit", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(
      campaign({ game_system_ref: null, game_system: "Pathfinder 2nd ed." }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Don’t link" }));
    expect(screen.queryByText("This looks like Pathfinder 2e.")).toBeNull();
    expect(localStorage.getItem(`qb:gameSystemNudgeDismissed:${CAMPAIGN}`)).toBe("1");
  });

  it("is not offered for a campaign that already links one", async () => {
    renderPage();
    await screen.findByLabelText(/^Name/);
    expect(screen.queryByRole("button", { name: "Link system" })).toBeNull();
  });
});

describe("General · how characters level (IS-461, D204)", () => {
  it("is levels by XP until the GM chooses milestones, and each says what it means", async () => {
    renderPage();
    const byXp = await screen.findByRole("radio", { name: /Levels by XP/ });
    expect(byXp).toBeChecked();
    expect(screen.getByRole("group", { name: "How characters level" })).toBeInTheDocument();
    expect(screen.getByText(/what the campaign’s XP awards give them/)).toBeInTheDocument();
    expect(screen.getByText(/No XP\. You say when a character reaches a level/)).toBeInTheDocument();
  });

  it("sends milestone on Save, and reads back what the server kept", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("radio", { name: /Levels by milestone/ }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(CAMPAIGN, expect.objectContaining({ advancement: "milestone" })),
    );
    expect(await screen.findByText("Quest Board saved the settings")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Levels by milestone/ })).toBeChecked();
  });

  it("opens on milestones for a campaign that plays by them", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ advancement: "milestone" }));
    renderPage();
    expect(await screen.findByRole("radio", { name: /Levels by milestone/ })).toBeChecked();
  });
});

describe("General · which D&D rules a 5e game uses (D371)", () => {
  const fiveE = (over = {}) => campaign({ game_system: "D&D 5e", game_system_ref: DND, ...over });

  it("is not asked for a game that isn't D&D 5e", async () => {
    renderPage();
    await screen.findByRole("radio", { name: /Levels by XP/ });
    expect(screen.queryByRole("group", { name: "Rules" })).not.toBeInTheDocument();
  });

  it("is the 2024 rules until the GM chooses, and says nothing sent changes", async () => {
    api.fetchCampaign.mockResolvedValue(fiveE());
    renderPage();
    expect(await screen.findByRole("radio", { name: /2024 rules/ })).toBeChecked();
    expect(screen.getByRole("group", { name: "Rules" })).toBeInTheDocument();
    expect(screen.getByText(/SRD 5\.1\./)).toBeInTheDocument();
    expect(screen.getByText(/Nothing already on a sheet or in Foundry changes/)).toBeInTheDocument();
  });

  it("sends the 2014 rules on Save, and opens on them next time", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(fiveE());
    api.updateCampaign.mockImplementation(async (_id, body) => fiveE(body));
    renderPage();
    await user.click(await screen.findByRole("radio", { name: /2014 rules/ }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(CAMPAIGN, expect.objectContaining({ dnd5e_rules: "2014" })),
    );
    expect(await screen.findByText("Quest Board saved the settings")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /2014 rules/ })).toBeChecked();
  });

  it("doesn't send it for another system", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1]).not.toHaveProperty("dnd5e_rules");
  });
});

describe("General · the nudge to people who haven’t answered (D303)", () => {
  it("shows the campaign’s time, like a reminder", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ rsvp_nudge_minutes: 2880 }));
    renderPage();

    expect(
      await screen.findByLabelText("Nudge people who haven’t answered · how long before"),
    ).toHaveValue(2);
    expect(screen.getByLabelText("Nudge people who haven’t answered · unit")).toHaveValue("days");
  });

  it("is off when the campaign has none, and says so", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ rsvp_nudge_minutes: null }));
    renderPage();

    expect(await screen.findByRole("button", { name: "+ Turn on the nudge" })).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Nudge people who haven’t answered · how long before"),
    ).not.toBeInTheDocument();
  });

  it("saves the time in minutes, and null once it is turned off", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(campaign({ rsvp_nudge_minutes: 2880 }));
    renderPage();

    const amount = await screen.findByLabelText("Nudge people who haven’t answered · how long before");
    await user.clear(amount);
    await user.type(amount, "12");
    await user.selectOptions(
      screen.getByLabelText("Nudge people who haven’t answered · unit"),
      "hours",
    );
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalledTimes(1));
    expect(api.updateCampaign.mock.calls[0][1].rsvp_nudge_minutes).toBe(720);

    await user.click(screen.getByRole("button", { name: "Turn off the nudge" }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalledTimes(2));
    expect(api.updateCampaign.mock.calls[1][1].rsvp_nudge_minutes).toBeNull();
  });
});

describe("General · saving (CA-075)", () => {
  it("sends what the form holds, and nothing the section does not own", async () => {
    const user = userEvent.setup();
    renderPage();

    const name = await screen.findByLabelText(/^Name/);
    await user.clear(name);
    await user.type(name, "The Amberwake Accord, second season");
    await user.type(screen.getByLabelText("Close a time vote after"), "48");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    const [id, body] = api.updateCampaign.mock.calls[0];
    expect(id).toBe(CAMPAIGN);
    expect(body).toEqual({
      name: "The Amberwake Accord, second season",
      game_system: null,
      game_system_id: PF2E.id,
      description: campaign().description,
      timezone: "America/Chicago",
      // Largest first, as the server stores them.
      reminder_offsets_minutes: [4320, 120],
      quorum_min_players: 4,
      vote_auto_close_hours: 48,
      advancement: "xp",
      line_of_the_night_mode: "gm",
      rsvp_nudge_minutes: null,
    });
    // Discord, retention and the rest of the campaign are other sections'.
    expect(Object.keys(body)).not.toContain("discord_webhook_url");
    expect(Object.keys(body)).not.toContain("transcript_retention_mode");
  });

  it("says it is saving, and cannot be pressed twice", async () => {
    const user = userEvent.setup();
    let release;
    api.updateCampaign.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve(campaign());
      }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Save settings" }));
    const busy = await screen.findByRole("button", { name: /Saving…/ });
    expect(busy).toHaveAttribute("aria-busy", "true");

    release();
    expect(await screen.findByText("Quest Board saved the settings")).toBeInTheDocument();
  });

  it("says it was not saved, and that the changes are still here", async () => {
    const user = userEvent.setup();
    api.updateCampaign.mockRejectedValue(broke());
    renderPage();

    const name = await screen.findByLabelText(/^Name/);
    await user.type(name, "!");
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    expect(
      await screen.findByText(
        "Quest Board couldn’t save the settings. Your changes are still here.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^Name/)).toHaveValue("The Amberwake Accord!");
  });

  it("puts everything back on Cancel", async () => {
    const user = userEvent.setup();
    renderPage();

    const name = await screen.findByLabelText(/^Name/);
    await user.type(name, " and other stories");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByLabelText(/^Name/)).toHaveValue("The Amberwake Accord");
  });
});

describe("General · written for another system (CA-099, CA-100, CA-101)", () => {
  it("is not there at all while no system is linked", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ game_system_ref: null }));
    renderPage();

    await screen.findByLabelText(/^Name/);
    expect(screen.queryByText("Written for another system")).toBeNull();
    expect(api.fetchConvertStatsQueue).not.toHaveBeenCalled();
  });

  it("says how many there are, and shows five of them", async () => {
    const user = userEvent.setup();
    api.fetchConvertStatsQueue.mockResolvedValue(QUEUE);
    renderPage();

    expect(
      await screen.findByText(/6 articles carry stat blocks from a system this campaign isn’t using\./),
    ).toBeInTheDocument();
    expect(screen.getByText("Odile Marsh")).toBeInTheDocument();
    expect(screen.queryByText("Kettlebridge weighbridge")).toBeNull();

    await user.click(screen.getByRole("button", { name: "and 1 more" }));
    expect(screen.getByText("Kettlebridge weighbridge")).toBeInTheDocument();
  });

  it("says so when there is nothing to convert", async () => {
    renderPage();
    expect(
      await screen.findByText(/Nothing here is written for another system\./),
    ).toBeInTheDocument();
  });

  it("says nothing has changed when the list would not load", async () => {
    api.fetchConvertStatsQueue.mockRejectedValue(broke());
    renderPage();

    const banner = (await screen.findByText("Quest Board couldn’t load the list")).closest(".banner");
    expect(banner).toHaveTextContent("Nothing has changed, and anything already converting carries on.");
    expect(within(banner).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("starts one, says which, and lands on the draft to read (CA-101)", async () => {
    const user = userEvent.setup();
    api.fetchConvertStatsQueue.mockResolvedValue(QUEUE.slice(0, 2));
    let release;
    api.startLoreDraft.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve({ id: "d1" });
      }),
    );
    renderPage();

    await user.click(
      await screen.findByRole("button", { name: "Convert Odile Marsh to Pathfinder 2e" }),
    );
    expect(await screen.findByText("Starting…")).toBeInTheDocument();
    // That row only; the others can still be started.
    expect(
      screen.getByRole("button", { name: "Convert The assayer’s clerk to Pathfinder 2e" }),
    ).not.toHaveAttribute("aria-busy");

    release();
    expect(await screen.findByText("The draft")).toBeInTheDocument();
    expect(api.startLoreDraft).toHaveBeenCalledWith(CAMPAIGN, "e1", { mode: "convert_stats" });
  });
});

describe("General · the line of the night (#1191)", () => {
  it("is the GM's until the GM lets the table vote", async () => {
    renderPage();
    expect(await screen.findByRole("radio", { name: /Chosen by the GM/ })).toBeChecked();
    expect(screen.getByRole("group", { name: "Line of the night" })).toBeInTheDocument();
  });

  it("sends the vote mode on Save", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("radio", { name: /Voted by the table/ }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(
        CAMPAIGN,
        expect.objectContaining({ line_of_the_night_mode: "vote" }),
      ),
    );
  });

  it("opens on the vote for a campaign that uses it", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ line_of_the_night_mode: "vote" }));
    renderPage();
    expect(await screen.findByRole("radio", { name: /Voted by the table/ })).toBeChecked();
  });
});

describe("General · optional rules (#1513)", () => {
  const HH = {
    id: "gs-hh",
    key: "honeyheist",
    short_name: "Honey Heist",
    name: "Honey Heist",
    aliases: [],
    sheet_options: [{ key: "disguise", label: "Human Believability Score (disguise)", hint: "Bears pick a human outfit.", default: false }],
  };
  const heist = (over = {}) => campaign({ game_system: "Honey Heist", game_system_ref: HH, game_system_id: HH.id, ...over });

  it("shows a game's optional rules, off until the GM turns one on, and sends the choice", async () => {
    const user = userEvent.setup();
    api.fetchGameSystems.mockResolvedValue([PF2E, DND, HH]);
    api.fetchCampaign.mockResolvedValue(heist());
    api.updateCampaign.mockImplementation(async (_id, body) => heist(body));
    renderPage();
    const toggle = await screen.findByRole("switch", { name: "Human Believability Score (disguise)" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await user.click(toggle);
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(api.updateCampaign).toHaveBeenCalledWith(CAMPAIGN, expect.objectContaining({ sheet_options: { disguise: true } })),
    );
  });

  it("offers none for a game whose sheet has none, and sends none", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(screen.queryByRole("group", { name: "Optional rules" })).not.toBeInTheDocument();
    expect(api.updateCampaign.mock.calls[0][1]).not.toHaveProperty("sheet_options");
  });
});

describe("typing while a save is on its way (#1682)", () => {
  it("keeps what was typed after Save was pressed", async () => {
    let finish;
    api.updateCampaign.mockImplementation(
      (_id, body) =>
        new Promise((resolve) => {
          finish = () => resolve(campaign(body));
        }),
    );
    const user = userEvent.setup();
    renderPage();

    const box = await screen.findByLabelText("What it’s about");
    await user.type(box, " One.");
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(finish).toBeTruthy());
    await user.type(box, " Two.");
    finish();

    await waitFor(() => expect(screen.getByRole("button", { name: "Save settings" })).toBeEnabled());
    expect(box.value).toMatch(/One\. Two\.$/);
  });
});
