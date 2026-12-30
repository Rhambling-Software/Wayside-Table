/**
 * Settings: the index and the frame (CAMP-9…17, `IS-199`, `IS-310`).
 *
 * The two things worth a test of their own are the two rules: every row says
 * whose it is, and a row this reader may not open is *absent* rather than
 * greyed. The rest is the frame — the way back out, and the Contents opening
 * into the sections — plus the states nobody draws: still loading, and would
 * not load.
 *
 * jsdom cannot evaluate a container query, so nothing here asserts what is
 * *visible* at a given width. The phone's back bar is checked by its presence
 * and its address, which is what the query in `CampaignSettings.css` shows and
 * hides; the desktop's way out is the Contents, and that is a pure function.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettings, { SettingsSection } from "./CampaignSettings.jsx";
import { campaignContents, barFor } from "../shell/useContents.js";
import { settingsSection } from "../shell/settingsSections.js";
import { routes } from "../App.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

const CAMPAIGN = "c1";
const CAMPAIGN_ROW = { id: CAMPAIGN, name: "The Amberwake Accord", owner: { id: "u-dana", display_name: "Dana Whitlock" }, is_owner: true };
const broke = () => Object.assign(new Error("Server error"), { status: 500 });

function renderIndex() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings`]}>
      <Routes>
        <Route path="/campaigns/:id/settings" element={<CampaignSettings />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
  api.fetchCampaign.mockResolvedValue(CAMPAIGN_ROW);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Settings · the index says whose each section is (IS-199)", () => {
  it("gives every section a summary and the person it belongs to", async () => {
    asGm();
    renderIndex();

    const general = (await screen.findByText("General")).closest("a");
    expect(general).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/settings/general`);
    expect(general).toHaveTextContent("The name, the system, the time zone, and when reminders go out.");
    expect(general).toHaveTextContent("GM · members read it on This week");

    const invites = screen.getByText("Invites & joining").closest("a");
    expect(invites).toHaveTextContent("Links people join by, and whether you approve them first.");
    expect(invites).toHaveTextContent("GM");

    expect(screen.getByText("Ownership").closest("a")).toHaveTextContent("Owner");
  });

  it("says how many sections are on it", async () => {
    asGm();
    renderIndex();
    expect(
      await screen.findByText("11 sections. Each says whose it is."),
    ).toBeInTheDocument();
  });

  it("leaves the owner's section out for a GM who does not own it — absent, not greyed", async () => {
    asGm();
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    renderIndex();

    await screen.findByText("General");
    expect(screen.queryByText("Ownership")).toBeNull();
    // Archive, export & delete stays: its export is any GM's.
    expect(screen.getByText("Archive, export & delete")).toBeInTheDocument();
    expect(screen.getByText(/10 sections\./)).toBeInTheDocument();
  });

  it("gives a plain player no sections and says whose it is", async () => {
    api.fetchCampaign.mockResolvedValue({ ...CAMPAIGN_ROW, is_owner: false });
    renderIndex();

    expect(await screen.findByText("Only the GM can open this section.")).toBeInTheDocument();
    expect(
      screen.getByText(/Members read the name, the game and what it’s about on This week\./),
    ).toBeInTheDocument();
    expect(screen.queryByText("General")).toBeNull();
    expect(screen.getByRole("link", { name: "Back to the campaign" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}`,
    );
  });

  it("gives an owner who does not run the table their own sections and nothing else", async () => {
    // #644: the owner may be a plain player, and Ownership is still theirs —
    // so is archiving and deleting, which is half of CAMP-17.
    renderIndex();

    expect(await screen.findByText("Ownership")).toBeInTheDocument();
    expect(screen.getByText("Archive, export & delete")).toBeInTheDocument();
    expect(screen.queryByText("General")).toBeNull();
    expect(screen.queryByText("Content packs")).toBeNull();
    expect(screen.getByText("Recording, retention & AI")).toBeInTheDocument();
    expect(screen.getByText(/3 sections\./)).toBeInTheDocument();
  });
});

describe("Settings · waiting, and a read that failed", () => {
  // Only while *neither* answer is in. A GM's rows need the campaign list and
  // nothing else, so they are drawn the moment it answers and the owner's row
  // grows in behind them rather than the page waiting on both.
  it("says what it is waiting for", async () => {
    api.fetchCampaigns.mockReturnValue(new Promise(() => {}));
    api.fetchCampaign.mockReturnValue(new Promise(() => {}));
    renderIndex();
    expect(await screen.findByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByText("General")).toBeNull();
  });

  it("draws the GM's rows before the owner question has been answered", async () => {
    asGm();
    api.fetchCampaign.mockReturnValue(new Promise(() => {}));
    renderIndex();

    expect(await screen.findByText("General")).toBeInTheDocument();
    expect(screen.queryByText("Ownership")).toBeNull();
    expect(screen.queryByText("Loading…")).toBeNull();
  });

  it("offers Try again when the campaign will not load", async () => {
    asGm();
    api.fetchCampaign.mockRejectedValue(broke());
    renderIndex();

    const banner = (await screen.findByText("Wayside Table couldn’t load this campaign")).closest(".banner");
    expect(banner).toHaveTextContent("Nothing changed.");
    expect(within(banner).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

it("offers Try again when the reader's role could not be read (#1722)", async () => {
  api.fetchCampaigns.mockReset();
  api.fetchCampaigns.mockRejectedValueOnce(broke()).mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  renderIndex();
  expect(await screen.findByText("Wayside Table couldn’t load this campaign")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("General")).toBeInTheDocument();
});

describe("Settings · the way back out (IS-310)", () => {
  const ready = { campaign: CAMPAIGN_ROW, gm: true, owner: true, ownerKnown: true, gmKnown: true, failed: false, reload: () => {} };

  const renderSection = (access = ready) =>
    render(
      <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/general`]}>
        <SettingsSection campaignId={CAMPAIGN} section={settingsSection("general")} access={access} lead="A lead.">
          <p>The form</p>
        </SettingsSection>
      </MemoryRouter>,
    );

  it("carries a way back to the index, for a screen with no Contents on it", () => {
    renderSection();
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/settings`,
    );
    expect(screen.getByRole("heading", { name: "General", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("The form")).toBeInTheDocument();
  });

  it("stops a player at the door rather than drawing an empty form", () => {
    renderSection({ ...ready, gm: false, owner: false });
    expect(screen.getByText("Only the GM can open this section.")).toBeInTheDocument();
    expect(screen.queryByText("The form")).toBeNull();
  });

  it("stops a GM who is not the owner at the owner's section", () => {
    render(
      <MemoryRouter>
        <SettingsSection
          campaignId={CAMPAIGN}
          section={settingsSection("ownership")}
          access={{ ...ready, owner: false }}
          lead="A lead."
        >
          <p>The form</p>
        </SettingsSection>
      </MemoryRouter>,
    );
    expect(screen.getByText("This one is the owner’s to decide.")).toBeInTheDocument();
    expect(screen.queryByText("The form")).toBeNull();
  });

  it("opens the section that is either's to the owner who is not a GM, and to the GM who is not the owner", () => {
    const archive = (access) =>
      render(
        <MemoryRouter>
          <SettingsSection campaignId={CAMPAIGN} section={settingsSection("archive")} access={access} lead="A lead.">
            <p>The form</p>
          </SettingsSection>
        </MemoryRouter>,
      );
    const { unmount } = archive({ ...ready, gm: false });
    expect(screen.getByText("The form")).toBeInTheDocument();
    unmount();
    archive({ ...ready, owner: false });
    expect(screen.getByText("The form")).toBeInTheDocument();
  });

  it("opens it the moment one answer says yes, and stops a player only once both say no", () => {
    const archive = (access) =>
      render(
        <MemoryRouter>
          <SettingsSection campaignId={CAMPAIGN} section={settingsSection("archive")} access={access} lead="A lead.">
            <p>The form</p>
          </SettingsSection>
        </MemoryRouter>,
      );
    const { unmount } = archive({ ...ready, gm: false, owner: false, ownerKnown: false });
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    unmount();
    archive({ ...ready, gm: false, owner: false });
    expect(screen.getByText("Only the GM can open this section.")).toBeInTheDocument();
    expect(screen.queryByText("The form")).toBeNull();
  });

  it("waits rather than guessing while the answer that governs it is still out", () => {
    renderSection({ ...ready, gmKnown: false });
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByText("Only the GM can open this section.")).toBeNull();
  });
});

describe("Settings · the Contents opens into it (IS-310)", () => {
  // Dana owns the campaign she runs; `owner` is the list row's `is_owner` (D93).
  const contents = (pathname, section, role = "gm", owner = role === "gm") =>
    campaignContents({
      campaign: { name: "The Amberwake Accord", my_role: role, is_owner: owner },
      campaignId: CAMPAIGN,
      pathname,
      section,
    });

  it("is one entry for the GM who owns it, with the sections under it while you are in one", () => {
    const { groups } = contents(`/campaigns/${CAMPAIGN}/settings/invites`, "invites");
    const entry = groups.flatMap((g) => g.items).find((i) => i.id === "settings");

    expect(entry).toMatchObject({ label: "Settings", href: `/campaigns/${CAMPAIGN}/settings`, current: true });
    // The built sections only. What is left on the old campaign page is not
    // the GM's to reach through Settings: it is the quest log and the loot
    // ledger, which players read, so its door is a Contents entry of its own.
    expect(entry.sub.map((s) => s.label)).toEqual([
      "General",
      "Invites & joining",
      "Ownership",
      "Discord",
      "Recording, retention & AI",
      "Wiki",
      "Files",
      "Calendar",
      "Content packs",
      "Foundry",
      "Archive, export & delete",
    ]);
    expect(entry.sub.find((s) => s.id === "invites")).toMatchObject({
      href: `/campaigns/${CAMPAIGN}/settings/invites`,
      current: true,
    });
    expect(entry.sub.filter((s) => s.current)).toHaveLength(1);
  });

  it("is not in a player's Contents at all (D45)", () => {
    const { groups } = contents(`/campaigns/${CAMPAIGN}`, undefined, "player");
    expect(groups.flatMap((g) => g.items).find((i) => i.id === "settings")).toBeUndefined();
  });

  // D93: the owner may hold the Player role (#644), and the index already
  // admits them. The Contents lists what the index would: theirs and no more.
  it("is in an owner's Contents though they only play, with only the owner's sections", () => {
    const { groups } = contents(`/campaigns/${CAMPAIGN}/settings`, undefined, "player", true);
    const entry = groups.flatMap((g) => g.items).find((i) => i.id === "settings");
    expect(entry.sub.map((s) => s.label)).toEqual([
      "Ownership",
      "Recording, retention & AI",
      "Archive, export & delete",
    ]);
  });

  it("leaves Ownership out of a GM's sub-list when they do not own the campaign", () => {
    const { groups } = contents(`/campaigns/${CAMPAIGN}/settings`, undefined, "gm", false);
    const entry = groups.flatMap((g) => g.items).find((i) => i.id === "settings");
    expect(entry.sub.map((s) => s.id)).not.toContain("ownership");
    expect(entry.sub.map((s) => s.id)).toContain("archive");
  });

  it("says where you are in the crumb, section and all", () => {
    const { defs } = contents(`/campaigns/${CAMPAIGN}/settings/ownership`, "ownership");
    const bar = barFor({
      pathname: `/campaigns/${CAMPAIGN}/settings/ownership`,
      campaign: { name: "The Amberwake Accord" },
      campaignId: CAMPAIGN,
      defs,
    });
    expect(bar.crumb.map((c) => c.label)).toEqual([
      "The Amberwake Accord",
      "Settings",
      "Ownership",
    ]);
    expect(bar.crumb[1].href).toBe(`/campaigns/${CAMPAIGN}/settings`);
    // The phone's bar carries the section, not the word "Settings".
    expect(bar.title).toBe("Ownership");
  });

  it("says just Settings on the index itself", () => {
    const { defs } = contents(`/campaigns/${CAMPAIGN}/settings`, undefined);
    const bar = barFor({
      pathname: `/campaigns/${CAMPAIGN}/settings`,
      campaign: { name: "The Amberwake Accord" },
      campaignId: CAMPAIGN,
      defs,
    });
    expect(bar.crumb.map((c) => c.label)).toEqual(["The Amberwake Accord", "Settings"]);
  });
});

describe("Settings · its addresses", () => {
  const paths = (list, prefix = "") =>
    list.flatMap((r) => {
      const here = r.path ? `${prefix}/${r.path}`.replace(/\/+/g, "/") : prefix;
      return [here, ...paths(r.children ?? [], here)];
    });

  it("gives the index and every built section one of its own (IS-310)", () => {
    const all = paths(routes);
    expect(all).toContain("/campaigns/:id/settings");
    expect(all).toContain("/campaigns/:id/settings/general");
    expect(all).toContain("/campaigns/:id/settings/invites");
    expect(all).toContain("/campaigns/:id/settings/ownership");
    expect(all).toContain("/campaigns/:id/settings/discord");
    expect(all).toContain("/campaigns/:id/settings/recording");
    expect(all).toContain("/campaigns/:id/settings/packs");
    expect(all).toContain("/campaigns/:id/settings/archive");
    // Wiki: lane 8 PR P3, on PR 2a's server.
    expect(all).toContain("/campaigns/:id/settings/wiki");
    // Foundry: #5, the module and a pairing code.
    expect(all).toContain("/campaigns/:id/settings/foundry");
  });
});
