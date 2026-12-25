/**
 * The hot half and the loaded content on the sheet page (lane 11 PR 11,
 * #737): hit points −5 / −1 / + and temp, tracks, conditions, Cast and the
 * expended toggle, Refocus, Rest… (PF2e daily preparations; 5e's short rest
 * spending Hit Point Dice the table rolled), Add to the sheet from the loaded
 * content, a row's own fields edited, and the poll that brings the table's
 * changes in. The sheets are the backend's own fixtures (`sheetFixtures.js`).
 */

import { act, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SheetPage from "./SheetPage.jsx";
import { editorReducer, initialEditor } from "./editState.js";
import { POLL_MS, knownConditions, useHotHalf } from "./hot.js";
import { hotChanges, hotFigures } from "./HotStatus.jsx";
import { makeModel } from "./model.js";
import { countProblem, takeLabel } from "./RestDialog.jsx";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { cardLines } from "./AddFromContent.jsx";
import { buildSheet, loadDefinition } from "./sheetFixtures.js";

const api = vi.hoisted(() => ({ fetchLoreEntry: vi.fn(), fetchMembers: vi.fn(), fetchCampaigns: vi.fn() }));
const sheets = vi.hoisted(() => ({
  fetchSheet: vi.fn(),
  fetchSheetDefinition: vi.fn(),
  patchSheet: vi.fn(),
  fetchSheetPicker: vi.fn(),
  postSheetResources: vi.fn(),
  fetchSheetResources: vi.fn(),
  fetchSheetRests: vi.fn(),
  takeSheetRest: vi.fn(),
  addSheetEntry: vi.fn(),
}));

// The picker asks with an abort signal as its fourth argument (#1243).
const SIGNAL = { signal: expect.anything() };

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-priya" } }) }));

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
const ENTRY = {
  id: "entry-1",
  entry_type: "player_character",
  title: "Ossian Vale",
  can_edit: true,
  sheet: { id: "sheet-1", entity_kind: "character", system_key: "pf2e", system_short_name: "PF2e", status: "active", can_edit: true },
};
const MEMBERS = [
  { user_id: "u-priya", role: "player", display_name: "Priya", characters: [{ id: "c-1", name: "Ossian Vale", is_active: true, lore_entry_id: "entry-1" }] },
];

function serve(fixture, entry = {}) {
  api.fetchLoreEntry.mockResolvedValue({ entry: { ...ENTRY, ...entry } });
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "player" }]);
  sheets.fetchSheet.mockResolvedValue(fixture.sheet);
  sheets.fetchSheetDefinition.mockResolvedValue({ definition: fixture.definition });
  return fixture.sheet;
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

const ossian = (changes = {}) => buildSheet("pf2e", "ossian-vale-level-6", { changes: { access: OWNER, ...changes } });
const frightened = () => buildSheet("pf2e", "ossian-vale-frightened-off-guard", { changes: { access: OWNER } });
const wren = () => buildSheet("pf2e", "wren-halloway-druid-spells", { changes: { access: OWNER } });
const tam = () => buildSheet("dnd5e", "tam-ridley-level-3", { changes: { access: OWNER } });

/** The server's hot answer: the sheet's own, with *resources* laid over it and the rev moved on. */
const hotAnswer = (sheet, resources = {}, more = {}) => ({
  resources: { ...sheet.resources, ...resources },
  resources_rev: (sheet.resources_rev ?? 0) + 1,
  values: sheet.values,
  derivations: sheet.derivations,
  absent: sheet.absent,
  rows: {},
  ...more,
});

// Generous: the autosave waits 800 ms, and a full suite on a busy machine is slow.
const WAIT = { timeout: 8000 };

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  sheets.fetchSheetResources.mockRejectedValue(Object.assign(new Error("Not modified"), { status: 304 }));
});

/* ── Hit points and tracks (IS-414, "Ossian's HP from his phone") ─────────── */

/** The line that says what the hot half became, for a reader who cannot see it (#1754). */
const said = () => document.querySelector('p.sr-only[role="status"]');

/** Press Current, type a number and press Enter: the paper sheet's way (no ± buttons, owner 2026-12-10). */
async function setCurrent(hp, n) {
  await userEvent.click(within(hp).getByRole("button", { name: /Hit Points, change/ }));
  const input = within(hp).getByRole("spinbutton", { name: "Hit Points" });
  fireEvent.change(input, { target: { value: String(n) } });
  fireEvent.keyDown(input, { key: "Enter" });
}

describe("hit points at the table", () => {
  it("Current is retyped at once, and the page shows the server's answer; no step buttons", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { hp: { current: 46, temp: 0 } }));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    expect(hp).toHaveTextContent("51");
    await setCurrent(hp, 46);
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [{ path: "hp", op: "set", value: 46 }]);
    await waitFor(() => expect(screen.getByRole("group", { name: "Hit Points" })).toHaveTextContent("46"));
    // A hot write is not a save: nothing is patched, no version moves.
    expect(sheets.patchSheet).not.toHaveBeenCalled();
    for (const name of ["−5 Hit Points", "−1 Hit Points", "+1 Hit Points", "+5 Hit Points", "Full HP"]) {
      expect(within(hp).queryByRole("button", { name })).toBeNull();
    }
  });

  it("a Current above the maximum is the maximum", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { hp: { current: 68, temp: 0 } }));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    await setCurrent(hp, 999);
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [{ path: "hp", op: "set", value: 68 }]);
    await waitFor(() => expect(screen.getByRole("group", { name: "Hit Points" })).toHaveTextContent("68"));
  });

  it("sets the temporary hit points when the number is left", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { hp: { current: 51, temp: 5 } }));
    open();
    const temp = await screen.findByRole("spinbutton", { name: "Temporary hit points" });
    fireEvent.change(temp, { target: { value: "5" } });
    fireEvent.blur(temp);
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [{ path: "hp", op: "set", part: "temp", value: 5 }]);
  });

  it("presses hero points, dying and wounded as tracks", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { hero: { current: 3 } }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Hero Points, box 3 of 3" }));
    expect(sheets.postSheetResources).toHaveBeenLastCalledWith("campaign-1", sheet.id, [{ path: "hero", op: "set", value: 3 }]);
    await waitFor(() => expect(screen.getByRole("group", { name: "Hero Points, 3 of 3" })).toBeInTheDocument());
    await userEvent.click(screen.getByRole("button", { name: "Dying, box 1 of 4" }));
    expect(sheets.postSheetResources).toHaveBeenLastCalledWith("campaign-1", sheet.id, [{ path: "dying", op: "set", value: 1 }]);
  });

  it("says a write that did not land, and keeps the figures", async () => {
    serve(ossian());
    sheets.postSheetResources.mockRejectedValue(Object.assign(new Error("You can't edit this sheet."), { status: 403 }));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    await setCurrent(hp, 50);
    expect(await screen.findByText("You can't edit this sheet.")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Hit Points" })).toHaveTextContent("51");
  });
});

describe("the keyboard and a screen reader at the table (#1754)", () => {
  /** A write that lands when the test says so. */
  const slow = () => {
    let land;
    sheets.postSheetResources.mockImplementation(() => new Promise((resolve) => (land = resolve)));
    return (answer) => act(async () => land(answer));
  };
  const conditions = () => screen.getByRole("heading", { name: "Conditions" }).closest(".csg");

  it("says the new hit points once, and nothing as the sheet opens", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { hp: { current: 46, temp: 0 } }));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    expect(said()).toBeEmptyDOMElement();
    await setCurrent(hp, 46);
    await waitFor(() => expect(said()).toHaveTextContent(/^Hit Points 46 of \d+\.$/));
  });

  it("goes back to Current when its box is left with Enter or Escape", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { hp: { current: 46, temp: 0 } }));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    const figure = () => within(hp).getByRole("button", { name: /Hit Points, change/ });
    await setCurrent(hp, 46);
    await waitFor(() => expect(figure()).toHaveFocus());
    await userEvent.click(figure());
    fireEvent.keyDown(within(hp).getByRole("spinbutton", { name: "Hit Points" }), { key: "Escape" });
    await waitFor(() => expect(figure()).toHaveFocus());
  });

  it("keeps a condition's button and its focus while the write is out, and sends one", async () => {
    const sheet = serve(frightened());
    const land = slow();
    open();
    const raise = () => within(conditions()).getByRole("button", { name: /^Frightened: raise to/ });
    await screen.findByRole("heading", { name: "Conditions" });
    await userEvent.click(raise());
    expect(raise()).toHaveAttribute("aria-disabled", "true");
    expect(raise()).toBeEnabled();
    expect(raise()).toHaveFocus();
    await userEvent.click(raise());
    expect(sheets.postSheetResources).toHaveBeenCalledTimes(1);
    await land(hotAnswer(sheet, { conditions: { ...sheet.resources.conditions, frightened: { value: 2 } } }));
    await waitFor(() => expect(said()).toHaveTextContent("Frightened 2."));
    expect(raise()).not.toHaveAttribute("aria-disabled");
  });

  it("goes to Add a condition when one is taken off, and says it went", async () => {
    const sheet = serve(frightened());
    const left = { ...sheet.resources.conditions };
    delete left["off-guard"];
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { conditions: left }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Remove Off-guard" }));
    await waitFor(() => expect(within(conditions()).getByRole("button", { name: "Add a condition" })).toHaveFocus());
    expect(said()).toHaveTextContent("Off-guard removed.");
  });

  it("stays on the spell when Cast turns into its expended mark", async () => {
    const sheet = serve(wren(), { title: "Wren Halloway" });
    const heal = sheet.entries.find((e) => e.name === "Heal" && e.fields?.rank === 3);
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, {}, { rows: { spells: { [heal.id]: { expended: true } } } }));
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    const rank3 = (await screen.findByRole("heading", { name: /^Rank 3/ })).closest(".csg");
    await userEvent.click(within(rank3).getByRole("button", { name: "Cast Heal" }));
    await waitFor(() => expect(document.activeElement).toHaveAccessibleName(/^Heal: expended/));
    expect(rank3).toContainElement(document.activeElement);
  });

  it("sends one write when a spell's expended mark is pressed twice", async () => {
    const sheet = serve(wren(), { title: "Wren Halloway" });
    const land = slow();
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=spells");
    const mark = await screen.findByRole("button", { name: "Lightning Bolt: expended. Mark it ready" });
    await userEvent.click(mark);
    expect(mark).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(mark);
    expect(sheets.postSheetResources).toHaveBeenCalledTimes(1);
    await land(hotAnswer(sheet));
  });

  it("names four changes and counts the rest, and leaves a lone fifth named", () => {
    const figures = (n, v) => Object.fromEntries(Array.from({ length: n }, (_, i) => [`r${i}`, { raw: `${v}`, text: `R${i} ${v}` }]));
    expect(hotChanges(figures(3, 1), figures(3, 1))).toBe("");
    expect(hotChanges(figures(5, 1), figures(5, 2))).toBe("R0 2. R1 2. R2 2. R3 2. R4 2.");
    expect(hotChanges(figures(6, 1), figures(6, 2))).toBe("R0 2. R1 2. R2 2. R3 2. 2 more changes.");
  });

  it("says nothing when only a maximum moves, which editing the sheet does", () => {
    const { sheet, definition } = ossian();
    const model = makeModel(sheet, definition);
    const raised = { ...model, value: (path) => (path === "hp.max" ? 999 : model.value(path)) };
    expect(hotFigures(raised).hp.text).toMatch(/of 999/);
    expect(hotChanges(hotFigures(model), hotFigures(raised))).toBe("");
  });
});

describe("a pool the GM locked", () => {
  it("a lock set since the page loaded refuses: the save line warns as a refused save does, and the hot half is read again", async () => {
    const sheet = serve(ossian());
    sheets.postSheetResources.mockRejectedValue(Object.assign(new Error("Hit Points is locked by the GM."), { status: 403 }));
    sheets.fetchSheetResources.mockResolvedValueOnce(hotAnswer(sheet));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    await setCurrent(hp, 50);
    expect(await screen.findByText(/That part of the sheet is the GM.s to change/)).toBeInTheDocument();
    await waitFor(() => expect(sheets.fetchSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, { sinceRev: -1 }));
    expect(screen.getByRole("group", { name: "Hit Points" })).toHaveTextContent("51");
  });
});

describe("what the GM locked, as the page loads", () => {
  it("draws a locked pool's Current, temp and pips as locked, with the fields' chip, and nothing is sent", async () => {
    serve(ossian({ locked_paths: ["hp", "hero"] }));
    open();
    const hp = await screen.findByRole("group", { name: "Hit Points" });
    const current = within(hp).getByRole("button", { name: /Hit Points, change/ });
    expect(current).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(current);
    expect(within(hp).queryByRole("spinbutton", { name: "Hit Points" })).toBeNull();
    expect(screen.getByRole("spinbutton", { name: "Temporary hit points" })).toHaveAttribute("readonly");
    const hero = screen.getByRole("button", { name: "Hero Points, box 3 of 3" });
    expect(hero).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(hero);
    expect(sheets.postSheetResources).not.toHaveBeenCalled();
    expect(screen.getAllByText("locked by the GM").length).toBeGreaterThanOrEqual(2);
    // Dying is not locked: still hers to press.
    expect(screen.getByRole("button", { name: "Dying, box 1 of 4" })).not.toHaveAttribute("aria-disabled");
  });

  it("locks the conditions, and never stops the GM", async () => {
    serve(buildSheet("pf2e", "ossian-vale-frightened-off-guard", { changes: { access: OWNER, locked_paths: ["conditions"] } }));
    const view = open();
    const card = (await screen.findByRole("heading", { name: "Conditions" })).closest(".csg");
    expect(within(card).getByText("Frightened 1")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: /Frightened|Add a condition|Remove/ })).toBeNull();
    expect(within(card).getByText("locked by the GM")).toBeInTheDocument();
    view.unmount();
    serve(buildSheet("pf2e", "ossian-vale-frightened-off-guard", { changes: { locked_paths: ["conditions", "hp"] } }));
    open();
    const gm = (await screen.findByRole("heading", { name: "Conditions" })).closest(".csg");
    expect(within(gm).getByRole("button", { name: "Frightened: raise to 2" })).toBeInTheDocument();
    expect(within(gm).getByRole("button", { name: /Hit Points, change/ })).not.toHaveAttribute("aria-disabled");
  });
});

/* ── Conditions (IS-413) ──────────────────────────────────────────────────── */

describe("conditions", () => {
  it("draws Frightened 1 with − and +, and Off-guard with its way off, beside the hit points", async () => {
    const sheet = serve(frightened());
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet));
    open();
    const card = (await screen.findByRole("heading", { name: "Conditions" })).closest(".csg");
    // Beside the hit points: in their box, with the pool (#1513).
    expect(card).toHaveTextContent("Hit Points");
    expect(within(card).getByText("Frightened 1")).toBeInTheDocument();
    expect(within(card).getByText("Off-guard")).toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Frightened: raise to 2" }));
    expect(sheets.postSheetResources).toHaveBeenLastCalledWith("campaign-1", sheet.id, [{ path: "conditions.frightened", op: "add", value: 1 }]);
    await userEvent.click(within(card).getByRole("button", { name: "Remove Frightened" }));
    expect(sheets.postSheetResources).toHaveBeenLastCalledWith("campaign-1", sheet.id, [{ path: "conditions.frightened", op: "add", value: -1 }]);
    await userEvent.click(within(card).getByRole("button", { name: "Remove Off-guard" }));
    expect(sheets.postSheetResources).toHaveBeenLastCalledWith("campaign-1", sheet.id, [{ path: "conditions.off-guard", op: "set", value: null }]);
  });

  it("adds a condition the definition knows, with its value and an until", async () => {
    const sheet = serve(ossian());
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["condition"], results: [] });
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { conditions: { sickened: { value: 2, until: "you retch" } } }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add a condition" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a condition" });
    await userEvent.type(within(dialog).getByLabelText("Condition"), "Sickened");
    const value = within(dialog).getByLabelText("Value");
    await userEvent.clear(value);
    await userEvent.type(value, "2");
    await userEvent.type(within(dialog).getByLabelText("Until (optional)"), "you retch");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Sickened" }));
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [
      { path: "conditions.sickened", op: "set", value: { value: 2, until: "you retch" } },
    ]);
    expect(await screen.findByText("Sickened 2")).toBeInTheDocument();
    expect(within(screen.getByRole("heading", { name: "Conditions" }).closest(".csg")).getByText(/until you retch/)).toBeInTheDocument();
  });

  it("keeps Cancel and Add in view, and a picked row fills Condition and goes on to Value", async () => {
    serve(ossian());
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["condition"], results: [] });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add a condition" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a condition" });
    // The kit's sticky foot: the answer stays at the foot while a long list scrolls.
    expect(dialog).toHaveClass("modal--foot");
    await userEvent.click(within(dialog).getByRole("button", { name: /^Clumsy/ }));
    expect(within(dialog).getByLabelText("Condition")).toHaveValue("Clumsy");
    await waitFor(() => expect(within(dialog).getByLabelText("Value")).toHaveFocus());
    // One that has no value picks without one.
    await userEvent.click(within(dialog).getByRole("button", { name: /^Concealed/ }));
    expect(within(dialog).getByLabelText("Condition")).toHaveValue("Concealed");
    expect(within(dialog).queryByLabelText("Value")).toBeNull();
  });

  it("lists the game's conditions from its table, merged with the modifiers, by name", () => {
    const dnd = knownConditions(loadDefinition("dnd5e/character"));
    expect(dnd).toHaveLength(15);
    expect(dnd.map((c) => c.name)).toEqual([...dnd.map((c) => c.name)].sort((a, b) => a.localeCompare(b)));
    expect(dnd.find((c) => c.slug === "blinded")).toMatchObject({ name: "Blinded", valued: false });
    expect(dnd.find((c) => c.slug === "exhaustion").valued).toBe(true);
    const pf = knownConditions(loadDefinition("pf2e/character"));
    expect(pf).toHaveLength(32);
    expect(pf.find((c) => c.slug === "clumsy")).toMatchObject({ name: "Clumsy", valued: true });
    expect(knownConditions({})).toEqual([]);
  });

  it("offers the game's conditions as a list to pick from, and the typed field below it", async () => {
    const sheet = serve(ossian());
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["condition"], results: [] });
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, { conditions: { blinded: { value: null } } }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add a condition" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a condition" });
    expect(within(dialog).getAllByRole("button", { pressed: false }).length).toBeGreaterThanOrEqual(32);
    await userEvent.type(within(dialog).getByRole("searchbox", { name: "Find a condition" }), "dazz");
    expect(within(dialog).getAllByRole("button", { pressed: false })).toHaveLength(1);
    await userEvent.click(within(dialog).getByRole("button", { name: /^Dazzled/ }));
    expect(within(dialog).getByLabelText("Condition")).toHaveValue("Dazzled");
    expect(within(dialog).queryByLabelText("Value")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Dazzled" }));
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [{ path: "conditions.dazzled", op: "set", value: { value: null } }]);
  });

  it("adds a valued condition from the list at 1", async () => {
    const sheet = serve(ossian());
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["condition"], results: [] });
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Add a condition" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a condition" });
    await userEvent.click(within(dialog).getByRole("button", { name: /^Clumsy/ }));
    expect(within(dialog).getByLabelText("Value")).toHaveValue(1);
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Clumsy" }));
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [{ path: "conditions.clumsy", op: "set", value: { value: 1 } }]);
  });

  it("knows which conditions carry a value from the definition's modifiers", () => {
    const known = knownConditions(loadDefinition("pf2e/character"));
    const by = Object.fromEntries(known.map((c) => [c.slug, c]));
    expect(by.frightened).toMatchObject({ name: "Frightened", valued: true });
    expect(by["off-guard"]).toMatchObject({ name: "Off-guard", valued: false });
    expect(by.off_guard).toBeUndefined();
    expect(by.doomed.valued).toBe(true);
  });

  it("shows a party member the conditions and no buttons", async () => {
    serve(buildSheet("pf2e", "ossian-vale-frightened-off-guard", { changes: { access: { ...OWNER, role: "member", can_edit: false, can_rest: false } } }));
    open();
    const card = (await screen.findByRole("heading", { name: "Conditions" })).closest(".csg");
    expect(within(card).getByText("Frightened 1")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: /Frightened|Add a condition/ })).toBeNull();
  });
});

/* ── Spells: Cast, expended, Refocus (IS-412) ─────────────────────────────── */

describe("Wren's spells at the table", () => {
  const spellsUrl = "/campaigns/campaign-1/wiki/entry-1/sheet?page=spells";

  it("Cast marks a prepared spell expended, and the rank's slots follow the marks, with no dice (#1514)", async () => {
    const sheet = serve(wren(), { title: "Wren Halloway" });
    const heal = sheet.entries.find((e) => e.name === "Heal" && e.fields?.rank === 3);
    // A prepared caster's slots are its prepared spells: Cast marks the spell,
    // and no separate counter is spent (owner's choice, #1514).
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet, {}, { rows: { spells: { [heal.id]: { expended: true } } } }));
    open(spellsUrl);
    const rank3 = (await screen.findByRole("heading", { name: /^Rank 3/ })).closest(".csg");
    expect(rank3).toHaveTextContent("1 of 2 slots left");
    await userEvent.click(within(rank3).getByRole("button", { name: "Cast Heal" }));
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [
      { path: "spells", row: heal.id, column: "expended", op: "set", value: true },
    ]);
    await waitFor(() => expect(screen.getByRole("heading", { name: /^Rank 3/ }).closest(".csg")).toHaveTextContent("0 of 2 slots left"));
  });

  it("the expended mark is a toggle that gives the slot back, by the spell alone (#1514)", async () => {
    const sheet = serve(wren(), { title: "Wren Halloway" });
    const bolt = sheet.entries.find((e) => e.name === "Lightning Bolt");
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet));
    open(spellsUrl);
    await userEvent.click(await screen.findByRole("button", { name: "Lightning Bolt: expended. Mark it ready" }));
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [
      { path: "spells", row: bolt.id, column: "expended", op: "set", value: false },
    ]);
  });

  it("a focus spell spends a focus point, a cantrip nothing, and Refocus is a rest", async () => {
    const sheet = serve(wren(), { title: "Wren Halloway" });
    sheets.postSheetResources.mockResolvedValue(hotAnswer(sheet));
    sheets.takeSheetRest.mockResolvedValue({ ...hotAnswer(sheet, { focus: { current: 2 } }), rest: "refocus", changes: [] });
    open(spellsUrl);
    const focus = (await screen.findByRole("heading", { name: "Focus Spells" })).closest(".csg");
    await userEvent.click(within(focus).getByRole("button", { name: "Cast Tempest Surge" }));
    expect(sheets.postSheetResources).toHaveBeenCalledWith("campaign-1", sheet.id, [{ path: "focus", op: "add", value: -1 }]);
    const cantrips = screen.getByRole("heading", { name: /^Cantrips/ }).closest(".csg");
    expect(within(cantrips).queryByRole("button", { name: /^Cast/ })).toBeNull();
    await userEvent.click(within(focus).getByRole("button", { name: "Refocus" }));
    expect(sheets.takeSheetRest).toHaveBeenCalledWith("campaign-1", sheet.id, { rest: "refocus" });
    await waitFor(() => expect(within(screen.getByRole("heading", { name: "Focus Spells" }).closest(".csg")).getByRole("group", { name: "Focus Points" })).toHaveTextContent("2"));
  });
});

/* ── Rest… (IS-460, D209) ─────────────────────────────────────────────────── */

const PF2E_RESTS = [
  {
    rest: "daily",
    label: "Daily preparations",
    hint: "after 8 hours of rest",
    available: true,
    why: null,
    spend: null,
    changes: [
      { path: "hp", label: "Hit Points", before: 51, after: 63, max: 68, note: "Con 2 × level 6" },
      { path: "slots.*.left", label: "Spell slots", before: null, after: null, none: true },
      { path: "hero", label: "Hero Points", before: 2, after: 2, max: 3, unchanged: true, note: "1 comes back at the start of each session" },
    ],
  },
  { rest: "refocus", label: "Refocus", hint: "10 minutes", available: false, why: "Ossian has no focus points", spend: null, changes: [] },
];

describe("Rest…", () => {
  it("says what the daily preparations give back before they are taken, and Refocus is off with why", async () => {
    const sheet = serve(ossian());
    sheets.fetchSheetRests.mockResolvedValue(PF2E_RESTS);
    sheets.takeSheetRest.mockResolvedValue({ ...hotAnswer(sheet, { hp: { current: 63, temp: 0 } }), rest: "daily", changes: [] });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Rest…" }));
    const dialog = await screen.findByRole("dialog", { name: "Rest" });
    expect(within(dialog).getByText(/Ossian Vale · Pathfinder 2e/)).toBeInTheDocument();
    expect(await within(dialog).findByRole("radio", { name: /Daily preparations/ })).toBeChecked();
    const refocus = within(dialog).getByRole("radio", { name: /Refocus/ });
    expect(refocus).toBeDisabled();
    expect(dialog).toHaveTextContent("Ossian has no focus points");
    const table = within(dialog).getByRole("table");
    const row = (name) => within(table).getByText(name).closest("tr");
    expect(row("Hit Points")).toHaveTextContent("Con 2 × level 6");
    expect(row("Hit Points")).toHaveTextContent("51 of 68");
    expect(row("Hit Points")).toHaveTextContent("63 of 68");
    expect(row("Spell slots")).toHaveTextContent("none on this sheet");
    expect(row("Hero Points")).toHaveTextContent("unchanged: 1 comes back at the start of each session");
    await userEvent.click(within(dialog).getByRole("button", { name: "Take the daily preparations" }));
    expect(sheets.takeSheetRest).toHaveBeenCalledWith("campaign-1", sheet.id, { rest: "daily" });
    await waitFor(() => expect(screen.getByRole("group", { name: "Hit Points" })).toHaveTextContent("63"));
    expect(screen.queryByRole("dialog", { name: "Rest" })).toBeNull();
    expect(sheets.patchSheet).not.toHaveBeenCalled();
  });

  it("5e's short rest spends the Hit Point Dice the table rolled, and the server adds Con", async () => {
    const sheet = serve(tam(), { title: "Tam Ridley", sheet: { ...ENTRY.sheet, system_key: "dnd5e", system_short_name: "D&D 5e" } });
    sheets.fetchSheetRests.mockResolvedValue([
      {
        rest: "short",
        label: "Short Rest",
        hint: "an hour",
        available: true,
        why: null,
        spend: { path: "hit_dice", label: "Hit Point Dice", left: 2, die: 10, each: 2, into: "hp" },
        changes: [],
      },
      {
        rest: "long",
        label: "Long Rest",
        hint: "8 hours",
        available: true,
        why: null,
        spend: null,
        changes: [{ path: "hit_dice", label: "Hit Point Dice", before: 2, after: 3, max: 3, note: "all of them (SRD 5.2.1)" }],
      },
    ]);
    sheets.takeSheetRest.mockImplementation(async (_c, _s, body) => ({
      ...hotAnswer(sheet, { hp: { current: 32 }, hit_dice: { current: 1 } }),
      rest: body.rest,
      changes: [{ path: "hp", label: "Hit Points", before: 24, after: 31, max: 31, note: "6 rolled + 2" }],
    }));
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Rest…" }));
    const dialog = await screen.findByRole("dialog", { name: "Rest" });
    await userEvent.click(await within(dialog).findByRole("radio", { name: /Short Rest/ }));
    expect(within(dialog).getByRole("button", { name: "Take a short rest" })).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText("Hit Point Dice to spend"), { target: { value: "1" } });
    // Nothing is rolled here: the total comes from the table.
    const take = within(dialog).getByRole("button", { name: "Take a short rest" });
    expect(take).toHaveAttribute("aria-disabled", "true");
    expect(dialog).toHaveTextContent("Say what the dice came to.");
    fireEvent.change(within(dialog).getByLabelText("What the dice came to"), { target: { value: "6" } });
    await waitFor(
      () =>
        expect(sheets.takeSheetRest).toHaveBeenCalledWith("campaign-1", sheet.id, {
          rest: "short",
          spend: { count: 1, rolled: 6 },
          preview: true,
        }),
      WAIT,
    );
    expect(await within(dialog).findByText("6 rolled + 2")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Take a short rest" }));
    expect(sheets.takeSheetRest).toHaveBeenLastCalledWith("campaign-1", sheet.id, { rest: "short", spend: { count: 1, rolled: 6 } });
    for (const b of screen.queryAllByRole("button")) expect(b.textContent).not.toMatch(/\broll/i);
  });

  it("checks the number of dice before anything is sent, and asks for the total only then", async () => {
    serve(tam(), { title: "Tam Ridley", sheet: { ...ENTRY.sheet, system_key: "dnd5e", system_short_name: "D&D 5e" } });
    sheets.fetchSheetRests.mockResolvedValue([
      {
        rest: "short",
        label: "Short Rest",
        hint: "an hour",
        available: true,
        why: null,
        spend: { path: "hit_dice", label: "Hit Point Dice", left: 2, die: 10, each: 2, into: "hp" },
        changes: [],
      },
    ]);
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Rest…" }));
    const dialog = await screen.findByRole("dialog", { name: "Rest" });
    const count = await within(dialog).findByLabelText("Hit Point Dice to spend");
    fireEvent.change(count, { target: { value: "3" } });
    expect(count).toHaveAttribute("aria-invalid", "true");
    expect(count).toHaveAccessibleDescription(/Is at most 2\./);
    expect(within(dialog).queryByLabelText("What the dice came to")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Take a short rest" })).toHaveAttribute("aria-disabled", "true");
    fireEvent.change(count, { target: { value: "0" } });
    expect(count).toHaveAccessibleDescription(/Is at least 1\./);
    expect(within(dialog).queryByLabelText("What the dice came to")).toBeNull();
    fireEvent.change(count, { target: { value: "2" } });
    expect(count).not.toHaveAttribute("aria-invalid");
    expect(within(dialog).getByLabelText("What the dice came to")).toBeInTheDocument();
    // Nothing was asked of the server for a count that did not fit.
    for (const call of sheets.takeSheetRest.mock.calls) expect(call[2].spend?.count).not.toBe(3);
  });

  it("says what is wrong with a count", () => {
    expect(countProblem("", 2)).toBeNull();
    expect(countProblem("2", 2)).toBeNull();
    expect(countProblem("3", 2)).toBe("Is at most 2.");
    expect(countProblem("0", 2)).toBe("Is at least 1.");
    expect(countProblem("1.5", 2)).toBe("Is a whole number.");
  });

  it("keeps Tab inside the dialog", async () => {
    serve(ossian());
    sheets.fetchSheetRests.mockResolvedValue(PF2E_RESTS);
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Rest…" }));
    const dialog = await screen.findByRole("dialog", { name: "Rest" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    const daily = await within(dialog).findByRole("radio", { name: /Daily preparations/ });
    const take = within(dialog).getByRole("button", { name: "Take the daily preparations" });
    take.focus();
    await userEvent.tab();
    expect(document.activeElement).toBe(daily);
    await userEvent.tab({ shift: true });
    expect(document.activeElement).toBe(take);
  });

  it("names the button for the rest", () => {
    expect(takeLabel("Daily preparations")).toBe("Take the daily preparations");
    expect(takeLabel("Long Rest")).toBe("Take a long rest");
    expect(takeLabel("Refocus")).toBe("Refocus");
  });

  it("is not offered to a reader who may not change the sheet", async () => {
    serve(buildSheet("pf2e", "ossian-vale-level-6", { changes: { access: { ...OWNER, role: "member", can_edit: false, can_rest: false } } }));
    open();
    await screen.findByRole("heading", { name: "Hit Points" });
    expect(screen.queryByRole("button", { name: "Rest…" })).toBeNull();
  });
});

/* ── From the loaded content (IS-401, IS-409 to IS-411) ───────────────────── */

const LONGSWORD = {
  entry_id: "e-longsword",
  pack_id: "p-core",
  name: "Longsword",
  kind: "item",
  level: 0,
  traits: [],
  summary: "A common one-handed blade.",
  fields: { category: "weapon", bulk: 1, price: { gp: 1 }, weapon: { category: "martial", group: "sword", damage: { dice: 1, die: "d8", type: "slashing" }, traits: ["versatile-p"] } },
  source: { pack_name: "Pathfinder Player Core", licence: { id: "orc", name: "ORC" } },
};

describe("Add to the sheet", () => {
  it("searches the loaded content, shows the entry's card, and adds it with a quantity and where", async () => {
    const sheet = serve(ossian());
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["item"], results: [LONGSWORD, { ...LONGSWORD, entry_id: "e-longbow", name: "Longbow" }] });
    const added = {
      ...sheet,
      version: sheet.version + 1,
      entries: [...sheet.entries, { id: "inv-new", field: "inventory", kind: "item", name: null, ref: { entry_id: "e-longsword", pack_name: "Pathfinder Player Core" }, fields: { qty: 2, where: "held" }, entry: { name: "Longsword", kind: "item", fields: LONGSWORD.fields }, gone: null }],
    };
    sheets.addSheetEntry.mockResolvedValue(added);
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add from the loaded content: Inventory" }));
    const dialog = await screen.findByRole("dialog", { name: "Add to the sheet" });
    await userEvent.type(within(dialog).getByLabelText("Search the loaded content"), "long");
    await waitFor(() => expect(sheets.fetchSheetPicker).toHaveBeenLastCalledWith("campaign-1", sheet.id, { q: "long", kind: "", field: "inventory", limit: 20 }, SIGNAL), WAIT);
    await userEvent.click(within(dialog).getByRole("button", { name: /^Longsword/ }));
    const card = dialog.querySelector(".picker__card");
    expect(card).toHaveTextContent("1d8 slashing");
    expect(card).toHaveTextContent("versatile p");
    expect(card).toHaveTextContent("Martial · sword · weapon");
    expect(card).toHaveTextContent("1 gp");
    expect(card).toHaveTextContent("Pathfinder Player Core, ORC");
    fireEvent.change(within(dialog).getByLabelText("Quantity"), { target: { value: "2" } });
    await userEvent.selectOptions(within(dialog).getByLabelText("Where"), "held");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add the longsword" }));
    expect(sheets.addSheetEntry).toHaveBeenCalledWith("campaign-1", sheet.id, {
      field: "inventory",
      ref: { entry_id: "e-longsword" },
      fields: { qty: 2, where: "held" },
    });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add to the sheet" })).toBeNull());
    expect(await screen.findByText("Longsword")).toBeInTheDocument();
  });

  it("says why Add is off until one is chosen", async () => {
    serve(ossian());
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["item"], results: [LONGSWORD] });
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add from the loaded content: Inventory" }));
    const dialog = await screen.findByRole("dialog", { name: "Add to the sheet" });
    const add = within(dialog).getByRole("button", { name: "Add it" });
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(dialog).toHaveTextContent("Choose one from the list first.");
  });

  it("prints what a card has and leaves out what it hasn't", () => {
    const lines = Object.fromEntries(cardLines({ ...LONGSWORD, fields: { cost_cp: 1500, weight_lb: 3, weapon: { damage: { dice: "1d8", type: "Slashing" }, properties: ["versatile"] } } }));
    expect(lines).toMatchObject({ Damage: "1d8 Slashing", Traits: "versatile", Price: "15 gp", Weight: "3 lb" });
    expect(lines.Bulk).toBeUndefined();
  });
});

describe("a row's own fields, edited", () => {
  it("saves a quantity and a removal with the sheet, on its version", async () => {
    const sheet = serve(ossian());
    sheets.patchSheet.mockImplementation(async (_c, _s, body) => ({ ...sheet, version: sheet.version + 1, updated_at: new Date().toISOString(), _body: body }));
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
    const qty = await screen.findByRole("spinbutton", { name: "Quantity, Arrows" });
    fireEvent.change(qty, { target: { value: "40" } });
    await userEvent.click(screen.getByRole("button", { name: "Remove Rope (50 feet) from inventory" }));
    // The save is debounced, so under load it can fire between the two edits:
    // the quantity then goes in one request and the removal in the next. Every
    // change must reach some request, on the version the sheet was read at or
    // the one the earlier request produced.
    const sent = () => sheets.patchSheet.mock.calls.map((c) => c[2]);
    const updates = () => sent().flatMap((b) => b.entries?.update ?? []);
    const removals = () => sent().flatMap((b) => b.entries?.remove ?? []);
    await waitFor(() => {
      expect(removals()).toEqual(["inv-rope"]);
      expect(updates()).toEqual([{ id: "inv-arrows", fields: { qty: 40 } }]);
    }, WAIT);
    expect(sent()[0].expected_version).toBe(sheet.version);
    sent().slice(1).forEach((b, i) => expect(b.expected_version).toBe(sheet.version + i + 1));
  });

  it("goes on to the next row's Remove when a row is removed (#1754)", async () => {
    serve(ossian());
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
    const all = () => screen.getAllByRole("button", { name: /^Remove .* from inventory$/ });
    const names = all().map((b) => b.getAttribute("aria-label") ?? b.textContent);
    await userEvent.click(all()[0]);
    await waitFor(() => expect(all()).toHaveLength(names.length - 1));
    await waitFor(() => expect(all()[0]).toHaveFocus());
  });

  it("sends a removal made after the quantity's save has already gone out (#1221)", async () => {
    const sheet = serve(ossian());
    sheets.patchSheet.mockImplementation(async (_c, _s, body) => ({ ...sheet, version: sheet.version + 1, updated_at: new Date().toISOString(), _body: body }));
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
    fireEvent.change(await screen.findByRole("spinbutton", { name: "Quantity, Arrows" }), { target: { value: "40" } });
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(1), WAIT);
    await userEvent.click(screen.getByRole("button", { name: "Remove Rope (50 feet) from inventory" }));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalledTimes(2), WAIT);
    const [first, second] = sheets.patchSheet.mock.calls.map((c) => c[2]);
    expect(first.entries).toEqual({ update: [{ id: "inv-arrows", fields: { qty: 40 } }] });
    expect(second.expected_version).toBe(sheet.version + 1);
    expect(second.entries).toEqual({ remove: ["inv-rope"] });
  });

  it("marks a row whose pack is gone, with where it came from", async () => {
    serve(ossian());
    open("/campaigns/campaign-1/wiki/entry-1/sheet?page=abilities");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the sheet" }));
    // Being edited, the inventory split across boxes is one editor, in the first of them.
    expect(await screen.findAllByRole("group", { name: "Inventory" })).toHaveLength(1);
    const inventory = screen.getByRole("group", { name: "Inventory" });
    const shortbow = within(inventory).getByText("Shortbow").closest("li");
    expect(shortbow).toHaveTextContent("no longer in the loaded content");
    expect(shortbow).toHaveTextContent(/Pathfinder Player Core, removed 14 Sep/);
  });
});

/* ── Targets of 24px (WCAG 2.5.8), and the pips as drawn ─────────────────── */

describe("targets and the hit points' pips", () => {
  const here = dirname(fileURLToPath(import.meta.url));
  const css = (p) => readFileSync(join(here, p), "utf-8").replace(/\s+/g, " ");
  it("gives the rest's radios and a row's checkboxes a 24px box, and the pips a 24px target", () => {
    expect(css("../../ui/Choices/Choices.css")).toMatch(/\.choice input\[type="radio"\], \.choice input\[type="checkbox"\] \{ width: 1\.5rem; height: 1\.5rem;/);
    const sheet = css("./Sheet.css");
    expect(sheet).toMatch(/\.cs__cell input\[type="checkbox"\] \{ width: 1\.5rem; height: 1\.5rem;/);
    expect(sheet).toMatch(/\.cs__pips \.track__box--btn \{ min-width: 1\.5rem; min-height: 1\.5rem;/);
  });

  it("draws dying and wounded on one row of pips, and hero points in their own box", async () => {
    serve(ossian());
    open();
    // As the Player Core sheet has them: hero points top right, dying and
    // wounded beside the hit points.
    const hero = await screen.findByRole("group", { name: "Hero Points, 2 of 3" });
    expect(hero.closest(".csg").querySelector(".csg__t").childNodes[0].textContent.trim()).toBe("Hero Points");
    const dying = screen.getByRole("group", { name: "Dying, 0 of 4" });
    const row = dying.closest(".cs__pipsrow");
    expect(row).not.toBeNull();
    expect(within(row).getByRole("group", { name: "Wounded, 0 of 3" })).toBeInTheDocument();
    // Each label with its own pips.
    const names = [...row.querySelectorAll(".cs__pipsunit")].map((u) => u.querySelector(".rem").textContent);
    expect(names).toEqual(["Dying", "Wounded"]);
  });

  it("lets each unit and its lock chip wrap, so nothing is wider than the card", () => {
    const sheet = css("./Sheet.css");
    expect(sheet).toMatch(/\.cs__pipsrow \{ display: flex; flex-wrap: wrap;[^}]*min-width: 0; max-width: 100%;/);
    expect(sheet).toMatch(/\.cs__pips \{ display: inline-flex; flex-wrap: wrap;[^}]*min-width: 0; max-width: 100%;/);
    expect(sheet).toMatch(/\.cs__pipsunit \{[^}]*white-space: nowrap;/);
  });
});

/* ── What the table changed, while the page is open ───────────────────────── */

const HOT = () => {};

describe("the poll", () => {
  afterEach(() => vi.useRealTimers());

  it("asks with since_rev every few seconds and lays a newer answer over the sheet", async () => {
    vi.useFakeTimers();
    const onHot = vi.fn();
    const answer = { resources: { hp: { current: 40 } }, resources_rev: 7, values: {}, derivations: {}, absent: [], rows: {} };
    sheets.fetchSheetResources.mockResolvedValueOnce(answer);
    renderHook(() => useHotHalf({ campaignId: "campaign-1", sheetId: "s-1", rev: 6, onHot }));
    await act(async () => {
      vi.advanceTimersByTime(POLL_MS);
    });
    expect(sheets.fetchSheetResources).toHaveBeenCalledWith("campaign-1", "s-1", { sinceRev: 6 });
    expect(onHot).toHaveBeenCalledWith(answer);
    // Unchanged is a 304: nothing to lay over.
    await act(async () => {
      vi.advanceTimersByTime(POLL_MS);
    });
    expect(onHot).toHaveBeenCalledTimes(1);
  });

  it.each([403, 404])("stops asking after a %i, and tells the page (#1753)", async (status) => {
    vi.useFakeTimers();
    const onGone = vi.fn();
    sheets.fetchSheetResources.mockReset().mockRejectedValue(Object.assign(new Error("no"), { status }));
    renderHook(() => useHotHalf({ campaignId: "campaign-1", sheetId: "s-1", rev: 6, onHot: HOT, onGone }));
    await act(async () => vi.advanceTimersByTimeAsync(POLL_MS * 4));
    expect(sheets.fetchSheetResources).toHaveBeenCalledTimes(1);
    expect(onGone).toHaveBeenCalledTimes(1);
  });

  it("goes on asking after an answer that only failed to come", async () => {
    vi.useFakeTimers();
    const onGone = vi.fn();
    sheets.fetchSheetResources.mockReset().mockRejectedValue(new Error("network down"));
    renderHook(() => useHotHalf({ campaignId: "campaign-1", sheetId: "s-1", rev: 6, onHot: HOT, onGone }));
    await act(async () => vi.advanceTimersByTimeAsync(POLL_MS * 3));
    expect(sheets.fetchSheetResources).toHaveBeenCalledTimes(3);
    expect(onGone).not.toHaveBeenCalled();
  });

  it("merges the hot half and hot rows, and drops an answer older than the one shown", () => {
    const { sheet } = wren();
    const bolt = sheet.entries.find((e) => e.name === "Lightning Bolt");
    let state = editorReducer(initialEditor, { type: "reset", sheet });
    state = editorReducer(state, {
      type: "hot",
      hot: { resources: { hp: { current: 10 } }, resources_rev: 5, values: { x: 1 }, derivations: {}, absent: [], rows: { spells: { [bolt.id]: { expended: false } } } },
    });
    expect(state.server.resources).toEqual({ hp: { current: 10 } });
    expect(state.server.entries.find((e) => e.id === bolt.id).fields.expended).toBe(false);
    expect(state.server.version).toBe(sheet.version);
    expect(state.base).toBe(sheet.version);
    const stale = editorReducer(state, { type: "hot", hot: { resources: {}, resources_rev: 4 } });
    expect(stale).toBe(state);
  });
});
