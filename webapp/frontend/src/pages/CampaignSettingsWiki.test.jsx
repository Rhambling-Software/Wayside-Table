/**
 * Settings → Wiki (CAMP-14, lane 8 PR P3), with the server stubbed: who may
 * edit, what a new page starts with, and the reputation levels — each saved
 * on its own, and each sending only its own part.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsWiki from "./CampaignSettingsWiki.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchWikiSettings: vi.fn(),
  fetchWikiTemplates: vi.fn(),
  updateWikiSettings: vi.fn(),
  setWikiTemplate: vi.fn(),
  resetWikiTemplate: vi.fn(),
}));
vi.mock("../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const LEVELS = ["Revered", "Admired", "Liked", "Ignored", "Disliked", "Hated", "Hunted"];
const SETTINGS = {
  edit_mode: "own_pages",
  media_add_mode: "editors",
  reputation_levels: LEVELS.map((name, i) => ({ id: null, position: i + 1, name })),
  reputation_levels_are_default: true,
  viewer_may_create: "edit",
};

function renderPage({ role = "gm", settings = SETTINGS } = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: role }]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", name: "The Amberwake Accord", is_owner: role === "gm" });
  api.fetchWikiSettings.mockResolvedValue(settings);
  api.fetchWikiTemplates.mockResolvedValue([
    { entry_type: "npc", text: "## Appearance\n\n## Wants\n\n:::gm\n## Secrets\n\n:::", is_default: true },
    { entry_type: "settlement", text: "## Who lives there", is_default: false },
  ]);
  render(
    <MemoryRouter initialEntries={["/campaigns/c1/settings/wiki"]}>
      <Routes>
        <Route path="/campaigns/:id/settings/wiki" element={<CampaignSettingsWiki />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("Settings → Wiki", () => {
  it("offers the four answers, each saying what it means for a player, and saves the one chosen", async () => {
    api.updateWikiSettings.mockResolvedValue({ ...SETTINGS, edit_mode: "suggest" });
    renderPage();
    const group = await screen.findByRole("group", { name: "Who may edit" });
    expect(within(group).getByRole("radio", { name: /Players write their own pages/ })).toBeChecked();
    expect(within(group).getAllByRole("radio")).toHaveLength(4);

    await userEvent.click(within(group).getByRole("radio", { name: /Players suggest/ }));
    await userEvent.click(screen.getAllByRole("button", { name: "Save setting" })[0]);
    await waitFor(() => expect(api.updateWikiSettings).toHaveBeenCalledWith("c1", { edit_mode: "suggest" }));
  });

  it("sets who can add pictures and files, and sends only that", async () => {
    api.updateWikiSettings.mockResolvedValue({ ...SETTINGS, media_add_mode: "gm_only" });
    renderPage();
    const group = await screen.findByRole("group", { name: "Who can add pictures and files" });
    expect(within(group).getByRole("radio", { name: /Everyone who can edit/ })).toBeChecked();
    expect(within(group).getAllByRole("radio")).toHaveLength(2);
    const section = group.closest("section");
    expect(within(section).getByRole("button", { name: "Save setting" })).toBeDisabled();

    await userEvent.click(within(group).getByRole("radio", { name: /GMs only/ }));
    await userEvent.click(within(section).getByRole("button", { name: "Save setting" }));
    await waitFor(() => expect(api.updateWikiSettings).toHaveBeenCalledWith("c1", { media_add_mode: "gm_only" }));
    expect(await within(section).findByText("Saved.")).toBeInTheDocument();
    expect(within(group).getByRole("radio", { name: /GMs only/ })).toBeChecked();
  });

  it("shows a campaign that already limits pictures to the GMs as saved", async () => {
    renderPage({ settings: { ...SETTINGS, media_add_mode: "gm_only" } });
    const group = await screen.findByRole("group", { name: "Who can add pictures and files" });
    expect(within(group).getByRole("radio", { name: /GMs only/ })).toBeChecked();
  });

  it("changes what a new page of one kind starts with, and nothing else", async () => {
    api.setWikiTemplate.mockResolvedValue({ entry_type: "npc", text: "## Appearance", is_default: false });
    renderPage();
    const box = await screen.findByRole("textbox", { name: "A new NPC starts with" });
    expect(box).toHaveValue("## Appearance\n\n## Wants\n\n:::gm\n## Secrets\n\n:::");
    fireEvent.change(box, { target: { value: "## Appearance" } });
    const section = box.closest("section");
    await userEvent.click(within(section).getByRole("button", { name: "Save template" }));
    await waitFor(() => expect(api.setWikiTemplate).toHaveBeenCalledWith("c1", "npc", "## Appearance"));
    expect(api.updateWikiSettings).not.toHaveBeenCalled();
  });

  it("goes back to Wayside Table's own for a kind the campaign changed", async () => {
    api.resetWikiTemplate.mockResolvedValue({ entry_type: "settlement", text: "## Who lives there\n\n## Trade", is_default: true });
    renderPage();
    await screen.findByRole("textbox", { name: "A new NPC starts with" });
    await userEvent.click(screen.getByRole("button", { name: "Settlement" }));
    await userEvent.click(screen.getByRole("button", { name: "Reset to Wayside Table’s template" }));
    await waitFor(() => expect(api.resetWikiTemplate).toHaveBeenCalledWith("c1", "settlement"));
    expect(await screen.findByRole("textbox", { name: "A new Settlement starts with" })).toHaveValue(
      "## Who lives there\n\n## Trade",
    );
  });

  it("renames, reorders and removes reputation levels, best first", async () => {
    api.updateWikiSettings.mockResolvedValue(SETTINGS);
    renderPage();
    const first = await screen.findByRole("textbox", { name: "Level 1" });
    fireEvent.change(first, { target: { value: "Beloved" } });
    await userEvent.click(screen.getByRole("button", { name: "Move Hunted up" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove Ignored" }));
    const section = first.closest("section");
    await userEvent.click(within(section).getByRole("button", { name: "Save levels" }));
    await waitFor(() => expect(api.updateWikiSettings).toHaveBeenCalledTimes(1));
    expect(api.updateWikiSettings.mock.calls[0][1].reputation_levels.map((l) => l.name)).toEqual([
      "Beloved",
      "Admired",
      "Liked",
      "Disliked",
      "Hunted",
      "Hated",
    ]);
  });

  it("keeps the keyboard on the level that moved, or next to the one that went (#1686)", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole("textbox", { name: "Level 1" });
    const button = (name) => screen.getByRole("button", { name });
    const [top, second, third] = LEVELS;

    await user.click(button(`Move ${third} up`));
    await waitFor(() => expect(button(`Move ${third} up`)).toHaveFocus());
    // At the top the arrow just pressed is off, so the other one takes it.
    await user.click(button(`Move ${third} up`));
    await waitFor(() => expect(button(`Move ${third} down`)).toHaveFocus());

    await user.click(button(`Remove ${third}`));
    await waitFor(() => expect(button(`Remove ${top}`)).toHaveFocus());
    expect(button(`Remove ${second}`)).toBeInTheDocument();
  });

  it("says why another kind can’t be picked yet, and won’t switch (#1686)", async () => {
    const user = userEvent.setup();
    renderPage();
    const box = await screen.findByRole("textbox", { name: "A new NPC starts with" });
    fireEvent.change(box, { target: { value: "## Mine" } });
    const other = screen.getByRole("button", { name: "Settlement" });
    expect(other).toHaveAccessibleDescription("Save or cancel this one before you pick another kind.");
    await user.click(other);
    expect(box).toHaveValue("## Mine");
    expect(screen.getByRole("textbox", { name: "A new NPC starts with" })).toBeInTheDocument();
  });

  it("stops a player at the door", async () => {
    renderPage({ role: "player" });
    expect(await screen.findByText(/Only the GM can open this section/)).toBeInTheDocument();
    expect(api.fetchWikiSettings).not.toHaveBeenCalled();
  });
});

describe("an answer that lands late (#1681, #1682)", () => {
  it("doesn’t put one kind’s template in another kind’s box", async () => {
    let finish;
    api.resetWikiTemplate.mockImplementation(
      (_campaign, kind) =>
        new Promise((resolve) => {
          finish = () => resolve({ entry_type: kind, text: "RESET TEXT", is_default: true });
        }),
    );
    const user = userEvent.setup();
    renderPage();

    await screen.findByRole("textbox", { name: "A new NPC starts with" });
    await user.click(screen.getByRole("button", { name: "Settlement" }));
    await user.click(screen.getByRole("button", { name: "Reset to Wayside Table’s template" }));
    await waitFor(() => expect(finish).toBeTruthy());
    await user.click(screen.getByRole("button", { name: "NPC" }));
    await act(async () => finish());

    expect(screen.getByRole("textbox", { name: "A new NPC starts with" }).value).toMatch(/Appearance/);
  });

  it("keeps a level renamed during a save, under the id it was just given", async () => {
    let finish;
    api.updateWikiSettings.mockImplementation(
      (_campaign, body) =>
        new Promise((resolve) => {
          finish = () =>
            resolve({
              ...SETTINGS,
              reputation_levels: body.reputation_levels.map((level, i) => ({
                id: `stored-${i + 1}`,
                position: i,
                name: level.name,
              })),
            });
        }),
    );
    const user = userEvent.setup();
    renderPage();

    const box = await screen.findByRole("textbox", { name: "Level 1" });
    const section = box.closest("section");
    fireEvent.change(box, { target: { value: "Sworn enemy" } });
    await user.click(within(section).getByRole("button", { name: "Save levels" }));
    await waitFor(() => expect(finish).toBeTruthy());
    fireEvent.change(screen.getByRole("textbox", { name: "Level 1" }), { target: { value: "Sworn foe" } });
    await act(async () => finish());

    expect(screen.getByRole("textbox", { name: "Level 1" })).toHaveValue("Sworn foe");
    await user.click(within(section).getByRole("button", { name: "Save levels" }));
    const second = api.updateWikiSettings.mock.calls.at(-1)[1].reputation_levels;
    expect(second[0]).toMatchObject({ id: "stored-1", name: "Sworn foe" });
  });
});
