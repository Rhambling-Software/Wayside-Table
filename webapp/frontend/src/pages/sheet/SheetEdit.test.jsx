/**
 * Editing the sheet (lane 11 PR 10, #737): the inputs, the autosave and what
 * it does when the server disagrees, the GM's locks, who sees a group,
 * versions, the generic sheet's rows and making a sheet. The sheets are the
 * backend's own fixtures (`sheetFixtures.js`), so what is typed is worked out
 * by the real definitions.
 */

import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SheetPage from "./SheetPage.jsx";
import { differences } from "./ConflictPanel.jsx";
import { editorReducer, initialEditor, saveBody } from "./editState.js";
import { liveSheet } from "./live.js";
import { groupSpecs } from "./locks.js";
import { MEMBER, buildSheet } from "./sheetFixtures.js";
import { EntriesEditor } from "./EntriesEditor.jsx";
import { useSheetEditor } from "./useSheetEditor.js";

const api = vi.hoisted(() => ({ fetchLoreEntry: vi.fn(), fetchMembers: vi.fn(), fetchCampaigns: vi.fn() }));
const sheets = vi.hoisted(() => ({
  fetchSheet: vi.fn(),
  fetchSheetDefinition: vi.fn(),
  patchSheet: vi.fn(),
  fetchSheetVersions: vi.fn(),
  restoreSheetVersion: vi.fn(),
  fetchSheetPicker: vi.fn(),
  createSheet: vi.fn(),
}));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-priya" } }) }));

const SHEET_ID = "sheet-ossian-vale-level-6";
const ENTRY = {
  id: "entry-1",
  entry_type: "player_character",
  title: "Ossian Vale",
  can_edit: true,
  sheet: { id: SHEET_ID, entity_kind: "character", system_key: "pf2e", system_short_name: "PF2e", status: "active", can_edit: true },
};
const MEMBERS = [
  { user_id: "u-priya", role: "player", display_name: "Priya Raghunathan", characters: [{ id: "c-1", name: "Ossian Vale", is_active: true, lore_entry_id: "entry-1" }] },
  { user_id: "u-dana", role: "gm", display_name: "Dana Whitlock", characters: [] },
];
const OWNER = {
  role: "owner",
  can_edit: true,
  can_edit_visibility: true,
  can_lock: false,
  can_level: true,
  can_project: false,
  can_reveal: false,
  can_rest: true,
};

function serve({ with: fixture, entry = {}, role = "player" } = {}) {
  api.fetchLoreEntry.mockResolvedValue({ entry: { ...ENTRY, ...entry } });
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: role }]);
  if (fixture) {
    sheets.fetchSheet.mockResolvedValue(fixture.sheet);
    sheets.fetchSheetDefinition.mockResolvedValue({ definition: fixture.definition });
  }
}

function open(url = "/campaigns/campaign-1/wiki/entry-1/sheet") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<SheetPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const ossian = (changes) => buildSheet("pf2e", "ossian-vale-level-6", { changes: { access: OWNER, ...changes } });
const WAIT = { timeout: 3000 };

/** Open the sheet and press Edit. */
async function edit(url) {
  const view = open(url);
  await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
  return view;
}

/** The line that says where the save is; the sheet's other status is the hot half's (#1754). */
const saveLine = () => document.getElementById("cs-save");
const level = () => screen.getByRole("spinbutton", { name: "Level" });
const type = (input, value) => fireEvent.change(input, { target: { value: String(value) } });

/** What the server answers a save with: the sheet a version later. */
const saved = (sheet, more = {}) => ({ ...sheet, version: sheet.version + 1, updated_at: new Date().toISOString(), ...more });

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  sheets.patchSheet.mockImplementation(async (_c, _s, body) => saved(ossian().sheet, { data: { ...ossian().sheet.data, ...body.data } }));
});

/* ── Who sees the page (#1121) ───────────────────────────────────────────── */

describe("the way to who sees the page", () => {
  it("is a link to the page editor for a GM editing the sheet", async () => {
    serve({ with: ossian(), role: "gm" });
    await edit();
    expect(await screen.findByRole("link", { name: "Who sees this page" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1/edit",
    );
  });

  it("is not there for a GM who is only reading", async () => {
    serve({ with: ossian(), role: "gm" });
    open();
    await screen.findByRole("button", { name: "Edit the sheet" });
    expect(screen.queryByRole("link", { name: "Who sees this page" })).toBeNull();
  });

  it("is not there for a player editing their own sheet", async () => {
    serve({ with: ossian(), role: "player" });
    await edit();
    expect(screen.queryByRole("link", { name: "Who sees this page" })).toBeNull();
  });
});

/* ── Who may edit ─────────────────────────────────────────────────────────── */

describe("who is offered Edit", () => {
  it("offers it to a reader the server says may edit, and says where the sheet stands", async () => {
    serve({ with: ossian() });
    open();
    expect(await screen.findByRole("button", { name: "Edit the sheet" })).toBeInTheDocument();
    // Nothing is said as saved before anything is: the line is there and empty.
    expect(saveLine()).toBeEmptyDOMElement();
  });

  it("offers nothing to a reader who may not, and says whose it is (IS-426)", async () => {
    serve({ with: ossian({ access: MEMBER }) });
    open();
    await screen.findByRole("heading", { name: "Hit Points" });
    expect(screen.queryByRole("button", { name: "Edit the sheet" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "More" }));
    expect(screen.queryByRole("menuitem", { name: "Versions" })).toBeNull();
    expect(screen.queryByText(/^Saved/)).toBeNull();
    expect(screen.queryByText(/You can read what the party sees/)).toBeNull();
  });

  it("draws inputs of the right kind and nothing to save, and Done editing puts the text back", async () => {
    serve({ with: ossian() });
    await edit();
    expect(level()).toHaveValue(6);
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Ossian Vale");
    // A choice from content also takes free text (L8): a text input with suggestions.
    expect(screen.getByRole("textbox", { name: "Class" })).toHaveValue("Rogue");
    // Ranks are pips a person can press.
    expect(screen.getByRole("group", { name: "Fortitude proficiency: Expert" })).toBeInTheDocument();
    // What is worked out stays text: there is no input for armor class.
    const defenses = (await screen.findByRole("heading", { name: "Armor Class" })).closest(".csg");
    expect(within(defenses).getAllByText("Armor Class").find((e) => e.closest(".stat"))).toBeInTheDocument();
    expect(within(defenses).queryByRole("spinbutton", { name: /armor class/i })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Done editing" }));
    expect(await screen.findByRole("button", { name: "Edit the sheet" })).toBeInTheDocument();
    expect(screen.queryByRole("spinbutton", { name: "Level" })).toBeNull();
  });
});

/* ── Autosave ─────────────────────────────────────────────────────────────── */

describe("autosave (D40)", () => {
  it("saves 800 ms after typing stops, on the version the page read, with only what was typed", async () => {
    serve({ with: ossian() });
    await edit();
    type(level(), 7);
    expect(sheets.patchSheet).not.toHaveBeenCalled();
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(1), WAIT);
    expect(sheets.patchSheet).toHaveBeenCalledWith("campaign-1", SHEET_ID, { expected_version: 3, data: { level: 7 } });
    await waitFor(() => expect(saveLine()).toHaveTextContent(/^Saved at \d\d:\d\d/), WAIT);
  });

  it("says Saving… while it is on the way", async () => {
    serve({ with: ossian() });
    let release;
    sheets.patchSheet.mockReturnValue(new Promise((resolve) => (release = resolve)));
    await edit();
    type(level(), 7);
    await waitFor(() => expect(saveLine()).toHaveTextContent("Saving…"), WAIT);
    release(saved(ossian().sheet));
    await waitFor(() => expect(saveLine()).toHaveTextContent(/^Saved/));
  });

  it("works a derived value out as it is typed, then takes the server's (armor class rises with the level)", async () => {
    serve({ with: ossian() });
    await edit();
    const defenses = (await screen.findByRole("heading", { name: "Armor Class" })).closest(".csg");
    const ac = () => within(defenses).getAllByText("Armor Class").find((e) => e.closest(".stat")).closest(".stat");
    expect(ac()).toHaveTextContent("23");
    type(level(), 7);
    // Before any save: the JS evaluator's answer, and the header agrees with it.
    expect(ac()).toHaveTextContent("24");
    expect(ac()).toHaveTextContent("Prof 9");
    expect(screen.getByText(/Level 7,/)).toBeInTheDocument();
    // Then the server's own `values` replace it.
    sheets.patchSheet.mockResolvedValue(saved(ossian().sheet));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalled(), WAIT);
    await waitFor(() => expect(ac()).toHaveTextContent("23"), WAIT);
  });

  it("keeps the draft when a save does not land, on this device, and Try again sends it", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValueOnce(new Error("Failed to fetch"));
    await edit();
    type(level(), 7);
    const alert = await screen.findByRole("alert", undefined, WAIT);
    expect(alert).toHaveTextContent("Not saved. Your changes are still here, and on this device.");
    expect(level()).toHaveValue(7);
    expect(JSON.parse(window.localStorage.getItem(`qb:sheet-draft:${SHEET_ID}`))).toMatchObject({ base: 3, draft: { data: { level: 7 } } });
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(2));
    expect(sheets.patchSheet.mock.calls[1][2]).toEqual({ expected_version: 3, data: { level: 7 } });
    await waitFor(() => expect(saveLine()).toHaveTextContent(/^Saved/));
    expect(window.localStorage.getItem(`qb:sheet-draft:${SHEET_ID}`)).toBeNull();
  });

  it("puts a draft this device kept back on the sheet after a reload", async () => {
    window.localStorage.setItem(
      `qb:sheet-draft:${SHEET_ID}`,
      JSON.stringify({ base: 3, draft: { data: { level: 9 }, visibility: {}, locks: {} } }),
    );
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValue(new Error("Failed to fetch"));
    await edit();
    expect(level()).toHaveValue(9);
  });

  it("does not send again a draft the server already holds: a save that landed after the page was left", async () => {
    // Left while the save was on its way: the server kept level 6 as version 3,
    // and this device kept the draft, on version 2.
    window.localStorage.setItem(
      `qb:sheet-draft:${SHEET_ID}`,
      JSON.stringify({ base: 2, draft: { data: { level: 6 }, visibility: {}, locks: {} } }),
    );
    serve({ with: ossian() });
    await edit();
    expect(level()).toHaveValue(6);
    await new Promise((r) => setTimeout(r, 1000));
    // Nothing is sent on the old version, so nobody is told "someone else changed this sheet".
    expect(sheets.patchSheet).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(`qb:sheet-draft:${SHEET_ID}`)).toBeNull();
  });

  it("shows a refused value at its field, from the 422's path", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValue(
      Object.assign(new Error("Level is at most 20"), { status: 422, body: { errors: [{ path: "level", message: "is at most 20" }] } }),
    );
    await edit();
    type(level(), 15);
    const message = await screen.findByText("Is at most 20.", undefined, WAIT);
    expect(level()).toBeInvalid();
    // The message is tied to the input, so it is read when focus lands.
    expect(level().getAttribute("aria-describedby")).toContain(message.closest("p").id);
    // Not tried again by itself: the same number would be refused again.
    await new Promise((r) => setTimeout(r, 1000));
    expect(sheets.patchSheet).toHaveBeenCalledTimes(1);
  });

  it("never keeps the first digits of a number that turns out too big (#1753)", async () => {
    serve({ with: ossian() });
    await edit();
    type(level(), 2);
    type(level(), 25);
    expect(level()).toHaveValue(25);
    expect(screen.getByText("Is at most 20.")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1200));
    expect(sheets.patchSheet).not.toHaveBeenCalled();
  });

  it("says why a save was refused when no field has it (#1753)", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValue(Object.assign(new Error("You can't edit this sheet."), { status: 403 }));
    await edit();
    type(level(), 7);
    expect(await screen.findByText("You can't edit this sheet.", undefined, WAIT)).toBeInTheDocument();
  });

  it("says a number is out of the definition's range before it is saved, and does not send it", async () => {
    serve({ with: ossian() });
    await edit();
    expect(level()).toHaveAttribute("min", "1");
    expect(level()).toHaveAttribute("max", "20");
    type(level(), 25);
    const message = screen.getByText("Is at most 20.");
    expect(level().getAttribute("aria-describedby")).toContain(message.closest("p").id);
    type(level(), 0);
    expect(screen.getByText("Is at least 1.")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1200));
    expect(sheets.patchSheet).not.toHaveBeenCalled();
    type(level(), 8);
    expect(screen.queryByText(/^Is at (most|least)/)).toBeNull();
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalled(), WAIT);
  });
});

/* ── Changed elsewhere ────────────────────────────────────────────────────── */

describe("another sheet opened while a save is on its way (#1745)", () => {
  it("leaves the open sheet alone, and saves to the open one", async () => {
    const a = ossian().sheet;
    const b = { ...a, id: "sheet-b", data: { ...a.data, level: 2 }, values: { ...a.values, level: 2 } };
    let answer;
    sheets.patchSheet.mockImplementationOnce((_c, _s, body) => new Promise((resolve) => {
      answer = () => resolve(saved(a, { data: { ...a.data, ...body.data } }));
    }));
    const { definition } = ossian();
    const of = (sheet) => ({ sheet, definition });
    const results = { a: of(a), b: of(b) };
    const { result, rerender } = renderHook(({ on }) => useSheetEditor({ campaignId: "campaign-1", entryId: on, result: results[on] }), {
      initialProps: { on: "a" },
      wrapper: ({ children }) => <MemoryRouter>{children}</MemoryRouter>,
    });
    act(() => result.current.edit("level", 9));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(1), WAIT);
    rerender({ on: "b" });
    await act(async () => answer());
    expect(result.current.sheet.id).toBe("sheet-b");
    expect(result.current.sheet.data.level).toBe(2);
    act(() => result.current.edit("level", 3));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(2), WAIT);
    expect(sheets.patchSheet.mock.calls[1][1]).toBe("sheet-b");
  });
});

describe("a refused row", () => {
  it("saves by itself once it is put right (#1746)", async () => {
    const loaded = ossian();
    const row = loaded.sheet.entries[0];
    sheets.patchSheet.mockRejectedValueOnce(
      Object.assign(new Error("Some of that doesn't fit the sheet."), { status: 422, body: { errors: [{ path: "entries.update[0].fields.qty", message: "is a number" }] } }),
    );
    const { result } = renderHook(() => useSheetEditor({ campaignId: "campaign-1", entryId: "entry-1", result: loaded }), {
      wrapper: ({ children }) => <MemoryRouter>{children}</MemoryRouter>,
    });
    act(() => result.current.editEntry(row.id, "qty", 999));
    await waitFor(() => expect(result.current.state.save).toBe("failed"), WAIT);
    act(() => result.current.editEntry(row.id, "qty", 7));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(2), WAIT);
    expect(sheets.patchSheet.mock.calls[1][2].entries.update).toEqual([{ id: row.id, fields: { qty: 7 } }]);
  });
});

describe("a refused row's own words (#1753)", () => {
  it("are said beside the row, by its column's name", async () => {
    const loaded = ossian();
    const row = loaded.sheet.entries[0];
    sheets.patchSheet.mockRejectedValue(
      Object.assign(new Error("Some of that doesn't fit the sheet."), { status: 422, body: { errors: [{ path: "entries.update[0].fields.qty", message: "is a number" }] } }),
    );
    const { result } = renderHook(() => useSheetEditor({ campaignId: "campaign-1", entryId: "entry-1", result: loaded }), {
      wrapper: ({ children }) => <MemoryRouter>{children}</MemoryRouter>,
    });
    act(() => result.current.editEntry(row.id, "qty", 999));
    await waitFor(() => expect(result.current.state.save).toBe("failed"), WAIT);
    expect(result.current.state.problems).toEqual([{ path: `entries.${row.id}.qty`, message: "is a number" }]);

    const definition = { entries: { item: { row: { qty: { type: "int", label: "How many" } } } }, fields: { inventory: {} } };
    const model = { definition, spec: () => ({ label: "Inventory" }), entriesOf: () => [{ id: "r-1", kind: "item", name: "Rope", fields: { qty: 1 } }] };
    render(<EntriesEditor model={model} path="inventory" ed={{ isLocked: () => false, canLock: false, problems: [{ path: "entries.r-1.qty", message: "is a number" }] }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Quantity is a number.");
  });
});

describe("changed elsewhere (409)", () => {
  const theirs = () => {
    const s = ossian().sheet;
    return {
      ...s,
      version: 4,
      data: { ...s.data, level: 8 },
      values: { ...s.values, level: 8 },
      updated_at: new Date().toISOString(),
      updated_by: { id: "u-dana", name: "Dana Whitlock" },
    };
  };
  const conflict = () =>
    Object.assign(new Error("This sheet changed somewhere else since you opened it. Wayside Table didn't save over it."), {
      status: 409,
      body: { detail: "This sheet changed somewhere else since you opened it. Wayside Table didn't save over it.", current: theirs() },
    });

  it("says who, and shows both versions of the field before anything is chosen", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValueOnce(conflict());
    await edit();
    type(level(), 7);
    const alert = await screen.findByRole("alert", undefined, WAIT);
    expect(alert).toHaveTextContent("Dana changed this sheet just now.");
    await userEvent.click(within(alert).getByRole("button", { name: "See what changed" }));
    const panel = screen.getByRole("region", { name: "What changed" });
    const row = within(panel).getByRole("row", { name: /Level/ });
    expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(["7", "8"]);
    expect(within(panel).getByRole("columnheader", { name: "Dana’s" })).toBeInTheDocument();
    // Nothing more was sent while it waits for the choice.
    expect(sheets.patchSheet).toHaveBeenCalledTimes(1);
  });

  it("Keep mine saves what was typed on top of theirs, on their version", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValueOnce(conflict());
    await edit();
    type(level(), 7);
    await userEvent.click(await within(await screen.findByRole("alert", undefined, WAIT)).findByRole("button", { name: "See what changed" }));
    await userEvent.click(screen.getByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(2), WAIT);
    expect(sheets.patchSheet.mock.calls[1][2]).toEqual({ expected_version: 4, data: { level: 7 } });
    expect(screen.queryByRole("region", { name: "What changed" })).toBeNull();
    // The panel had focus and is gone: focus goes to the save line, not the page.
    await waitFor(() => expect(document.getElementById("cs-save")).toHaveFocus());
  });

  it("Use Dana’s lets go of what was typed, and sends nothing", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValueOnce(conflict());
    await edit();
    type(level(), 7);
    await userEvent.click(await within(await screen.findByRole("alert", undefined, WAIT)).findByRole("button", { name: "See what changed" }));
    await userEvent.click(screen.getByRole("button", { name: "Use Dana’s" }));
    await waitFor(() => expect(level()).toHaveValue(8));
    expect(sheets.patchSheet).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(document.getElementById("cs-save")).toHaveFocus());
    expect(window.localStorage.getItem(`qb:sheet-draft:${SHEET_ID}`)).toBeNull();
  });

  it("reads the differences from the draft and the two versions", () => {
    const server = { data: { level: 6, deity: "Desna" } };
    const current = { data: { level: 8, deity: "Desna", background: "Sailor" } };
    const draft = { data: { level: 7 }, visibility: {}, locks: {} };
    // What was typed here, and what was typed there; what neither touched is not a difference.
    expect(differences(server, draft, current)).toEqual([
      { path: "level", mine: 7, theirs: 8 },
      { path: "background", mine: undefined, theirs: "Sailor" },
    ]);
  });
});

/* ── Locks ────────────────────────────────────────────────────────────────── */

describe("the GM's locks (IS-407)", () => {
  it("lets the GM lock a field, and sends the lock", async () => {
    serve({ with: buildSheet("pf2e", "ossian-vale-level-6"), role: "gm" });
    await edit();
    const lock = screen.getByRole("button", { name: "Lock Level" });
    expect(lock).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(lock);
    expect(screen.getByRole("button", { name: "Unlock Level" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalled(), WAIT);
    expect(sheets.patchSheet.mock.calls[0][2]).toEqual({ expected_version: 3, locks: { level: true } });
  });

  it("makes a locked field read-only for the player, with the mark", async () => {
    serve({ with: ossian({ locked_paths: ["level"] }) });
    await edit();
    expect(level()).toHaveAttribute("readonly");
    const row = level().closest(".csf");
    expect(within(row).getByText("locked by the GM")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(Un)?[Ll]ock Level$/ })).toBeNull();
    // Another field of the same sheet is still hers.
    expect(screen.getByRole("textbox", { name: "Name" })).not.toHaveAttribute("readonly");
  });

  it("makes a level the player can't type read-only, and says who sets it (D415)", async () => {
    serve({ with: ossian({ level_held: "level" }) });
    await edit();
    expect(level()).toHaveAttribute("readonly");
    const row = level().closest(".csf");
    expect(within(row).getByText("set by the GM or Level up")).toBeInTheDocument();
    expect(within(row).queryByText("locked by the GM")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Name" })).not.toHaveAttribute("readonly");
  });

  it("shows the GM's own locked field as editable, still marked", async () => {
    serve({ with: buildSheet("pf2e", "ossian-vale-level-6", { changes: { locked_paths: ["level"] } }), role: "gm" });
    await edit();
    expect(level()).not.toHaveAttribute("readonly");
    expect(screen.getByRole("button", { name: "Unlock Level" })).toHaveAttribute("aria-pressed", "true");
  });

  it("saves the rest by itself when one row in the save is locked, and still says what was refused (#1746)", async () => {
    const loaded = ossian();
    const { sheet } = loaded;
    const row = sheet.entries[0];
    const locked = { ...sheet, version: 4, locked_paths: [row.field] };
    // As the server: a save with a locked row in it is refused whole.
    sheets.patchSheet.mockImplementation(async (_c, _s, body) => {
      if (body.entries) throw Object.assign(new Error("Feats are locked by the GM."), { status: 403 });
      return saved(locked, { data: { ...locked.data, ...body.data } });
    });
    sheets.fetchSheet.mockResolvedValue(locked);
    const { result } = renderHook(() => useSheetEditor({ campaignId: "campaign-1", entryId: "entry-1", result: loaded }), {
      wrapper: ({ children }) => <MemoryRouter>{children}</MemoryRouter>,
    });
    act(() => {
      result.current.editEntry(row.id, "notes", "mine");
      result.current.edit("name", "Oss");
    });
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(2), WAIT);
    expect(sheets.patchSheet.mock.calls[1][2]).toEqual({ expected_version: 4, data: { name: "Oss" } });
    await waitFor(() => expect(result.current.state.savedAt).not.toBeNull());
    expect(result.current.dirty).toBe(false);
    expect(result.current.state.refusal).toBe("Feats are locked by the GM.");
  });

  it("says which field is locked when the server refuses, and reads the sheet again so the lock is on it", async () => {
    serve({ with: ossian() });
    sheets.patchSheet.mockRejectedValue(Object.assign(new Error("Level is locked by the GM."), { status: 403 }));
    await edit();
    sheets.fetchSheet.mockResolvedValue(ossian({ locked_paths: ["level"], version: 4 }).sheet);
    type(level(), 7);
    expect(await screen.findByText("Level is locked by the GM.", undefined, WAIT)).toBeInTheDocument();
    // What could not be kept is not kept: the field is the GM's again.
    await waitFor(() => {
      expect(level()).toHaveAttribute("readonly");
      expect(level()).toHaveValue(6);
    });
    // The line warns in words true of it, not "Saved at".
    expect(screen.getAllByRole("alert").map((a) => a.textContent).join(" ")).toContain("Not saved. That part of the sheet is the GM’s to change.");
    expect(screen.queryByText(/^Saved at/)).toBeNull();
  });
});

/* ── Who sees a group ─────────────────────────────────────────────────────── */

describe("who sees a group (IS-407, L5)", () => {
  it("offers the choices, not GMs only on a character, and saves the pick under the group's key", async () => {
    serve({ with: ossian() });
    await edit("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    const pill = await screen.findByRole("button", { name: /^Who can see Notes: / });
    await userEvent.click(pill);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("radio", { name: /^Everyone at the table/ })).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /^The party/ })).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /^Just you and/ })).toBeInTheDocument();
    expect(within(dialog).getByRole("radio", { name: /^Chosen people/ })).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio", { name: /^GMs only/ })).toBeNull();
    await userEvent.click(within(dialog).getByRole("radio", { name: /^The party/ }));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalled(), WAIT);
    const body = sheets.patchSheet.mock.calls[0][2];
    expect(body.expected_version).toBe(3);
    expect(Object.entries(body.visibility)).toEqual([[expect.stringMatching(/^view:notes:\d+$/), { kind: "party" }]]);
  });

  it("shows a refused audience at its group", async () => {
    serve({ with: ossian() });
    // The server names the group by the key it was sent.
    sheets.patchSheet.mockImplementation(async (_c, _s, body) => {
      const key = Object.keys(body.visibility)[0];
      throw Object.assign(new Error("no"), {
        status: 422,
        body: { errors: [{ path: `visibility.${key}`, message: "can't be hidden from the character's player" }] },
      });
    });
    await edit("/campaigns/campaign-1/wiki/entry-1/sheet?page=notes");
    await userEvent.click(await screen.findByRole("button", { name: /^Who can see Notes: / }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("radio", { name: /^The party/ }));
    const group = screen.getByRole("button", { name: /^Who can see Notes: / }).closest(".csg");
    expect(await within(group).findByText("Can't be hidden from the character's player.", undefined, WAIT)).toBeInTheDocument();
  });
});

/* ── Versions ─────────────────────────────────────────────────────────────── */

describe("versions (D69, D74)", () => {
  const stamp = new Date().toISOString();
  const VERSIONS = [
    { id: "v3", number: 3, kind: "save", summary: "XP 340", created_at: stamp, author: { id: "u-dana", name: "Dana Whitlock" } },
    { id: "v2", number: 2, kind: "save", summary: "inventory: added a longsword", created_at: stamp, author: { id: "u-priya", name: "Priya Raghunathan" } },
    { id: "v1", number: 1, kind: "import", summary: null, created_at: "2026-09-14T09:00:00Z", author: null },
  ];

  it("lists them, and puts one back after a confirm, on the version it read", async () => {
    serve({ with: ossian() });
    sheets.fetchSheetVersions.mockResolvedValue(VERSIONS);
    sheets.restoreSheetVersion.mockResolvedValue(saved(ossian().sheet, { version: 5 }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Versions" }));
    const panel = await screen.findByRole("region", { name: /^Versions/ });
    const items = await within(panel).findAllByRole("listitem");
    expect(items[0]).toHaveTextContent(/Dana Whitlock · XP 340/);
    expect(items[1]).toHaveTextContent(/Priya Raghunathan · inventory: added a longsword/);
    expect(items[2]).toHaveTextContent(/imported/);
    // The newest is the sheet as it is; the rest can be put back.
    expect(within(items[0]).queryByRole("button")).toBeNull();
    await userEvent.click(within(items[1]).getByRole("button", { name: /^Put back/ }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("kept as a version");
    expect(sheets.restoreSheetVersion).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Put back" }));
    await waitFor(() => expect(sheets.restoreSheetVersion).toHaveBeenCalledWith("campaign-1", SHEET_ID, "v2", 3));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps the list on screen while it reads again (#1754)", async () => {
    serve({ with: ossian() });
    sheets.fetchSheetVersions.mockResolvedValueOnce(VERSIONS).mockReturnValue(new Promise(() => {}));
    sheets.restoreSheetVersion.mockResolvedValue(saved(ossian().sheet, { version: 5 }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Versions" }));
    const panel = await screen.findByRole("region", { name: /^Versions/ });
    await userEvent.click((await within(panel).findAllByRole("button", { name: /^Put back/ }))[0]);
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Put back" }));
    await waitFor(() => expect(sheets.fetchSheetVersions).toHaveBeenCalledTimes(2));
    expect(within(panel).getAllByRole("listitem")).toHaveLength(3);
  });

  it("moves to the list when it opens, and to the save line when it closes (#1754)", async () => {
    serve({ with: ossian() });
    sheets.fetchSheetVersions.mockResolvedValue(VERSIONS);
    open();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Versions" }));
    const panel = await screen.findByRole("region", { name: /^Versions/ });
    await waitFor(() => expect(panel).toContainElement(document.activeElement));
    expect(document.activeElement).toHaveTextContent(/^Versions/);
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(saveLine()).toHaveFocus());
  });

  it("says what the server said when a version cannot be put back", async () => {
    serve({ with: ossian() });
    sheets.fetchSheetVersions.mockResolvedValue(VERSIONS);
    sheets.restoreSheetVersion.mockRejectedValue(Object.assign(new Error("This sheet changed somewhere else."), { status: 409 }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Versions" }));
    const items = await within(await screen.findByRole("region", { name: /^Versions/ })).findAllByRole("listitem");
    await userEvent.click(within(items[1]).getByRole("button", { name: /^Put back/ }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Put back" }));
    expect(await screen.findByText("This sheet changed somewhere else.")).toBeInTheDocument();
  });

  it("says the versions wouldn’t load, and Try again reads them", async () => {
    serve({ with: ossian() });
    sheets.fetchSheetVersions.mockRejectedValueOnce(new Error("no")).mockResolvedValue(VERSIONS);
    open();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Versions" }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findAllByRole("listitem")).not.toHaveLength(0);
  });
});

/* ── The generic sheet: rows (IS-425) ─────────────────────────────────────── */

describe("the generic sheet's rows", () => {
  const generic = () => buildSheet("generic", "character-rows", { changes: { access: OWNER } });

  it("adds a row, and saves the whole list", async () => {
    serve({ with: generic() });
    await edit();
    const attributes = screen.getByRole("group", { name: "Attributes" });
    expect(within(attributes).getByRole("textbox", { name: "Attribute, row 1" })).toHaveValue("Grit");
    await userEvent.click(within(attributes).getByRole("button", { name: "Add a row: Attributes" }));
    await userEvent.type(within(attributes).getByRole("textbox", { name: "Attribute, row 2" }), "Wits");
    await userEvent.type(within(attributes).getByRole("textbox", { name: "Value, row 2" }), "d6");
    // The autosave may go while the row is half typed (a slow runner pauses
    // between keys), so what counts is that the last save carries the row whole.
    await waitFor(
      () =>
        expect(sheets.patchSheet.mock.calls.at(-1)?.[2].data.attributes).toEqual([
          { label: "Grit", value: "d8" },
          { label: "Wits", value: "d6" },
        ]),
      WAIT,
    );
  });

  it("gives a new inventory row its defaults, and removes a row", async () => {
    serve({ with: generic() });
    await edit();
    const inventory = screen.getByRole("group", { name: "Inventory" });
    await userEvent.click(within(inventory).getByRole("button", { name: "Add a row: Inventory" }));
    expect(within(inventory).getByRole("spinbutton", { name: "Qty, row 3" })).toHaveValue(1);
    await userEvent.click(within(inventory).getByRole("button", { name: "Remove this row: Inventory, row 1" }));
    // A save may go between the add and the remove; the last one has both.
    await waitFor(
      () => expect(sheets.patchSheet.mock.calls.at(-1)?.[2].data.inventory.map((r) => r.name ?? null)).toEqual(["Lantern", null]),
      WAIT,
    );
  });

  it("goes on to the next row's Remove when a row is removed, and to the list's name after the last (#1754)", async () => {
    serve({ with: generic() });
    await edit();
    const inventory = screen.getByRole("group", { name: "Inventory" });
    const remove = (i) => within(inventory).getByRole("button", { name: `Remove this row: Inventory, row ${i}` });
    await userEvent.click(remove(1));
    await waitFor(() => expect(remove(1)).toHaveFocus());
    await userEvent.click(remove(1));
    await waitFor(() => expect(document.activeElement).toHaveTextContent(/^Inventory/));
    expect(document.activeElement).not.toBe(document.body);
    expect(within(inventory).queryByRole("button", { name: /^Remove this row/ })).toBeNull();
  });

  it("puts a refused cell's message at that cell, from the row's own path", async () => {
    serve({ with: generic() });
    sheets.patchSheet.mockRejectedValue(
      Object.assign(new Error("no"), { status: 422, body: { errors: [{ path: "resources[0].current", message: "is a whole number" }] } }),
    );
    await edit();
    const resources = screen.getByRole("group", { name: "Resources" });
    const cell = within(resources).getByRole("spinbutton", { name: "Current, row 1" });
    type(cell, 4);
    const message = await within(resources).findByText("Is a whole number.", undefined, WAIT);
    expect(cell).toBeInvalid();
    expect(cell.getAttribute("aria-describedby")).toContain(message.closest("p").id);
  });
});

/* ── Make a sheet ─────────────────────────────────────────────────────────── */

describe("Make a sheet", () => {
  it("makes it and then draws the sheet", async () => {
    serve({ entry: { sheet: null }, role: "gm" });
    sheets.createSheet.mockImplementation(async () => {
      const made = ossian({ access: { ...OWNER, role: "gm", can_lock: true } });
      sheets.fetchSheet.mockResolvedValue(made.sheet);
      sheets.fetchSheetDefinition.mockResolvedValue({ definition: made.definition });
      api.fetchLoreEntry.mockResolvedValue({ entry: ENTRY });
      return made.sheet;
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Make a sheet" }));
    expect(sheets.createSheet).toHaveBeenCalledWith("campaign-1", "entry-1", {});
    expect(await screen.findByRole("heading", { name: "Hit Points" })).toBeInTheDocument();
  });
});

/* ── The parts, on their own ──────────────────────────────────────────────── */

describe("the draft", () => {
  const server = ossian().sheet;
  const start = editorReducer(initialEditor, { type: "reset", sheet: server });

  it("drops a value that is typed back to what the server has", () => {
    const a = editorReducer(start, { type: "edit", path: "level", value: 7 });
    expect(a.draft.data).toEqual({ level: 7 });
    expect(editorReducer(a, { type: "edit", path: "level", value: 6 }).draft.data).toEqual({});
  });

  it("drops a kept draft's value for a field locked since, for the player only", () => {
    const restored = { base: 3, draft: { data: { level: 7, name: "Ossian" }, visibility: {}, locks: {} } };
    const locked = ossian({ locked_paths: ["level"], version: 4 }).sheet;
    expect(editorReducer(initialEditor, { type: "reset", sheet: locked, restored }).draft.data).toEqual({ name: "Ossian" });
    const asGm = { ...locked, access: { ...locked.access, can_lock: true } };
    expect(editorReducer(initialEditor, { type: "reset", sheet: asGm, restored }).draft.data).toEqual({ level: 7, name: "Ossian" });
  });

  it("drops what a lock on the group or on the list covers, by the server's own rule (#1746)", () => {
    const { sheet, definition } = ossian();
    const row = sheet.entries[0];
    const kept = { base: 3, draft: { data: { level: 7, name: "Oss" }, visibility: {}, locks: {}, entries: { [row.id]: { notes: "mine" } } } };
    const group = groupSpecs(definition).find(([, specs]) => specs.includes("level"))[0];
    const locked = { ...sheet, version: 4, locked_paths: [group, row.field] };
    const s = editorReducer(initialEditor, { type: "reset", sheet: locked, definition, restored: kept });
    expect(s.draft.data).not.toHaveProperty("level");
    expect(s.draft.entries).toEqual({});
    // The GM is not stopped by a lock.
    const asGm = { ...locked, access: { ...locked.access, can_lock: true } };
    const g = editorReducer(initialEditor, { type: "reset", sheet: asGm, definition, restored: kept });
    expect(g.draft.data).toEqual({ level: 7, name: "Oss" });
    expect(g.draft.entries).toEqual({ [row.id]: { notes: "mine" } });
  });

  it("lets go of a kept draft the server already holds, and starts from the server's version", () => {
    // The page was left while the save was on its way: it landed (version 4),
    // and the device still has the draft on version 3.
    const now = { ...server, version: 4, data: { ...server.data, level: 7 }, locked_paths: ["xp.spent"] };
    const restored = { base: 3, draft: { data: { level: 7 }, visibility: {}, locks: { "xp.spent": true }, entries: {}, creation: {} } };
    const s = editorReducer(initialEditor, { type: "reset", sheet: { ...now, access: { ...now.access, can_lock: true } }, restored });
    expect(s.draft).toEqual({ data: {}, visibility: {}, locks: {}, entries: {}, creation: {} });
    expect(s.base).toBe(4);
    expect(saveBody(s, (a) => a)).toEqual({ expected_version: 4 });
  });

  it("keeps the rest of a kept draft on the version it was typed on, so a real change elsewhere is still said", () => {
    const now = { ...server, version: 4, data: { ...server.data, level: 7 } };
    const restored = { base: 3, draft: { data: { level: 7, name: "Ossian" }, visibility: {}, locks: {} } };
    const s = editorReducer(initialEditor, { type: "reset", sheet: now, restored });
    expect(s.draft.data).toEqual({ name: "Ossian" });
    expect(s.base).toBe(3);
    expect(saveBody(s, (x) => x).expected_version).toBe(3);
  });

  it("lets go of a step's choices and a row's fields the server already holds", () => {
    const row = { id: "row-1", field: "inventory", fields: { qty: 2 } };
    const now = {
      ...server,
      version: 9,
      entries: [row],
      creation: { methods: { "abilities.*.mod": "boosts" }, boosts: { "abilities.*.mod": { free: ["str"], flaws: [] } }, picked: {} },
    };
    const restored = {
      base: 8,
      draft: {
        data: {},
        visibility: {},
        locks: {},
        entries: { "row-1": { qty: 2 }, "row-gone": null },
        creation: { methods: { "abilities.*.mod": "boosts" }, boosts: { "abilities.*.mod": { free: ["str"], flaws: [] } } },
      },
    };
    const s = editorReducer(initialEditor, { type: "reset", sheet: now, restored });
    expect(s.base).toBe(9);
    expect(saveBody(s, (a) => a)).toEqual({ expected_version: 9 });
    // A row's field typed since is still a draft.
    const more = { ...restored, draft: { ...restored.draft, entries: { "row-1": { qty: 3 } } } };
    expect(editorReducer(initialEditor, { type: "reset", sheet: now, restored: more }).draft.entries).toEqual({ "row-1": { qty: 3 } });
  });

  it("keeps what was typed while a save was on the way", () => {
    let s = editorReducer(start, { type: "edit", path: "level", value: 7 });
    const sent = s.draft;
    s = editorReducer(s, { type: "saveStart" });
    s = editorReducer(s, { type: "edit", path: "level", value: 8 });
    s = editorReducer(s, { type: "saveOk", sheet: { ...server, version: 4 }, sent });
    expect(s.draft.data).toEqual({ level: 8 });
    expect(s.base).toBe(4);
  });

  it("builds the body from the draft, on the base it sits on", () => {
    let s = editorReducer(start, { type: "edit", path: "level", value: 7 });
    s = editorReducer(s, { type: "lock", key: "level", on: true });
    s = editorReducer(s, { type: "audience", key: "view:notes:1", audience: { kind: "party" } });
    expect(saveBody(s, (a) => ({ kind: a.kind }))).toEqual({
      expected_version: 3,
      data: { level: 7 },
      visibility: { "view:notes:1": { kind: "party" } },
      locks: { level: true },
    });
  });

  describe("a list, saved whole, uses spent and all (#1708)", () => {
    const wind = { name: "Second Wind", max: 2, spent: 0 };
    const surge = { name: "Action Surge", max: 1, spent: 0 };
    const listed = { ...server, resources_rev: 5, data: { ...server.data, limited_uses: [wind, surge] } };
    const from = editorReducer(initialEditor, { type: "reset", sheet: listed });
    const type = (state, value) => editorReducer(state, { type: "edit", path: "limited_uses", value });
    const spent = (rev, rows) => ({ type: "hot", hot: { resources: {}, resources_rev: rev, rows: { limited_uses: rows } } });
    const renamed = { ...wind, name: "Second Wind (bonus action)" };

    it("says which uses it was read with, and only when there is a list", () => {
      expect(saveBody(type(from, [renamed, surge]), (a) => a).resources_rev).toBe(5);
      const level = editorReducer(from, { type: "edit", path: "level", value: 7 });
      expect(saveBody(level, (a) => a)).not.toHaveProperty("resources_rev");
    });

    it("takes a use spent at the table while the list is being typed in, wherever its row is now", () => {
      const s = editorReducer(type(from, [surge, renamed]), spent(6, { 1: { spent: 1 } }));
      expect(s.draft.data.limited_uses).toEqual([{ ...surge, spent: 1 }, renamed]);
      expect(saveBody(s, (a) => a).resources_rev).toBe(6);
    });

    it("keeps a use that was typed here and not saved yet", () => {
      const s = editorReducer(type(from, [{ ...wind, spent: 2 }, surge]), spent(6, { 0: { spent: 1 }, 1: { spent: 1 } }));
      expect(s.draft.data.limited_uses.map((r) => r.spent)).toEqual([2, 1]);
    });

    it("names nothing for a list kept over someone else's save, or from another visit", () => {
      const current = { ...listed, version: 4, resources_rev: 9 };
      const mine = editorReducer({ ...type(from, [renamed, surge]), current }, { type: "keepMine" });
      expect(saveBody(mine, (a) => a)).toEqual({ expected_version: 4, data: { limited_uses: [renamed, surge] } });
      // Hearing of the table again doesn't make the old list a current one.
      expect(saveBody(editorReducer(mine, spent(10, {})), (a) => a)).not.toHaveProperty("resources_rev");
      const restored = { base: 3, draft: { data: { limited_uses: [renamed, surge] }, visibility: {}, locks: {} } };
      const kept = editorReducer(initialEditor, { type: "reset", sheet: listed, restored });
      expect(saveBody(kept, (a) => a)).not.toHaveProperty("resources_rev");
    });
  });

  it("lays only what the draft changes over the server's own values", () => {
    const { sheet, definition } = ossian();
    const live = liveSheet(sheet, definition, { data: { level: 7 }, visibility: {}, locks: {} });
    expect(live.values.level).toBe(7);
    // A save that rank + level makes moves with the level; a field the draft did not touch keeps the server's answer.
    expect(live.values["saves.reflex.total"]).toBe(sheet.values["saves.reflex.total"] + 1);
    expect(live.values["abilities.dex.mod"]).toBe(sheet.values["abilities.dex.mod"]);
    expect(liveSheet(sheet, definition, { data: {}, visibility: {}, locks: {} })).toBe(sheet);
  });
});

describe("a number out of range in a cell", () => {
  it("says so at that cell before anything is sent", async () => {
    serve({ with: buildSheet("generic", "character-rows", { changes: { access: OWNER } }) });
    await edit();
    const tracks = screen.getByRole("group", { name: "Tracks" });
    const boxes = within(tracks).getByRole("spinbutton", { name: "Boxes, row 1" });
    expect(boxes).toHaveAttribute("max", "20");
    type(boxes, 30);
    expect(within(tracks).getByText("Is at most 20.")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 1200));
    expect(sheets.patchSheet).not.toHaveBeenCalled();
  });
});
