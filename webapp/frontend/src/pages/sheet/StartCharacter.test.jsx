/**
 * Start a character (lane 11 PR 15, #737; IS-403, IS-416, IS-417): the steps
 * under their strip, PF2e's boosts by source, 5e's three ways to the six
 * scores (the array by drag or by tapping both, point buy, 4d6 with the
 * dropped die shown), Finished, the ways it can fail, and the "Carry on" on a
 * page whose sheet is still being started. The sheets are the backend's own
 * fixtures and definitions (`sheetFixtures.js`), the server is a stub that
 * answers a save the way the real one does.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import StartCharacter, { NewCharacter } from "./StartCharacter.jsx";
import SheetPage from "./SheetPage.jsx";
import { arrayTap, assignmentOf, boostCounts, poolOf } from "./creation.js";
import { buildSheet, loadDefinition } from "./sheetFixtures.js";

const api = vi.hoisted(() => ({ fetchLoreEntry: vi.fn(), fetchMembers: vi.fn(), fetchCampaigns: vi.fn() }));
const sheets = vi.hoisted(() => ({
  fetchCreation: vi.fn(),
  fetchSheetDefinition: vi.fn(),
  fetchSheet: vi.fn(),
  patchSheet: vi.fn(),
  rollForSheet: vi.fn(),
  finishCharacter: vi.fn(),
  deleteStartedCharacter: vi.fn(),
  startCharacter: vi.fn(),
  fetchSheetPicker: vi.fn(),
}));

// The picker asks with an abort signal as its fourth argument (#1243).
const SIGNAL = { signal: expect.anything() };

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-priya" } }) }));

const PLAYER = {
  role: "player",
  can_edit: true,
  can_edit_visibility: false,
  can_lock: false,
  can_level: false,
  can_project: false,
  can_reveal: false,
  can_rest: false,
};
const WAIT = { timeout: 3000 };
const ARRAY = "abilities.*.score";
const BOOSTS = "abilities.*.mod";

/** A character being started, as route #22's `sheet` reads it. */
function starting(system, fixture, { data = {}, creation = {}, rolls = [], definition = null, at = 0 } = {}) {
  const built = buildSheet(system, fixture, {
    evaluated: false,
    definition,
    changes: {
      id: "sheet-new",
      status: "creating",
      lore_entry_id: null,
      entries: [],
      resources: {},
      overrides: {},
      values: {},
      derivations: {},
      rolls_log: rolls,
      data,
      access: PLAYER,
      version: 1,
      creation: { steps: [], for_user_id: "u-priya", character_id: null, methods: {}, boosts: {}, picked: {}, ...creation },
    },
  });
  return { ...built, at };
}

const pf2e = (options) => starting("pf2e", "level-1-fighter-typed-by-hand", options);
const dnd = (options) => starting("dnd5e", "rogue-level-1-standard-array", options);
/** Everything before Attributes is answered, so that is where it opens. */
const PF2E_READY = { name: "Ossian Vale", class: "Rogue", level: 1 };
const DND_READY = { name: "Tam Ridley", level: 1 };
const KEYS = ["str", "dex", "con", "int", "wis", "cha"];

let server;
function serve(built) {
  // Carried on at the furthest step reached, as the page keeps it on this device.
  if (built.at) window.localStorage.setItem(`qb.start.reached.${built.sheet.id}`, String(built.at));
  server = built.sheet;
  sheets.fetchCreation.mockImplementation(async () => ({ sheet: server, steps: [] }));
  sheets.fetchSheetDefinition.mockResolvedValue({ definition: built.definition });
  // What the real route answers: the sheet a version on, the edits in it.
  sheets.patchSheet.mockImplementation(async (_c, _s, body) => {
    const data = { ...server.data };
    for (const [path, value] of Object.entries(body.data ?? {})) {
      if (value === null) delete data[path];
      else data[path] = value;
    }
    const creation = { ...server.creation };
    for (const part of ["methods", "boosts", "picked"]) creation[part] = { ...creation[part], ...(body.creation?.[part] ?? {}) };
    server = { ...server, data, creation, version: server.version + 1, updated_at: new Date().toISOString() };
    return server;
  });
}

/** What the real server does with a roll: keeps it in the sheet's log, so a later save answers with it. */
function kept(answer) {
  server = { ...server, rolls_log: [...(server.rolls_log ?? []), answer.roll] };
  return answer;
}

function Where() {
  const at = useLocation();
  return <p data-testid="where">{at.pathname + at.search}</p>;
}

function open(url = "/campaigns/campaign-1/sheets/sheet-new/start") {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/campaigns/:id/sheets/:sheetId/start" element={<StartCharacter />} />
        <Route path="/campaigns/:id/characters/new" element={<NewCharacter />} />
        <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<SheetPage />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
}

const strip = () => screen.getByRole("list", { name: "Steps" });
const heading = () => screen.getByRole("heading", { level: 1 });
const next = (label) => screen.getByRole("button", { name: new RegExp(`^Next: ${label}`, "i") });
const slot = (word, value) => screen.getByRole("button", { name: `${word}, ${value}` });
const chip = (n) => within(screen.getByRole("group", { name: "Left to place" })).getByRole("button", { name: String(n) });
const score = (word) => screen.getByRole("spinbutton", { name: `${word} score` });

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
});

/* ── Loading, and when it will not ────────────────────────────────────────── */

describe("opening a character being started", () => {
  it("says it is loading, then shows the first step still to do", async () => {
    serve(pf2e({ data: PF2E_READY, at: 4 }));
    open();
    expect(screen.getByText("Loading the character…")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 1, name: "Attributes" })).toBeInTheDocument();
  });

  it("says a character that is gone is gone, and where to go back to", async () => {
    sheets.fetchCreation.mockRejectedValue(Object.assign(new Error("Sheet not found"), { status: 404 }));
    open();
    expect(await screen.findByText(/This character isn’t here/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to/ })).toHaveAttribute("href", "/campaigns/campaign-1/members");
  });

  it("says one that is finished is finished", async () => {
    sheets.fetchCreation.mockRejectedValue(Object.assign(new Error("This character is already finished."), { status: 409 }));
    open();
    expect(await screen.findByText(/already finished/)).toBeInTheDocument();
  });

  it("offers Try again when it would not load, and loads on the second go", async () => {
    const built = pf2e({ data: PF2E_READY, at: 4 });
    serve(built);
    sheets.fetchCreation.mockRejectedValueOnce(Object.assign(new Error("boom"), { status: 500 }));
    open();
    expect(await screen.findByText("Wayside Table couldn’t load the character")).toBeInTheDocument();
    sheets.fetchCreation.mockImplementation(async () => ({ sheet: built.sheet, steps: [] }));
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Attributes" })).toBeInTheDocument();
  });
});

/* ── The steps ────────────────────────────────────────────────────────────── */

describe("the steps", () => {
  it("draws the system's own steps, the done ones with the word in their name", async () => {
    serve(pf2e({ data: PF2E_READY, at: 4 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Attributes" });
    const names = within(strip())
      .getAllByRole("listitem")
      .map((li) => li.textContent.replace(/^✓\s*/, ""));
    expect(names.map((n) => n.split(",")[0].trim())).toEqual([
      "Concept",
      "Ancestry",
      "Background",
      "Class",
      "Attributes",
      "Skills",
      "Equipment",
      "Details",
    ]);
    expect(within(strip()).getByRole("button", { name: "Concept, done" })).toBeInTheDocument();
    expect(within(strip()).getByRole("button", { name: "Attributes, current step" })).toHaveAttribute("aria-current", "step");
    // Not yet reached: a name that says so, and nothing to press.
    expect(within(strip()).queryByRole("button", { name: /^Skills/ })).not.toBeInTheDocument();
    expect(within(strip()).getByText(/Skills/).closest("li")).toHaveTextContent("to do");
  });

  it("holds Next back, and says why, until the step is done (a name is asked for first)", async () => {
    serve(pf2e());
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Concept" })).toBeInTheDocument();
    const button = next("ancestry");
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleDescription("Name is still empty.");
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Ossian Vale");
    await waitFor(() => expect(next("ancestry")).not.toHaveAttribute("aria-disabled"));
  });

  it("moves focus to the new step's heading", async () => {
    serve(pf2e({ data: { name: "Ossian Vale" }, at: 3 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Class" });
    await userEvent.click(within(strip()).getByRole("button", { name: "Background, done" }));
    expect(screen.getByRole("heading", { level: 1, name: "Background" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("heading", { level: 1, name: "Ancestry" })).toHaveFocus();
  });

  it("draws every step of both systems without falling over", async () => {
    const full = {
      methods: { [BOOSTS]: "boosts" },
      boosts: { [BOOSTS]: { ancestry: ["str", "dex"], background: ["con", "int"], class: ["dex"], free: ["str", "wis", "cha", "con"] } },
    };
    const scores = Object.fromEntries(KEYS.map((k, i) => [`abilities.${k}.score`, [15, 14, 13, 12, 10, 8][i]]));
    for (const [built, all] of [
      [pf2e({ data: { ...PF2E_READY }, at: 7, creation: full }), 8],
      [dnd({ data: { ...DND_READY, ...scores }, at: 4, creation: { methods: { [ARRAY]: "standard_array" } } }), 5],
    ]) {
      serve(built);
      const view = open();
      await screen.findByRole("list", { name: "Steps" });
      // Everything is done, so it opens on the last step and every step can be gone back to.
      expect(screen.getByRole("button", { name: "Finish the character" })).toBeInTheDocument();
      const buttons = within(strip()).getAllByRole("button");
      expect(buttons).toHaveLength(all);
      for (const b of buttons) {
        await userEvent.click(b);
        expect(heading()).toHaveFocus();
      }
      view.unmount();
    }
  });
});

/* ── Pathfinder 2e: boosts by source ──────────────────────────────────────── */

describe("Pathfinder 2e attributes", () => {
  const boost = (source, word) => screen.getByRole("button", { name: `${source}: boost ${word}` });

  it("draws a row per source and a column per attribute, every attribute at +0, and rolls nothing", async () => {
    serve(pf2e({ data: PF2E_READY, at: 4 }));
    open();
    await screen.findByRole("table", { name: "Boosts by source" });
    for (const source of ["Ancestry", "Background", "Class", "4 free"]) {
      expect(screen.getByRole("rowheader", { name: source })).toBeInTheDocument();
    }
    const totals = within(screen.getByRole("row", { name: /Modifier/ })).getAllByRole("cell");
    expect(totals.map((c) => c.textContent)).toEqual(["+0", "+0", "+0", "+0", "+0", "+0"]);
    expect(screen.queryByRole("button", { name: /Roll/ })).not.toBeInTheDocument();
    expect(next("skills")).toHaveAccessibleDescription("Place the ancestry’s boosts first.");
  });

  it("gives each source its boosts and no more, and says why a toggle will not press", async () => {
    serve(pf2e({ data: PF2E_READY, at: 4 }));
    open();
    await screen.findByRole("table", { name: "Boosts by source" });
    await userEvent.click(boost("Ancestry", "Strength"));
    await userEvent.click(boost("Ancestry", "Dexterity"));
    expect(boost("Ancestry", "Strength")).toHaveAttribute("aria-pressed", "true");
    const third = boost("Ancestry", "Constitution");
    expect(third).toHaveAttribute("aria-disabled", "true");
    expect(third).toHaveAttribute("title", "Ancestry gives 2 boosts");
    // Said in the page too, not only in a tooltip.
    expect(screen.getByText(/Not available now: Ancestry gives 2 boosts/)).toBeVisible();
    await userEvent.click(third);
    expect(third).toHaveAttribute("aria-pressed", "false");
    // Taking one back frees it.
    await userEvent.click(boost("Ancestry", "Dexterity"));
    expect(boost("Ancestry", "Constitution")).not.toHaveAttribute("aria-disabled");
    const totals = within(screen.getByRole("row", { name: /Modifier/ })).getAllByRole("cell");
    expect(totals.map((c) => c.textContent)).toEqual(["+1", "+0", "+0", "+0", "+0", "+0"]);
  });

  it("says how many free boosts are left, and lets the step go on once every source has given", async () => {
    serve(pf2e({ data: PF2E_READY, at: 4 }));
    open();
    await screen.findByRole("table", { name: "Boosts by source" });
    expect(screen.getByText(/4 free boosts are left to place/)).toBeInTheDocument();
    const give = {
      Ancestry: ["Strength", "Dexterity"],
      Background: ["Constitution", "Intelligence"],
      Class: ["Dexterity"],
      "4 free": ["Strength", "Wisdom", "Charisma"],
    };
    for (const [source, words] of Object.entries(give)) {
      for (const word of words) await userEvent.click(boost(source, word));
    }
    expect(screen.getByText(/1 free boost is left to place/)).toBeInTheDocument();
    expect(next("skills")).toHaveAccessibleDescription("Place the last free boost first.");
    await userEvent.click(boost("4 free", "Constitution"));
    const totals = within(screen.getByRole("row", { name: /Modifier/ })).getAllByRole("cell");
    expect(totals.map((c) => c.textContent)).toEqual(["+2", "+2", "+2", "+1", "+1", "+1"]);
    await waitFor(() => expect(next("skills")).not.toHaveAttribute("aria-disabled"));
    // The boosts by source are what is saved; the server works the modifiers out.
    await waitFor(() => {
      const body = sheets.patchSheet.mock.calls.at(-1)?.[2];
      expect(body?.creation?.boosts?.[BOOSTS]?.free).toEqual(["str", "wis", "cha", "con"]);
    }, WAIT);
    expect(sheets.patchSheet.mock.calls.at(-1)[2].expected_version).toBeGreaterThanOrEqual(1);
    await userEvent.click(next("skills"));
    expect(screen.getByRole("heading", { level: 1, name: "Skills" })).toBeInTheDocument();
  });

  it("says in words which toggles are greyed when a source can boost only some attributes", async () => {
    const picked = { class: { name: "Fighter", fields: { key_attribute: ["str", "dex"] } } };
    serve(pf2e({ data: PF2E_READY, at: 4, creation: { picked } }));
    open();
    await screen.findByRole("table", { name: "Boosts by source" });
    expect(screen.getByText(/Not available now: Class: Fighter boosts only Strength or Dexterity/)).toBeVisible();
    expect(boost("Class: Fighter", "Constitution")).toHaveAttribute("aria-disabled", "true");
  });

  it("works partial boosts out the way the server does", () => {
    const method = { steps: ["ancestry", "background", "class", "free"], cap: 4, partial_above: 4 };
    const keys = ["str", "dex"];
    const grid = { ancestry: ["str"], background: ["str"], class: ["str"], free: ["str", "dex"] };
    expect(boostCounts(method, grid, keys)).toEqual({ str: 4, dex: 1 });
    // A flaw takes one off first.
    expect(boostCounts(method, { ...grid, flaws: ["dex"] }, keys)).toEqual({ str: 4, dex: 0 });
    // A fifth boost on +4 is half of one, and two halves make one.
    const five = { steps: ["a", "b", "c", "d", "e", "f"], partial_above: 4 };
    const each = { a: ["str"], b: ["str"], c: ["str"], d: ["str"], e: ["str"], f: ["str"] };
    expect(boostCounts(five, each, ["str"])).toEqual({ str: 5 });
  });
});

/* ── 5e: the standard array ───────────────────────────────────────────────── */

describe("5e ability scores: the standard array", () => {
  async function arrayStep() {
    serve(dnd({ data: DND_READY, at: 2 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    await userEvent.click(screen.getByRole("radio", { name: "Standard array" }));
  }

  it("asks how they are set first, then offers the numbers and six empty abilities", async () => {
    serve(dnd({ data: DND_READY, at: 2 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    expect(screen.getByRole("radiogroup", { name: "How the scores are set" })).toBeInTheDocument();
    expect(next("alignment")).toHaveAccessibleDescription("Choose how to set them first.");
    await userEvent.click(screen.getByRole("radio", { name: "Standard array" }));
    const pool = within(screen.getByRole("group", { name: "Left to place" }));
    expect(pool.getAllByRole("button").map((b) => b.textContent)).toEqual(["15", "14", "13", "12", "10", "8"]);
    expect(slot("Strength", "empty")).toBeInTheDocument();
    expect(next("alignment")).toHaveAccessibleDescription("6 numbers left to place.");
  });

  it("places a number by tapping it and then an ability, and the other way round", async () => {
    await arrayStep();
    await userEvent.click(chip(15));
    expect(chip(15)).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(slot("Strength", "empty"));
    expect(slot("Strength", 15)).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Left to place" })).queryByRole("button", { name: "15" })).not.toBeInTheDocument();
    // An ability first, then the number.
    await userEvent.click(slot("Dexterity", "empty"));
    await userEvent.click(chip(14));
    expect(slot("Dexterity", 14)).toBeInTheDocument();
    // The number's own button is gone, so the keyboard is at the ability (#1754).
    await waitFor(() => expect(slot("Dexterity", 14)).toHaveFocus());
  });

  it("swaps two abilities by tapping both, and gives a number back by tapping the same one twice", async () => {
    await arrayStep();
    await userEvent.click(chip(15));
    await userEvent.click(slot("Strength", "empty"));
    await userEvent.click(chip(14));
    await userEvent.click(slot("Dexterity", "empty"));
    await userEvent.click(slot("Strength", 15));
    await userEvent.click(slot("Dexterity", 14));
    expect(slot("Strength", 14)).toBeInTheDocument();
    expect(slot("Dexterity", 15)).toBeInTheDocument();
    // Twice on one gives its number back to the pool.
    await userEvent.click(slot("Dexterity", 15));
    await userEvent.click(slot("Dexterity", 15));
    expect(slot("Dexterity", "empty")).toBeInTheDocument();
    expect(chip(15)).toBeInTheDocument();
  });

  it("places a number dragged to an ability", async () => {
    await arrayStep();
    fireEvent.dragStart(chip(13));
    fireEvent.dragOver(slot("Constitution", "empty"));
    fireEvent.drop(slot("Constitution", "empty"));
    expect(slot("Constitution", 13)).toBeInTheDocument();
  });

  it("lets the step go on once each number is used once, and saves the scores and the method", async () => {
    await arrayStep();
    const values = [15, 14, 13, 12, 10, 8];
    for (let i = 0; i < 6; i += 1) {
      await userEvent.click(chip(values[i]));
      await userEvent.click(slot(["Strength", "Dexterity", "Constitution", "Intelligence", "Wisdom", "Charisma"][i], "empty"));
    }
    expect(screen.getByText("all placed")).toBeInTheDocument();
    await waitFor(() => expect(next("alignment")).not.toHaveAttribute("aria-disabled"));
    await waitFor(() => {
      const body = sheets.patchSheet.mock.calls.at(-1)?.[2];
      expect(body?.data?.["abilities.str.score"]).toBe(15);
      expect(body?.creation?.methods?.[ARRAY]).toBe("standard_array");
    }, WAIT);
  });

  it("tells a fully placed array apart from one with a number used twice (the server's words)", () => {
    expect(poolOf([15, 14, 13, 12, 10, 8], [15, 8])).toEqual([14, 13, 12, 10]);
    expect(poolOf([15, 14], [15, 15])).toEqual([14]);
    const scores = { str: 15, dex: 14 };
    expect(arrayTap({ slot: "str" }, { slot: "dex" }, { pool: [], scores }).set).toEqual({ dex: 15, str: 14 });
    expect(arrayTap(null, { chip: 1 }, { pool: [13, 12], scores }).picked).toEqual({ chip: 1 });
  });
});

/* ── 5e: point buy ────────────────────────────────────────────────────────── */

describe("5e ability scores: point buy", () => {
  async function buyStep() {
    serve(dnd({ data: DND_READY, at: 2 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    await userEvent.click(screen.getByRole("radio", { name: "Point buy" }));
  }
  const set = (word, value) => fireEvent.change(score(word), { target: { value: String(value) } });

  const WORDS = ["Strength", "Dexterity", "Constitution", "Intelligence", "Wisdom", "Charisma"];
  const fill = (values) => values.forEach((v, i) => set(WORDS[i], v));

  it("starts with nothing entered, holds Next back for it, and says so", async () => {
    await buyStep();
    for (const word of WORDS) expect(score(word)).toHaveValue(null);
    expect(screen.getByText("0 of 27 spent.")).toBeInTheDocument();
    expect(screen.getByText(/27 points/)).toBeInTheDocument();
    expect(next("alignment")).toHaveAttribute("aria-disabled", "true");
    expect(next("alignment")).toHaveAccessibleDescription("Set every score first.");
    // Five of six is still not all.
    fill([8, 8, 8, 8, 8]);
    expect(next("alignment")).toHaveAccessibleDescription("Set every score first.");
    set("Charisma", 8);
    expect(next("alignment")).not.toHaveAttribute("aria-disabled");
  });

  it("counts what is spent from the cost table, and stops at 27", async () => {
    await buyStep();
    fill([15, 15, 15, 8, 8, 8]);
    expect(screen.getByText("27 of 27 spent.")).toBeInTheDocument();
    expect(next("alignment")).not.toHaveAttribute("aria-disabled");
    set("Intelligence", 9);
    expect(screen.getByText("28 of 27 spent.")).toBeInTheDocument();
    expect(screen.getByText(/That is 1 too many/)).toBeInTheDocument();
    expect(next("alignment")).toHaveAccessibleDescription("That spends 28 of 27 points.");
    expect(score("Intelligence")).toHaveAttribute("aria-invalid", "true");
    expect(score("Intelligence")).toHaveAccessibleDescription(/28 of 27 spent/);
  });

  it("keeps each score within the method's floor and ceiling", async () => {
    await buyStep();
    fill([8, 8, 8, 8, 8, 8]);
    set("Strength", 16);
    expect(next("alignment")).toHaveAccessibleDescription("Keep each score from 8 to 15.");
    set("Strength", 7);
    expect(next("alignment")).toHaveAccessibleDescription("Keep each score from 8 to 15.");
    set("Strength", 12);
    expect(next("alignment")).not.toHaveAttribute("aria-disabled");
  });
});

describe("changing how the scores are set", () => {
  const pick = (name) => userEvent.click(screen.getByRole("radio", { name }));

  it("clears what the last method assigned, whichever way round", async () => {
    serve(dnd({ data: DND_READY, at: 2 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    await pick("Standard array");
    await userEvent.click(chip(15));
    await userEvent.click(slot("Strength", "empty"));
    expect(slot("Strength", 15)).toBeInTheDocument();
    await pick("Point buy");
    expect(score("Strength")).toHaveValue(null);
    fireEvent.change(score("Dexterity"), { target: { value: "12" } });
    await pick("Standard array");
    expect(slot("Dexterity", "empty")).toBeInTheDocument();
    expect(chip(15)).toBeInTheDocument();
  });

  it("gives a roll nothing pre-assigned from point buy before it", async () => {
    serve(dnd({ data: DND_READY, at: 2 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    await pick("Point buy");
    fireEvent.change(score("Strength"), { target: { value: "13" } });
    await pick("Roll 4d6, drop the lowest");
    await waitFor(() => {
      const body = sheets.patchSheet.mock.calls.at(-1)?.[2];
      expect(body?.creation?.methods?.[ARRAY]).toBe("roll");
    }, WAIT);
    expect(server.data["abilities.str.score"] ?? null).toBeNull();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });
});

describe("the strip and where a character opens", () => {
  it("opens a new character at its first step with nothing ticked", async () => {
    serve(dnd({ data: DND_READY }));
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Class" })).toBeInTheDocument();
    expect(within(strip()).queryAllByRole("button", { name: /done/ })).toHaveLength(0);
    for (const later of ["Origin", "Ability scores", "Alignment", "Details"]) {
      expect(within(strip()).getByText(later).closest("li")).toHaveTextContent("to do");
    }
  });

  it("ticks a step once it has been passed, and keeps how far it got for next time", async () => {
    serve(dnd({ data: DND_READY }));
    const view = open();
    await screen.findByRole("heading", { level: 1, name: "Class" });
    await userEvent.click(next("origin"));
    expect(within(strip()).getByRole("button", { name: "Class, done" })).toBeInTheDocument();
    expect(within(strip()).getByText("Ability scores").closest("li")).toHaveTextContent("to do");
    await userEvent.click(next("ability scores"));
    view.unmount();
    open();
    expect(await screen.findByRole("heading", { level: 1, name: "Ability scores" })).toBeInTheDocument();
    expect(within(strip()).getByRole("button", { name: "Origin, done" })).toBeInTheDocument();
    expect(within(strip()).getByText("Alignment").closest("li")).toHaveTextContent("to do");
  });
});

/* ── D250: a choice from content also takes a name typed by hand ───────────── */

describe("choices from the loaded content, typed or chosen (D250)", () => {
  it("adds a class by name on the 5e Class step, kept as a name, beside Choose from the loaded content", async () => {
    serve(dnd({ data: DND_READY }));
    sheets.patchSheet.mockImplementation(async (_c, _s, body) => {
      const add = body.entries?.add?.[0];
      server = {
        ...server,
        version: server.version + 1,
        entries: add ? [...server.entries, { id: "row-1", field: add.field, kind: add.kind, name: add.name, ref: null, entry: null, gone: null }] : server.entries,
      };
      return server;
    });
    open();
    await screen.findByRole("heading", { level: 1, name: "Class" });
    expect(screen.getByRole("button", { name: "Choose from the loaded content: Class" })).toBeInTheDocument();
    await userEvent.type(screen.getByRole("textbox", { name: "Class, by name" }), "Rogue");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(sheets.patchSheet).toHaveBeenCalled());
    const body = sheets.patchSheet.mock.calls.at(-1)[2];
    expect(body.expected_version).toBe(1);
    expect(body.entries.add).toEqual([{ field: "class", name: "Rogue", kind: "class" }]);
    expect(await screen.findByText("Rogue")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Class, by name" })).toHaveValue("");
  });

  it("keeps Add off until something is typed, and says when the server refused", async () => {
    serve(dnd({ data: DND_READY }));
    sheets.patchSheet.mockRejectedValue(Object.assign(new Error("Some of that doesn't fit the sheet."), { status: 422 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Class" });
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: "Class, by name" }), "Rogue");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    const alert = await screen.findByRole("alert");
    expect(screen.getByRole("textbox", { name: "Class, by name" })).toHaveAccessibleDescription(alert.textContent);
  });

  it("takes a typed name for an ancestry on the PF2e step too, beside Choose from the loaded content", async () => {
    serve(pf2e({ data: PF2E_READY, at: 1 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ancestry" });
    expect(screen.getByRole("textbox", { name: "Ancestry" })).toBeInTheDocument();
    // One for each thing the step chooses, each saying which (found by J7: three buttons, one name).
    for (const what of ["Ancestry", "Heritage", "ancestry feat"]) {
      expect(screen.getByRole("button", { name: `Choose from the loaded content: ${what}` })).toHaveTextContent(/^Choose from the loaded content$/);
    }
  });
});

describe("PF2e ancestry step: what was chosen, and only what fits (D291)", () => {
  const FEAT = { id: "row-1", field: "feats", kind: "feat", name: "Rock Runner", fields: { slot: "ancestry", level: 1 } };
  const live = (chosen) => ({ steps: [{ id: "ancestry", choose: [{ choose: 1, chosen }] }] });
  const addButton = () => screen.queryByRole("button", { name: "Choose from the loaded content: ancestry feat" });

  it("lists the chosen feat with Remove, counts from the live sheet, and closes Add once met", async () => {
    const built = pf2e({ data: PF2E_READY, at: 1, creation: live(1) });
    built.sheet.entries = [FEAT];
    serve(built);
    open();
    await screen.findByRole("heading", { level: 1, name: "Ancestry" });
    const list = screen.getByRole("list", { name: "Chosen: ancestry feat" });
    expect(within(list).getByText("Rock Runner")).toBeInTheDocument();
    expect(within(list).getByRole("button", { name: "Remove Rock Runner" })).toBeInTheDocument();
    expect(screen.getByText(/1 on the sheet/)).toBeInTheDocument();
    expect(addButton()).toBeNull();
    // Its Remove goes with it: the list's heading or the box above takes the focus (#1754).
    await userEvent.click(within(list).getByRole("button", { name: "Remove Rock Runner" }));
    await waitFor(() => expect(screen.queryByText("Rock Runner")).toBeNull());
    await waitFor(() => expect(document.body).not.toHaveFocus());
  });

  it("offers Add while nothing is chosen, and sends the step's category and level to the picker", async () => {
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["feat"], results: [] });
    serve(pf2e({ data: PF2E_READY, at: 1, creation: live(0) }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ancestry" });
    expect(screen.queryByRole("list", { name: "Chosen: ancestry feat" })).toBeNull();
    await userEvent.click(addButton());
    await waitFor(() =>
      expect(sheets.fetchSheetPicker).toHaveBeenCalledWith("campaign-1", "sheet-new", expect.objectContaining({ field: "feats", category: "ancestry", level_max: 1 }), SIGNAL),
    );
  });

  it("says in one line when nothing fits", async () => {
    sheets.fetchSheetPicker.mockResolvedValue({ accepts: ["feat"], results: [] });
    serve(pf2e({ data: PF2E_READY, at: 1, creation: live(0) }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ancestry" });
    await userEvent.click(addButton());
    expect(await screen.findByText("No ancestry feats in the loaded content.")).toBeInTheDocument();
  });
});

/* ── 5e: 4d6, drop the lowest ─────────────────────────────────────────────── */

describe("5e ability scores: 4d6, drop the lowest", () => {
  const die = (value, dropped = false) => ({ sides: 6, value, dropped });
  /** Six rolls of four dice: the lowest of each dropped. */
  const ROLLS = [
    [[6, 4, 4, 1], 14],
    [[5, 3, 3, 2], 11],
    [[6, 6, 2, 2], 14],
    [[4, 3, 2, 1], 9],
    [[5, 5, 4, 3], 14],
    [[3, 3, 3, 1], 9],
  ];
  const record = {
    id: "roll-1",
    generator: ARRAY,
    method: "roll",
    kind: "roll",
    expr: "4d6kh3",
    results: ROLLS.map(([faces, total]) => {
      const low = Math.min(...faces);
      let struck = false;
      return { total, dice: faces.map((v) => (v === low && !struck ? ((struck = true), die(v, true)) : die(v))) };
    }),
    at: "2026-09-30T12:00:00Z",
    by: { id: "u-priya", name: "Priya" },
  };

  async function rollStep() {
    serve(dnd({ data: DND_READY, at: 2 }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    await userEvent.click(screen.getByRole("radio", { name: "Roll 4d6, drop the lowest" }));
  }

  it("rolls on the server, shows every die with the dropped one struck, and allows no second roll", async () => {
    sheets.rollForSheet.mockImplementation(async () => kept({ roll: record, reroll_allowed: false }));
    await rollStep();
    expect(screen.getByText(/6 rolls, each 4 d6 keeping the best 3/)).toBeInTheDocument();
    expect(screen.getByText(/1 roll each: the method allows no re-roll/)).toBeInTheDocument();
    expect(next("alignment")).toHaveAccessibleDescription("Roll first.");
    await userEvent.click(screen.getByRole("button", { name: "Roll the dice" }));
    expect(sheets.rollForSheet).toHaveBeenCalledWith("campaign-1", "sheet-new", { generator: ARRAY, method: "roll", step: "abilities" });
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(6);
    // Six rolls, each with one die given up and the kept total beside them.
    expect(within(table).getAllByText("dropped")).toHaveLength(6);
    expect(within(rows[0]).getAllByText(/^\d$/).length).toBeGreaterThanOrEqual(4);
    expect(within(rows[0]).getByText("14")).toBeInTheDocument();
    // One roll: no button to roll again.
    expect(screen.queryByRole("button", { name: /Roll/ })).not.toBeInTheDocument();
    expect(next("alignment")).toHaveAccessibleDescription("Assign the last 6 rolls first.");
  });

  it("assigns each roll to an ability, and lets the step go on once all six are", async () => {
    sheets.rollForSheet.mockImplementation(async () => kept({ roll: record, reroll_allowed: false }));
    await rollStep();
    await userEvent.click(screen.getByRole("button", { name: "Roll the dice" }));
    await screen.findByRole("table");
    for (let i = 0; i < 6; i += 1) {
      const select = screen.getByRole("combobox", { name: new RegExp(`^Assign roll ${i + 1} `) });
      await userEvent.selectOptions(select, KEYS[i]);
    }
    expect(screen.getByRole("combobox", { name: /^Assign roll 1 / })).toHaveValue("str");
    // An ability holding a roll is not offered to another.
    expect(within(screen.getByRole("combobox", { name: /^Assign roll 2 / })).getByRole("option", { name: "Str" })).toBeDisabled();
    await waitFor(() => expect(next("alignment")).not.toHaveAttribute("aria-disabled"));
    await waitFor(() => {
      const body = sheets.patchSheet.mock.calls.at(-1)?.[2];
      expect(body?.data?.["abilities.str.score"]).toBe(14);
      expect(body?.data?.["abilities.int.score"]).toBe(9);
    }, WAIT);
  });

  it("gives the server's refusal of a second roll in its own words", async () => {
    sheets.rollForSheet.mockRejectedValue(Object.assign(new Error("This method allows one roll."), { status: 409 }));
    await rollStep();
    await userEvent.click(screen.getByRole("button", { name: "Roll the dice" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This method allows one roll.");
  });

  it("reads back which ability holds which roll", () => {
    const results = [{ total: 14 }, { total: 11 }, { total: 14 }];
    expect(assignmentOf(results, ["str", "dex", "con"], { str: 14, dex: 11, con: 14 })).toEqual(["str", "dex", "con"]);
    expect(assignmentOf(results, ["str", "dex", "con"], { str: null, dex: null, con: 14 })).toEqual(["con", null, null]);
  });
});

/* ── Fixed values ─────────────────────────────────────────────────────────── */

describe("a fixed value", () => {
  it("is taken through the same route as a roll, kept the same way, and set on its field", async () => {
    // A sheet whose Strength alone is taken as a fixed value rather than rolled.
    const base = loadDefinition("dnd5e/character");
    const definition = structuredClone(base);
    definition.generators[ARRAY].methods = [{ id: "fixed", kind: "fixed", label: "Take the fixed value", expr: "10" }];
    definition.steps = [{ id: "abilities", label: "Ability scores", fields: ["abilities.str.score"] }];
    serve(dnd({ data: DND_READY, definition }));
    sheets.rollForSheet.mockImplementation(async () =>
      kept({ roll: { id: "r", generator: ARRAY, method: "fixed", kind: "fixed", results: [{ dice: [], total: 10 }] }, reroll_allowed: true }),
    );
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    expect(screen.getByText(/The value is kept with the sheet/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Take it" }));
    expect(sheets.rollForSheet).toHaveBeenCalledWith("campaign-1", "sheet-new", { generator: ARRAY, method: "fixed", step: "abilities" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Take it" })).not.toBeInTheDocument());
    await waitFor(() => expect(sheets.patchSheet.mock.calls.at(-1)?.[2]?.data?.["abilities.str.score"]).toBe(10), WAIT);
  });
});

/* ── Finishing ────────────────────────────────────────────────────────────── */

describe("finishing", () => {
  const DONE = { ...DND_READY };
  for (const key of KEYS) DONE[`abilities.${key}.score`] = { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 }[key];
  const READY = () => dnd({ data: DONE, at: 4, creation: { methods: { [ARRAY]: "standard_array" } } });

  it("holds Finish back, and says which step is not done, when a step is undone", async () => {
    serve(READY());
    open();
    await screen.findByRole("heading", { level: 1, name: "Details" });
    expect(screen.getByRole("button", { name: "Finish the character" })).not.toHaveAttribute("aria-disabled");
    fireEvent.change(screen.getByRole("textbox", { name: "Name" }), { target: { value: "" } });
    const finish = screen.getByRole("button", { name: "Finish the character" });
    expect(finish).toHaveAttribute("aria-disabled", "true");
    expect(finish).toHaveAccessibleDescription("Still to do: Details.");
    await userEvent.click(finish);
    expect(sheets.finishCharacter).not.toHaveBeenCalled();
  });

  it("makes the page and the sheet at once and says so, with the way on", async () => {
    serve(READY());
    sheets.finishCharacter.mockImplementation(async () => ({ ...server, status: "active", lore_entry_id: "entry-9", character_id: "c-9" }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Details" });
    await userEvent.click(screen.getByRole("button", { name: "Finish the character" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Tam Ridley is on the sheet" })).toHaveFocus();
    expect(sheets.finishCharacter).toHaveBeenCalledWith("campaign-1", "sheet-new", 1);
    expect(screen.getByText(/The page is made too/)).toBeInTheDocument();
    expect(screen.getByText(/Level 1/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the sheet" })).toHaveAttribute("href", "/campaigns/campaign-1/wiki/entry-9/sheet");
    expect(screen.getByRole("link", { name: "Write the page" })).toHaveAttribute("href", "/campaigns/campaign-1/wiki/entry-9/edit");
  });

  it("does not say the page is made when it was already there", async () => {
    const built = READY();
    built.sheet.lore_entry_id = "entry-3";
    serve(built);
    sheets.finishCharacter.mockImplementation(async () => ({ ...server, status: "active", lore_entry_id: "entry-3" }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Details" });
    await userEvent.click(screen.getByRole("button", { name: "Finish the character" }));
    await screen.findByRole("heading", { level: 1, name: "Tam Ridley is on the sheet" });
    expect(screen.queryByText(/The page is made too/)).not.toBeInTheDocument();
  });

  it("sends the version the choices were saved to, after saving what is waiting", async () => {
    serve(READY());
    sheets.finishCharacter.mockImplementation(async () => ({ ...server, status: "active", lore_entry_id: "entry-9" }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Details" });
    // Something typed and not yet saved is saved first, so Finish sees it.
    fireEvent.change(screen.getByRole("spinbutton", { name: "Gold pieces" }), { target: { value: "15" } });
    await userEvent.click(screen.getByRole("button", { name: "Finish the character" }));
    await screen.findByRole("heading", { level: 1, name: "Tam Ridley is on the sheet" });
    expect(sheets.patchSheet.mock.calls.at(-1)[2].data["coins.gp"]).toBe(15);
    expect(sheets.finishCharacter).toHaveBeenCalledWith("campaign-1", "sheet-new", 2);
    expect(screen.getByText(/15 gp/)).toBeInTheDocument();
  });

  it("names what the server still wants, tied to the button, and can be tried again", async () => {
    serve(READY());
    sheets.finishCharacter.mockRejectedValue(
      Object.assign(new Error("Some steps aren't finished yet: Ability scores."), {
        status: 422,
        body: { errors: [{ path: "abilities", message: "Use each number of the array once." }] },
      }),
    );
    open();
    await screen.findByRole("heading", { level: 1, name: "Details" });
    await userEvent.click(screen.getByRole("button", { name: "Finish the character" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Some steps aren't finished yet: Ability scores.");
    expect(alert).toHaveTextContent("Use each number of the array once.");
    expect(screen.getByRole("button", { name: "Finish the character" })).toHaveAttribute("aria-describedby", alert.id);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("offers no Finish before the last step", async () => {
    serve(dnd({ data: { ...DND_READY }, at: 2, creation: {} }));
    open();
    await screen.findByRole("heading", { level: 1, name: "Ability scores" });
    expect(screen.queryByRole("button", { name: "Finish the character" })).not.toBeInTheDocument();
  });
});

/* ── Throwing it away ─────────────────────────────────────────────────────── */

describe("throwing a character away", () => {
  it("asks first, says what goes, and goes back to Members", async () => {
    serve(pf2e({ data: PF2E_READY, at: 4 }));
    sheets.deleteStartedCharacter.mockResolvedValue(undefined);
    open();
    await screen.findByRole("heading", { level: 1, name: "Attributes" });
    await userEvent.click(screen.getByRole("button", { name: "Discard this character" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Everything chosen for this character so far goes/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Discard this character" }));
    await waitFor(() => expect(sheets.deleteStartedCharacter).toHaveBeenCalledWith("campaign-1", "sheet-new"));
    expect(await screen.findByTestId("where")).toHaveTextContent("/campaigns/campaign-1/members");
  });
});

/* ── /characters/new ──────────────────────────────────────────────────────── */

describe("starting one", () => {
  it("starts a character for yourself and goes on to its steps", async () => {
    const built = pf2e({ data: PF2E_READY, at: 4 });
    serve(built);
    sheets.startCharacter.mockResolvedValue({ sheet: built.sheet, steps: [] });
    open("/campaigns/campaign-1/characters/new");
    expect(screen.getByText("Starting a character…")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 1, name: "Attributes" })).toBeInTheDocument();
    expect(sheets.startCharacter).toHaveBeenCalledTimes(1);
    expect(sheets.startCharacter).toHaveBeenCalledWith("campaign-1", { request_id: expect.any(String) });
  });

  it("starts one for a player, when a GM asks, and names the character or the page it is for", async () => {
    const built = pf2e({ data: PF2E_READY, at: 4 });
    serve(built);
    sheets.startCharacter.mockResolvedValue({ sheet: built.sheet, steps: [] });
    open("/campaigns/campaign-1/characters/new?for=u-marcus&character=ch-1&name=Wren");
    await screen.findByRole("heading", { level: 1, name: "Attributes" });
    expect(sheets.startCharacter).toHaveBeenCalledWith("campaign-1", { for_user_id: "u-marcus", character_id: "ch-1", name: "Wren", request_id: expect.any(String) });
  });

  it("asks again under the same id, so a lost answer makes one character (#1753)", async () => {
    const built = pf2e({ data: PF2E_READY, at: 4 });
    serve(built);
    sheets.startCharacter.mockReset().mockRejectedValueOnce(new Error("network down")).mockResolvedValue({ sheet: built.sheet, steps: [] });
    open("/campaigns/campaign-1/characters/new");
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await screen.findByRole("heading", { level: 1, name: "Attributes" });
    const [first, second] = sheets.startCharacter.mock.calls.map((c) => c[1].request_id);
    expect(second).toBe(first);
  });

  it("says when it could not start one, and tries again", async () => {
    const built = pf2e({ data: PF2E_READY, at: 4 });
    serve(built);
    sheets.startCharacter.mockRejectedValueOnce(new Error("They aren't at this table."));
    open("/campaigns/campaign-1/characters/new");
    expect(await screen.findByText("Wayside Table couldn’t start the character")).toBeInTheDocument();
    expect(screen.getByText("They aren't at this table.")).toBeInTheDocument();
    sheets.startCharacter.mockResolvedValue({ sheet: built.sheet, steps: [] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Attributes" })).toBeInTheDocument();
  });
});

/* ── The page of a character still being started ──────────────────────────── */

describe("the sheet page of a character still being started", () => {
  const ENTRY = (sheet) => ({
    id: "entry-1",
    entry_type: "player_character",
    title: "Ossian Vale",
    can_edit: true,
    sheet: { id: "sheet-new", entity_kind: "character", system_key: "pf2e", system_short_name: "PF2e", status: "creating", can_edit: true, ...sheet },
  });

  beforeEach(() => {
    api.fetchMembers.mockResolvedValue([]);
    api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "player" }]);
  });

  it("offers Carry on instead of the sheet, and reads no sheet", async () => {
    api.fetchLoreEntry.mockResolvedValue({ entry: ENTRY() });
    open("/campaigns/campaign-1/wiki/entry-1/sheet");
    const link = await screen.findByRole("link", { name: "Continue with Ossian Vale" });
    expect(link).toHaveAttribute("href", "/campaigns/campaign-1/sheets/sheet-new/start");
    expect(sheets.fetchSheet).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Open the page" })).toBeInTheDocument();
  });

  it("says whose it is to carry on with when the reader may not", async () => {
    api.fetchLoreEntry.mockResolvedValue({ entry: ENTRY({ can_edit: false }) });
    open("/campaigns/campaign-1/wiki/entry-1/sheet");
    expect(await screen.findByText(/still being started by their player/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Carry on/ })).not.toBeInTheDocument();
  });
});
