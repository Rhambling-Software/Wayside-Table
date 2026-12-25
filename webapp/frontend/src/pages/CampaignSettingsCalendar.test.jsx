/**
 * Settings → Calendar (#126), with the server stubbed: starting from a
 * preset, copying or loading, editing, and the check before a save.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsCalendar, { readCalendarFile } from "./CampaignSettingsCalendar.jsx";
import { HARPTOS, TENDAYS } from "../calendar/testCalendars.js";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchCalendar: vi.fn(),
  fetchCalendarPresets: vi.fn(),
  saveCalendar: vi.fn(),
  checkCalendar: vi.fn(),
  removeCalendar: vi.fn(),
  copyCalendarFrom: vi.fn(),
  fetchCalendarFile: vi.fn(),
  loadCalendarFile: vi.fn(),
}));
vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaign: api.fetchCampaign,
  fetchCampaigns: api.fetchCampaigns,
}));
vi.mock("../api/worldCalendar.js", () => ({
  fetchCalendar: api.fetchCalendar,
  fetchCalendarPresets: api.fetchCalendarPresets,
  saveCalendar: api.saveCalendar,
  checkCalendar: api.checkCalendar,
  removeCalendar: api.removeCalendar,
  copyCalendarFrom: api.copyCalendarFrom,
  fetchCalendarFile: api.fetchCalendarFile,
  loadCalendarFile: api.loadCalendarFile,
}));

const PRESETS = [
  { key: "twelve_thirty", name: "Twelve months of thirty days", description: "The common fantasy shape.", definition: TENDAYS },
  { key: "twelve_thirty_festivals", name: "Twelve months and festival days", description: "With a leap day.", definition: HARPTOS },
  { key: "gregorian", name: "The real-world calendar", description: "For modern games.", definition: HARPTOS },
  { key: "blank", name: "Start from blank", description: "One month.", definition: TENDAYS },
];
const SAVED = { definition: HARPTOS, revision: 3, source: "custom", today: null };

function renderPage({ role = "gm", calendar = null } = {}) {
  api.fetchCampaigns.mockResolvedValue([
    { id: "c1", my_role: role, name: "This one" },
    { id: "c2", my_role: "gm", name: "The other campaign" },
    { id: "c3", my_role: "player", name: "Not mine to run" },
  ]);
  api.fetchCampaign.mockResolvedValue({ id: "c1", name: "This one", is_owner: true });
  api.fetchCalendar.mockResolvedValue(calendar);
  api.fetchCalendarPresets.mockResolvedValue(PRESETS);
  render(
    <MemoryRouter initialEntries={["/campaigns/c1/settings/calendar"]}>
      <Routes>
        <Route path="/campaigns/:id/settings/calendar" element={<CampaignSettingsCalendar />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("Settings → Calendar, with no calendar", () => {
  it("says your campaigns didn't load, not that you run none (#1687)", async () => {
    renderPage();
    api.fetchCampaigns.mockRejectedValue(new Error("lost"));
    expect(await screen.findByText("Wayside Table couldn’t load your campaigns.")).toBeInTheDocument();
    expect(screen.queryByText("You run no other campaign.")).toBeNull();
  });

  it("says your campaigns are loading until they have", async () => {
    renderPage();
    api.fetchCampaigns.mockReturnValue(new Promise(() => {}));
    expect(await screen.findByText("Loading your campaigns…")).toBeInTheDocument();
    expect(screen.queryByText("You run no other campaign.")).toBeNull();
  });

  it("offers the four presets, copying from a campaign you run, and a file", async () => {
    renderPage();
    const group = await screen.findByRole("group", { name: "Choose one to begin with" });
    expect(within(group).getAllByRole("radio")).toHaveLength(4);
    const copy = screen.getByRole("combobox", { name: "Campaign" });
    expect(within(copy).getAllByRole("option").map((o) => o.textContent)).toEqual(["Choose a campaign", "The other campaign"]);
    expect(screen.getByLabelText("A calendar file")).toBeInTheDocument();
  });

  it("opens a chosen preset in the editor and saves nothing until 'Use this calendar'", async () => {
    api.saveCalendar.mockResolvedValue({ ...SAVED, revision: 1, source: "twelve_thirty_festivals" });
    renderPage();
    await userEvent.click(await screen.findByRole("radio", { name: /Twelve months and festival days/ }));
    await userEvent.click(screen.getByRole("button", { name: "Preview the calendar" }));
    expect(await screen.findByRole("textbox", { name: "Name of month 1" })).toHaveValue("Hammer");
    expect(api.saveCalendar).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Use this calendar" }));
    await waitFor(() => expect(api.saveCalendar).toHaveBeenCalledTimes(1));
    const [id, body] = api.saveCalendar.mock.calls[0];
    expect(id).toBe("c1");
    expect(body.source).toBe("twelve_thirty_festivals");
    expect(body.definition.months.map((m) => m.name)).toEqual(["Hammer", "Midwinter", "Alturiak", "Leap Day"]);
    expect(api.checkCalendar).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Remove the calendar" })).toBeInTheDocument();
  });

  it("copies another campaign's calendar", async () => {
    api.copyCalendarFrom.mockResolvedValue({ ...SAVED, source: "copied" });
    renderPage();
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Campaign" }), "c2");
    await userEvent.click(screen.getByRole("button", { name: "Copy its calendar" }));
    await waitFor(() => expect(api.copyCalendarFrom).toHaveBeenCalledWith("c1", "c2"));
    expect(await screen.findByRole("textbox", { name: "Name of month 1" })).toHaveValue("Hammer");
  });

  it("reads a calendar file, and refuses anything else", () => {
    expect(readCalendarFile("nope").error).toMatch(/isn’t a Wayside Table calendar/);
    expect(readCalendarFile(JSON.stringify({ format: "other", definition: {} })).error).toBeTruthy();
    const doc = { format: "questboard-calendar", version: 1, definition: HARPTOS };
    expect(readCalendarFile(JSON.stringify(doc)).document.definition.name).toBe("Test Harptos");
  });

  it("shows a loaded file in the editor before it replaces anything", async () => {
    api.loadCalendarFile.mockResolvedValue({ ...SAVED, source: "file" });
    renderPage();
    const doc = { format: "questboard-calendar", version: 1, definition: HARPTOS };
    const file = new File([JSON.stringify(doc)], "harptos.json", { type: "application/json" });
    file.text = () => Promise.resolve(JSON.stringify(doc));
    fireEvent.change(await screen.findByLabelText("A calendar file"), { target: { files: [file] } });
    expect(await screen.findByRole("textbox", { name: "Name of month 1" })).toHaveValue("Hammer");
    expect(api.loadCalendarFile).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Use this calendar" }));
    await waitFor(() => expect(api.loadCalendarFile).toHaveBeenCalledTimes(1));
    expect(api.loadCalendarFile.mock.calls[0][1].format).toBe("questboard-calendar");
  });
});

describe("Settings → Calendar, with a calendar", () => {
  it("checks before it saves, then saves a rename against the revision", async () => {
    api.checkCalendar.mockResolvedValue({ can_save: true, invalid: [], moved: 0, in_use: 2 });
    api.saveCalendar.mockResolvedValue({ ...SAVED, revision: 4 });
    renderPage({ calendar: SAVED });
    const name = await screen.findByRole("textbox", { name: "Name of month 1" });
    fireEvent.change(name, { target: { value: "Deepwinter" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.saveCalendar).toHaveBeenCalledTimes(1));
    expect(api.checkCalendar).toHaveBeenCalledTimes(1);
    expect(api.checkCalendar.mock.invocationCallOrder[0]).toBeLessThan(api.saveCalendar.mock.invocationCallOrder[0]);
    const body = api.saveCalendar.mock.calls[0][1];
    expect(body.expectedRevision).toBe(3);
    expect(body.source).toBe("custom");
    expect(body.definition.months[0]).toMatchObject({ id: "hammer", name: "Deepwinter" });
  });

  it("shows what would be refused, with the list, and does not save", async () => {
    api.checkCalendar.mockResolvedValue({
      can_save: false,
      moved: 0,
      in_use: 3,
      invalid: [
        { kind: "session", label: "Session 4", date: {}, reason: "Midwinter was removed", session_id: "s4", entry_id: null },
        { kind: "timeline", label: "The siege", date: {}, reason: "Midwinter was removed", session_id: null, entry_id: "e9" },
      ],
    });
    renderPage({ calendar: SAVED });
    await screen.findByRole("textbox", { name: "Name of month 1" });
    await userEvent.click(screen.getByRole("button", { name: "Remove Midwinter" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("This can’t be saved yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Session 4" })).toHaveAttribute("href", "/sessions/s4");
    expect(screen.getByRole("link", { name: "The siege" })).toHaveAttribute("href", "/campaigns/c1/wiki/e9");
    expect(api.saveCalendar).not.toHaveBeenCalled();
  });

  it("says how many dates move and waits for a yes", async () => {
    api.checkCalendar.mockResolvedValue({ can_save: true, invalid: [], moved: 1, in_use: 5 });
    api.saveCalendar.mockResolvedValue({ ...SAVED, revision: 4 });
    renderPage({ calendar: SAVED });
    await screen.findByRole("textbox", { name: "Name of month 1" });
    await userEvent.click(screen.getByRole("button", { name: "Add a festival day" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const dialog = await screen.findByRole("dialog", { name: "Save the calendar?" });
    expect(within(dialog).getByText(/1 date moves in the story’s order/)).toBeInTheDocument();
    expect(api.saveCalendar).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.saveCalendar).toHaveBeenCalledTimes(1));
    const months = api.saveCalendar.mock.calls[0][1].definition.months;
    expect(months[months.length - 1]).toMatchObject({ name: "Festival day", kind: "festival" });
  });

  it("says 3 dates move, in the plural", async () => {
    api.checkCalendar.mockResolvedValue({ can_save: true, invalid: [], moved: 3, in_use: 5 });
    renderPage({ calendar: SAVED });
    await screen.findByRole("textbox", { name: "Name of month 1" });
    await userEvent.click(screen.getByRole("button", { name: "Add a festival day" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/3 dates move in the story’s order/)).toBeInTheDocument();
  });

  it("places a festival day after a month the GM chooses", async () => {
    api.checkCalendar.mockResolvedValue({ can_save: true, invalid: [], moved: 0, in_use: 0 });
    api.saveCalendar.mockResolvedValue({ ...SAVED, revision: 4 });
    renderPage({ calendar: SAVED });
    await screen.findByRole("textbox", { name: "Name of month 1" });
    await userEvent.click(screen.getByRole("button", { name: "Add a festival day" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Festival day comes after" }), "Hammer");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.saveCalendar).toHaveBeenCalled());
    expect(api.saveCalendar.mock.calls[0][1].definition.months.map((m) => m.name)).toEqual([
      "Hammer",
      "Midwinter",
      "Festival day",
      "Alturiak",
      "Leap Day",
    ]);
  });

  it("stops a save with a blank month name and says why", async () => {
    renderPage({ calendar: SAVED });
    const name = await screen.findByRole("textbox", { name: "Name of month 1" });
    fireEvent.change(name, { target: { value: "" } });
    expect(screen.getByText("Every month and day needs a name.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Fix what is marked first.")).toBeInTheDocument();
  });

  it("names the week's days, and sizes the names to the week", async () => {
    renderPage({ calendar: { ...SAVED, definition: TENDAYS } });
    await screen.findByRole("textbox", { name: "Name of month 1" });
    expect(screen.queryByRole("textbox", { name: "Name of day 1 of the week" })).toBeNull();
    await userEvent.click(screen.getByRole("checkbox", { name: "Give the days names" }));
    expect(screen.getAllByRole("textbox", { name: /Name of day \d+ of the week/ })).toHaveLength(10);
  });

  it("shows the preview of the year", async () => {
    renderPage({ calendar: SAVED });
    expect(await screen.findByRole("group", { name: /1/ })).toBeInTheDocument();
    expect(screen.getByText("Hammer", { selector: "caption" })).toBeInTheDocument();
  });

  it("refuses to remove a calendar that dates use, with the reason", async () => {
    api.removeCalendar.mockRejectedValue(Object.assign(new Error("3 sessions are dated in this calendar."), { status: 409 }));
    renderPage({ calendar: SAVED });
    await userEvent.click(await screen.findByRole("button", { name: "Remove the calendar" }));
    const dialog = await screen.findByRole("dialog", { name: "Remove the calendar?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove it" }));
    expect(await within(dialog).findByText("3 sessions are dated in this calendar.")).toBeInTheDocument();
  });

  it("removes a calendar nothing uses, and goes back to the start", async () => {
    api.removeCalendar.mockResolvedValue(null);
    renderPage({ calendar: SAVED });
    await userEvent.click(await screen.findByRole("button", { name: "Remove the calendar" }));
    const dialog = await screen.findByRole("dialog", { name: "Remove the calendar?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove it" }));
    expect(await screen.findByRole("group", { name: "Choose one to begin with" })).toBeInTheDocument();
  });

  it("stops a player at the door", async () => {
    renderPage({ role: "player", calendar: SAVED });
    expect(await screen.findByText(/Only the GM can open this section/)).toBeInTheDocument();
    expect(api.fetchCalendar).not.toHaveBeenCalled();
  });
});
