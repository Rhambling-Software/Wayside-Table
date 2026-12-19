/**
 * Level up (lane 11 PR 16, #737; IS-418, IS-437, IS-462): the header's "Level
 * 7 is waiting", the steps under their strip in the server's order, a step with
 * nothing to choose, a feat from the loaded content with the ones not allowed
 * yet disabled and saying why, a skill increase within the level's rank, PF2e's
 * boosts, 5e's hit-point roll or fixed value and its improvement or feat, What
 * changes, Reach level n, and the ways it can be refused. The server is a stub
 * answering route #27 the way the real one does for Ossian (Rogue 6) and Tam
 * (Fighter 3).
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import LevelUp from "./LevelUp.jsx";
import { LevelCue, identityLine } from "./SheetPage.jsx";
import { makeModel } from "./model.js";
import { buildSheet } from "./sheetFixtures.js";

const sheets = vi.hoisted(() => ({
  fetchSheet: vi.fn(),
  previewLevelUp: vi.fn(),
  applyLevelUp: vi.fn(),
  fetchLevelOptions: vi.fn(),
  rollForSheet: vi.fn(),
}));
// The picker asks with an abort signal as its fourth argument (#1243).
const SIGNAL = { signal: expect.anything() };

vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));

const WAIT = { timeout: 3000 };
const refused = (status, message) => Object.assign(new Error(message), { status });

function renderAt(path = "/campaigns/c1/wiki/entry-1/sheet/level-up") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/sheet/level-up" element={<LevelUp />} />
        <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<p>The sheet</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

/* ── Ossian, Rogue 6 → 7 ──────────────────────────────────────────────────── */

const OSSIAN = { id: "sheet-ossian", version: 9, data: { name: "Ossian Vale", level: 6 } };
const FLEET = "feat-fleet";
const TOUGHNESS = "feat-toughness";

function ossianPreview(body) {
  const c = body.choices ?? {};
  const general = c.feat_general?.entry_id === FLEET ? { entry_id: FLEET, name: "Fleet" } : null;
  const skill = c.skill_increase ?? null;
  const steps = [
    { id: "hp", kind: "hp", label: "Hit points", mode: "formula", before: 68, after: 78, gain: 10, why: "Ancestry 8 + 7 levels 70 (Class 8 + Con 2 each)", done: true },
    {
      id: "features",
      kind: "grants",
      label: "Class features",
      source: "Rogue",
      grants: [{ name: "Evasive Reflexes" }, { name: "Perception Mastery" }, { name: "Weapon Specialization" }],
      done: true,
    },
    {
      id: "feat_general",
      kind: "feat",
      label: "General feat",
      category: "general",
      ...(general ? { done: true, chosen: general } : { done: false, blocking: "Choose a feat first." }),
    },
    {
      id: "skill_increase",
      kind: "skill_increase",
      label: "Skill increase",
      max_rank: "Master",
      options: [
        { key: "deception", label: "Deception", from: "Expert", to: "Master", eligible: true },
        { key: "stealth", label: "Stealth", from: "Master", to: "Legendary", eligible: false, why: "at level 15" },
      ],
      ...(skill ? { done: true, chosen: skill } : { done: false, blocking: "Choose a skill first." }),
    },
    { id: "review", kind: "review", label: "What changes" },
  ];
  const missing = steps.filter((s) => s.done === false).map((s) => s.id);
  return {
    from_level: 6,
    to_level: 7,
    steps,
    changes: [
      { path: "hp.max", label: "Hit Points", before: "68", after: "78", why: "Class 8 + Con 2" },
      ...(skill ? [{ path: "skills.deception.total", label: "Deception", before: "+11", after: "+14", why: "the level; skill increase: master" }] : []),
      { path: "skills.*.total", label: "Every other skill", before: "", after: "+1", why: "the level" },
      { path: null, label: "New", before: "", after: `Evasive Reflexes · Perception Mastery · Weapon Specialization${general ? " · Fleet" : ""}`, why: "level 7" },
    ],
    valid: missing.length === 0,
    missing,
    problems: [],
  };
}

const GENERAL_ROWS = [
  { entry_id: FLEET, name: "Fleet", kind: "feat", level: 1, summary: "Your Speed increases by 5 feet.", fields: { category: "general" }, source: { pack_name: "Player Core", licence: { id: "orc", name: "ORC License" } }, eligible: true },
  { entry_id: TOUGHNESS, name: "Toughness", kind: "feat", level: 1, summary: "Gain extra Hit Points.", fields: { category: "general" }, source: { pack_name: "Player Core" }, eligible: true },
];
const GENERAL_OPTIONS = { results: GENERAL_ROWS, fits: {}, filters: { filters: [], sorts: [] }, total: 2 };

describe("Level up · Pathfinder 2e, Ossian reaches level 7", () => {
  beforeEach(() => {
    sheets.fetchSheet.mockResolvedValue(OSSIAN);
    sheets.previewLevelUp.mockImplementation(async (_c, _s, body) => ossianPreview(body));
    sheets.fetchLevelOptions.mockResolvedValue(GENERAL_OPTIONS);
    sheets.applyLevelUp.mockResolvedValue({
      ...OSSIAN,
      data: { ...OSSIAN.data, level: 7 },
      milestone: { id: "m1", title: "Ossian Vale reached level 7", session_id: "s14", session_title: "The Tidewright's Bargain" },
    });
  });
  afterEach(() => vi.clearAllMocks());

  it("walks the level's steps in order, and a step with nothing to choose is done", async () => {
    const user = userEvent.setup();
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT)).toBeInTheDocument();
    const strip = screen.getByRole("list", { name: "Steps" });
    expect(within(strip).getAllByRole("listitem").map((li) => li.textContent.replace(/^✓ /u, "").replace(/, .*$/u, ""))).toEqual([
      "Hit points",
      "Class features",
      "General feat",
      "Skill increase",
      "What changes",
    ]);
    // The sum is the sheet's own wording (D253).
    expect(
      screen.getByText("Level 7 brings 10 Hit Points. Max HP 68 → 78: Ancestry 8 + 7 levels 70 (Class 8 + Con 2 each). Nothing to choose."),
    ).toBeInTheDocument();
    expect(sheets.previewLevelUp).toHaveBeenCalledWith("c1", "sheet-ossian", { choices: {} });

    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Class features" })).toBeInTheDocument();
    expect(screen.getByText(/the Rogue’s own, with nothing to choose/)).toBeInTheDocument();
    expect(screen.getByText("Perception Mastery")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Next: general feat" }));
    // Nothing chosen yet: Next says why.
    const next = await screen.findByRole("button", { name: /Next: skill increase/ });
    expect(next).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Choose a feat first.")).toBeInTheDocument();
  });

  it("offers the feats from the loaded content, one not allowed yet disabled with why", async () => {
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    // A step still to do can't be skipped to from the strip.
    expect(screen.queryByRole("button", { name: /^General feat/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: general feat" }));
    await waitFor(() => expect(sheets.fetchLevelOptions).toHaveBeenCalledWith("c1", "sheet-ossian", { step: "feat_general", level: 7, q: "" }, SIGNAL));

    // A feat whose prerequisite is unmet is not listed at all (D291, Q167).
    await screen.findByRole("button", { name: /^Fleet/ });
    expect(screen.queryByRole("button", { name: /Wall Jump/ })).toBeNull();

    await user.click(screen.getByRole("button", { name: /^Fleet/ }));
    // The card says where the feat is from once, and its category as a label.
    expect(screen.getAllByText("From")).toHaveLength(1);
    expect(screen.getByText("Player Core, ORC License")).toBeInTheDocument();
    expect(screen.getByText("Category").nextElementSibling).toHaveTextContent(/^General$/);
    await user.click(screen.getByRole("button", { name: "Choose Fleet" }));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-ossian", {
        choices: { feat_general: { entry_id: FLEET } },
      }),
    );
    expect(await screen.findByText("Chosen:")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next: skill increase" })).not.toHaveAttribute("aria-disabled");
  });

  it("lists only feats that can be taken now, and says so when there are none (D291)", async () => {
    sheets.fetchLevelOptions.mockResolvedValue({ results: [
      { entry_id: "feat-gang-up", name: "Gang Up", kind: "feat", level: 4, summary: "Flank with ease.", fields: { category: "class" }, source: { pack_name: "Player Core" }, eligible: true },
    ] });
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: general feat" }));

    await user.click(await screen.findByRole("button", { name: /^Gang Up/ }));
    expect(screen.getByRole("button", { name: "Choose Gang Up" })).not.toHaveAttribute("aria-disabled");
    expect(screen.queryByText(/not yet|another class/)).toBeNull();
    expect(screen.queryByText("No feats to take at this level in the loaded content.")).toBeNull();
  });

  it("says in one line when nothing can be taken", async () => {
    sheets.fetchLevelOptions.mockResolvedValue({ results: [] });
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: general feat" }));
    expect(await screen.findByText("No feats to take at this level in the loaded content.")).toBeInTheDocument();
  });

  it("keeps the list it has while the next search is asked for (#1030)", async () => {
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: general feat" }));
    const row = await screen.findByRole("button", { name: /^Fleet/ });

    // The search that typing starts does not answer until it is let go.
    let answer;
    sheets.fetchLevelOptions.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    await user.type(screen.getByRole("searchbox", { name: "Search the loaded content" }), "Fleet");
    await waitFor(() =>
      expect(sheets.fetchLevelOptions).toHaveBeenLastCalledWith("c1", "sheet-ossian", { step: "feat_general", level: 7, q: "Fleet" }, SIGNAL),
    );

    // The row is the same element, so focus and a key pressed on it are kept.
    expect(screen.getByRole("button", { name: /^Fleet/ })).toBe(row);
    expect(screen.queryByText("Nothing matches.")).toBeNull();
    row.focus();
    await user.keyboard(" ");
    expect(screen.getByRole("button", { name: "Choose Fleet" })).toBeInTheDocument();

    await act(async () => answer({ ...GENERAL_OPTIONS, results: GENERAL_ROWS.filter((o) => o.name === "Fleet") }));
    expect(screen.getByRole("button", { name: /^Fleet/ })).toBe(row);
    expect(row).toHaveFocus();
    expect(screen.queryByRole("button", { name: /Toughness/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Choose Fleet" })).toBeInTheDocument();
  });

  it("takes a feat typed by name when the content hasn't it", async () => {
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: general feat" }));
    await user.type(await screen.findByLabelText(/Not in the loaded content\? Its name:/), "Hefty Hauler");
    await user.click(screen.getByRole("button", { name: "Use this name" }));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-ossian", {
        choices: { feat_general: { name: "Hefty Hauler" } },
      }),
    );
  });

  it("raises one skill within the level's rank; one out of reach is disabled with when", async () => {
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    await user.click(screen.getByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: general feat" }));
    await user.click(await screen.findByRole("button", { name: /^Fleet/ }));
    await user.click(screen.getByRole("button", { name: "Choose Fleet" }));
    await user.click(await screen.findByRole("button", { name: "Next: skill increase" }));
    expect(await screen.findByText(/as far as master at this level/)).toBeInTheDocument();
    const stealth = screen.getByRole("radio", { name: /Stealth/ });
    expect(stealth).toBeDisabled();
    expect(screen.getByText(/master to legendary · at level 15/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: /Deception/ }));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-ossian", {
        choices: { feat_general: { entry_id: FLEET }, skill_increase: "deception" },
      }),
    );

    await user.click(await screen.findByRole("button", { name: "Next: what changes" }));
    const table = await screen.findByRole("table", { name: /What changes for Ossian Vale/ });
    expect(within(table).getByRole("columnheader", { name: "Level 6" })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: "Level 7" })).toBeInTheDocument();
    const deception = within(table).getByRole("row", { name: /Deception/ });
    expect(deception).toHaveTextContent("+11");
    expect(deception).toHaveTextContent("+14");
    expect(deception).toHaveTextContent("skill increase: master");
    // A row with nothing before it says so with a dash, not an empty cell.
    const every = within(table).getByRole("row", { name: /Every other skill/ });
    expect(within(every).getAllByRole("cell").slice(1).map((c) => c.textContent)).toEqual(["—", "+1", "the level"]);
    // On a phone the reason sits under the label; its box is a region a keyboard can reach.
    const region = screen.getByRole("region", { name: /What changes for Ossian Vale/ });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toContainElement(table);
    expect(screen.getByText(/The sheet at level 6 is kept as a version first\. Reaching level 7 adds a milestone/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Reach level 7" }));
    await waitFor(() =>
      expect(sheets.applyLevelUp).toHaveBeenCalledWith("c1", "sheet-ossian", {
        expected_version: 9,
        choices: { feat_general: { entry_id: FLEET }, skill_increase: "deception" },
      }),
    );
    expect(await screen.findByRole("heading", { level: 1, name: "Ossian Vale reached level 7" })).toHaveFocus();
    expect(screen.getByText(/The milestone is on The Tidewright's Bargain\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the sheet" })).toHaveAttribute("href", "/campaigns/c1/wiki/entry-1/sheet");
  });

  it("holds Reach level n back, saying what is still to do", async () => {
    const user = userEvent.setup();
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    for (const next of ["Next: class features", "Next: general feat"]) await user.click(screen.getByRole("button", { name: next }));
    await user.click(await screen.findByRole("button", { name: /^Fleet/ }));
    await user.click(screen.getByRole("button", { name: "Choose Fleet" }));
    await user.click(await screen.findByRole("button", { name: "Next: skill increase" }));
    // Back at every step.
    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("heading", { level: 1, name: "General feat" })).toBeInTheDocument();
    // The strip goes to What changes only once it is reached; the last step says what is left.
    sheets.previewLevelUp.mockImplementation(async (_c, _s, body) => ({ ...ossianPreview(body), valid: false }));
    await user.click(screen.getByRole("button", { name: "Next: skill increase" }));
    expect(screen.getByRole("button", { name: /Next: what changes/ })).toHaveAttribute("aria-disabled", "true");
  });

  it("counts a Constitution boost taken at this level, and says 1 Hit Point", async () => {
    const hp = { id: "hp", kind: "hp", label: "Hit points", mode: "formula", done: true };
    const level = (step) => ({ ...ossianPreview({}), from_level: 4, to_level: 5, steps: [{ ...hp, ...step }, { id: "review", kind: "review", label: "What changes" }] });
    // Con 2 to 3 at level 5 is +1 for each of five levels, on top of the level's own ten.
    sheets.previewLevelUp.mockResolvedValue(level({ before: 48, after: 63, gain: 15, why: "Ancestry 8 + 5 levels 55 (Class 8 + Con 3 each)" }));
    const first = renderAt();
    expect(
      await screen.findByText("Level 5 brings 15 Hit Points. Max HP 48 → 63: Ancestry 8 + 5 levels 55 (Class 8 + Con 3 each). Nothing to choose.", {}, WAIT),
    ).toBeInTheDocument();
    first.unmount();
    sheets.previewLevelUp.mockResolvedValue(level({ before: 4, after: 5, gain: 1, why: "5 levels 5 (Class 0 + Con 1 each)" }));
    renderAt();
    expect(await screen.findByText(/^Level 5 brings 1 Hit Point\. Max HP 4 → 5: /, {}, WAIT)).toBeInTheDocument();
  });

  it("says why a player can't level yet, and goes back to the sheet", async () => {
    sheets.previewLevelUp.mockRejectedValue(refused(403, "This character isn't ready to level up yet."));
    renderAt();
    expect(await screen.findByText("This character isn't ready to level up yet.", {}, WAIT)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the sheet" })).toHaveAttribute("href", "/campaigns/c1/wiki/entry-1/sheet");
  });

  it("asks the server nothing when the sheet says this reader can't level it, and says why", async () => {
    const why = "In this campaign the GM says when a character reaches a level.";
    sheets.fetchSheet.mockResolvedValue({
      ...OSSIAN,
      advancement: { mode: "milestone", level: 6, next_level: 7, max_level: 20, level_waiting: false, level_why: why },
      access: { role: "owner", can_edit: true, can_level: false },
    });
    renderAt();
    expect(await screen.findByText(why, {}, WAIT)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Level up" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the sheet" })).toHaveAttribute("href", "/campaigns/c1/wiki/entry-1/sheet");
    expect(sheets.previewLevelUp).not.toHaveBeenCalled();
    expect(sheets.fetchLevelOptions).not.toHaveBeenCalled();
  });

  it("warns, with Try again, when the level wouldn’t load", async () => {
    const user = userEvent.setup();
    sheets.previewLevelUp.mockRejectedValueOnce(refused(500, "Server error"));
    renderAt();
    expect(await screen.findByText("The level wouldn’t load", {}, WAIT)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Hit points" })).toBeInTheDocument();
  });

  it("says the sheet moved on when Reach level n meets a newer version", async () => {
    const user = userEvent.setup();
    sheets.applyLevelUp.mockRejectedValue(refused(409, "This sheet changed somewhere else since you opened it."));
    renderAt();
    await screen.findByRole("heading", { level: 1, name: "Hit points" }, WAIT);
    for (const next of ["Next: class features", "Next: general feat"]) await user.click(screen.getByRole("button", { name: next }));
    await user.click(await screen.findByRole("button", { name: /^Fleet/ }));
    await user.click(screen.getByRole("button", { name: "Choose Fleet" }));
    await user.click(await screen.findByRole("button", { name: "Next: skill increase" }));
    await user.click(screen.getByRole("radio", { name: /Deception/ }));
    await user.click(await screen.findByRole("button", { name: "Next: what changes" }));
    await user.click(await screen.findByRole("button", { name: "Reach level 7" }));
    expect(await screen.findByText(/Nothing was changed\. Open the sheet again, then level up\./)).toBeInTheDocument();
  });
});

/* ── PF2e boosts at level 5 ───────────────────────────────────────────────── */

describe("Level up · Pathfinder 2e attribute boosts", () => {
  afterEach(() => vi.clearAllMocks());

  it("takes four different attributes, a boost above +4 a partial one", async () => {
    const user = userEvent.setup();
    sheets.fetchSheet.mockResolvedValue({ ...OSSIAN, data: { name: "Ossian Vale", level: 4 } });
    sheets.previewLevelUp.mockImplementation(async (_c, _s, body) => {
      const picked = body.choices?.boost ?? [];
      return {
        from_level: 4,
        to_level: 5,
        steps: [
          {
            id: "boost",
            kind: "boost",
            label: "Attribute boosts",
            count: 4,
            chosen: picked,
            options: [
              { key: "str", label: "Strength", from: 0, to: 1, partial: false, eligible: true },
              { key: "dex", label: "Dexterity", from: 4, to: 4, partial: true, eligible: true },
              { key: "con", label: "Constitution", from: 2, to: 3, partial: false, eligible: true },
              { key: "int", label: "Intelligence", from: 1, to: 2, partial: false, eligible: true },
              { key: "wis", label: "Wisdom", from: 2, to: 3, partial: false, eligible: true },
              { key: "cha", label: "Charisma", from: 1, to: 2, partial: false, eligible: true },
            ],
            ...(picked.length === 4 ? { done: true } : { done: false, blocking: "Choose 4 more boosts first." }),
          },
          { id: "review", kind: "review", label: "What changes" },
        ],
        changes: [],
        valid: picked.length === 4,
        missing: picked.length === 4 ? [] : ["boost"],
        problems: [],
      };
    });
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: "Attribute boosts" }, WAIT)).toBeInTheDocument();
    expect(screen.getByText(/\+4, a partial boost: two make one/)).toBeInTheDocument();
    for (const name of ["Strength", "Dexterity", "Constitution", "Wisdom"]) {
      await user.click(screen.getByRole("checkbox", { name: new RegExp(name) }));
    }
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-ossian", {
        choices: { boost: ["str", "dex", "con", "wis"] },
      }),
    );
    expect(screen.getByRole("checkbox", { name: /Charisma/ })).toBeDisabled();
    expect(screen.getByText("4 boosts, each to a different attribute. 4 of 4 chosen.")).toBeInTheDocument();
  });
});

/* ── Tam, Fighter 3 → 4 (5e) ──────────────────────────────────────────────── */

const TAM = { id: "sheet-tam", version: 4, data: { name: "Tam Ridley", level: 3 } };
const ROLL = {
  id: "roll-1",
  generator: "hp_levels",
  method: "roll",
  kind: "roll",
  level: 4,
  results: [{ dice: [{ sides: 10, value: 7, dropped: false }], total: 7 }],
};
const GRAPPLER = "feat-grappler";

function tamPreview(body) {
  const hp = body.hp ?? null;
  const asi = body.choices?.asi_or_feat ?? null;
  const rolled = hp?.method === "roll";
  const fixed = hp?.method === "fixed";
  const value = rolled ? 7 : fixed ? 6 : null;
  const plus = asi?.plus ?? {};
  const total = Object.values(plus).reduce((a, b) => a + b, 0);
  const asiDone = (asi?.mode === "asi" && total === 2) || (asi?.mode === "feat" && asi.entry_id === GRAPPLER);
  return {
    from_level: 3,
    to_level: 4,
    steps: [
      {
        id: "hp",
        kind: "hp",
        label: "Hit points",
        mode: "generator",
        generator: "hp_levels",
        methods: [
          { id: "roll", kind: "roll", label: "Roll the hit die", expr: "1d@hit_die", die: 10 },
          { id: "fixed", kind: "fixed", label: "Take the fixed value", value: 6 },
        ],
        ...(rolled ? { rolled: ROLL } : {}),
        ...(value
          ? { done: true, method: hp.method, value, before: 31, after: 31 + value + 2, gain: value + 2, why: `${rolled ? "Rolled" : "Fixed"} ${value} + Con 2` }
          : { done: false, blocking: "Roll the die or take the fixed value first." }),
      },
      { id: "features", kind: "grants", label: "Class features", source: "Fighter", grants: [{ name: "Ability Score Improvement" }], done: true },
      {
        id: "asi_or_feat",
        kind: "asi_or_feat",
        label: "Improvement or feat",
        mode: asi?.mode ?? null,
        options: [
          { key: "str", label: "Strength", score: 16, max: 20 },
          { key: "dex", label: "Dexterity", score: 13, max: 20 },
          { key: "con", label: "Constitution", score: 14, max: 20 },
        ],
        ...(asiDone ? { done: true } : { done: false, blocking: "Choose an improvement or a feat first." }),
      },
      { id: "review", kind: "review", label: "What changes" },
    ],
    changes: value ? [{ path: "hp.max", label: "Hit Points", before: "31", after: String(31 + value + 2), why: `${rolled ? "Rolled" : "Fixed"} ${value} + Con 2` }] : [],
    valid: Boolean(value) && asiDone,
    missing: [],
    problems: [],
  };
}

describe("Level up · D&D 5e, Tam reaches level 4", () => {
  beforeEach(() => {
    sheets.fetchSheet.mockResolvedValue(TAM);
    sheets.previewLevelUp.mockImplementation(async (_c, _s, body) => tamPreview(body));
    sheets.rollForSheet.mockResolvedValue({ roll: ROLL, reroll_allowed: false });
    sheets.fetchLevelOptions.mockResolvedValue({ results: [
      { entry_id: GRAPPLER, name: "Grappler", kind: "feat", level: null, summary: "Grapple well.", fields: { category: "general" }, source: { pack_name: "SRD 5.2.1" }, eligible: true },
    ] });
  });
  afterEach(() => vi.clearAllMocks());

  it("rolls the class die on the server, shows the die, and the roll stands (IS-418)", async () => {
    const user = userEvent.setup();
    renderAt();
    expect(await screen.findByText(/roll the d10, or take the fixed 6/, {}, WAIT)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Roll the d10" }));
    await waitFor(() =>
      expect(sheets.rollForSheet).toHaveBeenCalledWith("c1", "sheet-tam", { generator: "hp_levels", method: "roll", level: 4, step: "hp" }),
    );
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-tam", {
        choices: {},
        hp: { method: "roll", roll_id: "roll-1" },
      }),
    );
    expect(await screen.findByText(/Rolled: \+9 HP\. Max HP 31 → 40\./)).toBeInTheDocument();
    // The die and what it came to, a space between: "7 rolled", said once.
    const said = document.querySelector(".lu__rolled");
    expect(said).toHaveTextContent(/^7\s*7 rolled$/);
    expect(said.querySelector(".dice")).toHaveAttribute("aria-hidden", "true");
    expect(said.querySelector(".dice + span")).toHaveTextContent(/^7 rolled$/);
    // Rolled: no second roll, and no taking the fixed value instead.
    expect(screen.queryByRole("button", { name: /Roll the d10/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Take 6" })).toBeNull();
  });

  it("takes the fixed value instead", async () => {
    const user = userEvent.setup();
    renderAt();
    await user.click(await screen.findByRole("button", { name: "Take 6" }, WAIT));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-tam", { choices: {}, hp: { method: "fixed" } }),
    );
    expect(await screen.findByText(/Taken: \+8 HP\. Max HP 31 → 39\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Take 6" })).toHaveAttribute("aria-pressed", "true");
  });

  it("places +2 to one score or +1 to two, or takes a feat", async () => {
    const user = userEvent.setup();
    renderAt();
    await user.click(await screen.findByRole("button", { name: "Take 6" }, WAIT));
    await user.click(await screen.findByRole("button", { name: "Next: class features" }));
    await user.click(screen.getByRole("button", { name: "Next: improvement or feat" }));
    expect(await screen.findByRole("radio", { name: "+2 to one, or +1 to two" })).toHaveAttribute("aria-checked", "true");
    await user.click(screen.getByRole("button", { name: "Raise Strength" }));
    await user.click(screen.getByRole("button", { name: "Raise Strength" }));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-tam", {
        choices: { asi_or_feat: { mode: "asi", plus: { str: 2 } } },
        hp: { method: "fixed" },
      }),
    );
    expect(screen.getByText("16 → 18")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Raise Dexterity" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getAllByText("Both points are placed.").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Lower Strength" }));
    await user.click(screen.getByRole("button", { name: "Raise Dexterity" }));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-tam", {
        choices: { asi_or_feat: { mode: "asi", plus: { str: 1, dex: 1 } } },
        hp: { method: "fixed" },
      }),
    );

    await user.click(screen.getByRole("radio", { name: "A feat from the loaded content" }));
    await user.click(await screen.findByRole("button", { name: /^Grappler/ }));
    await user.click(screen.getByRole("button", { name: "Choose Grappler" }));
    await waitFor(() =>
      expect(sheets.previewLevelUp).toHaveBeenLastCalledWith("c1", "sheet-tam", {
        choices: { asi_or_feat: { mode: "feat", entry_id: GRAPPLER } },
        hp: { method: "fixed" },
      }),
    );
    expect(sheets.fetchLevelOptions).toHaveBeenCalledWith("c1", "sheet-tam", { step: "asi_or_feat", level: 4, q: "" }, SIGNAL);
  });
});

/* ── The header: Level n is waiting ───────────────────────────────────────── */

function cue(sheet, props = {}) {
  return render(
    <MemoryRouter>
      <LevelCue sheet={sheet} to="/campaigns/c1/wiki/entry-1/sheet/level-up" {...props} />
    </MemoryRouter>,
  );
}

const ADV = { mode: "xp", xp_current: 1000, xp_next: 1000, level: 6, next_level: 7, max_level: 20, level_waiting: true };

describe("The sheet's header · Level n is waiting (IS-437)", () => {
  beforeEach(() => localStorage.clear());

  it("says Level 7 is waiting, with Level up and Not yet, once the XP reaches it", async () => {
    const user = userEvent.setup();
    cue({ id: "s1", advancement: ADV, access: { can_level: true } });
    expect(screen.getByText("Level 7 is waiting")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Level up" })).toHaveAttribute("href", "/campaigns/c1/wiki/entry-1/sheet/level-up");
    await user.click(screen.getByRole("button", { name: "Don’t approve yet" }));
    expect(screen.queryByText("Level 7 is waiting")).toBeNull();
    // Level up stays, quieter; and Not yet is remembered for that level.
    expect(screen.getByRole("link", { name: "Level up" })).toHaveClass("btn--ghost");
    expect(localStorage.getItem("qb.level.notyet.s1.7")).toBe("1");
  });

  it("gives a GM Level up at any time (a milestone campaign's GM says when)", () => {
    cue({ id: "s1", advancement: { ...ADV, mode: "milestone", level_waiting: false }, access: { can_level: true } });
    expect(screen.queryByText(/is waiting/)).toBeNull();
    expect(screen.getByRole("link", { name: "Level up" })).toBeInTheDocument();
  });

  /* A milestone campaign's GM hands the level over (D255, #1007). */
  const MILESTONE = { ...ADV, mode: "milestone", xp_current: null, xp_next: null, level: 3, next_level: 4 };
  const offerOf = (changes = {}) => ({ busy: false, give: vi.fn(), takeBack: vi.fn(), ...changes });

  it("says the same Level 4 is waiting to a milestone campaign's player once the GM has said so", async () => {
    const user = userEvent.setup();
    // The player's page has the same `offer` as anyone's; the server says it is not theirs to use.
    const offer = offerOf();
    cue({ id: "s1", advancement: MILESTONE, access: { can_level: true, can_offer_level: false } }, { playedBy: "Priya Nair", offer });
    expect(screen.getByText("Level 4 is waiting")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Level up" })).toHaveClass("btn--primary");
    expect(screen.queryByRole("button", { name: "Take it back" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Let / })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Don’t approve yet" }));
    expect(screen.queryByText("Level 4 is waiting")).toBeNull();
    expect(localStorage.getItem("qb.level.notyet.s1.4")).toBe("1");
  });

  it("shows a milestone campaign's player nothing until the GM says so", () => {
    cue({ id: "s1", advancement: { ...MILESTONE, level_waiting: false }, access: { can_level: false, can_offer_level: false } }, { offer: offerOf() });
    expect(screen.queryByText(/is waiting/)).toBeNull();
    expect(screen.queryByRole("link", { name: "Level up" })).toBeNull();
  });

  it("gives a milestone campaign's GM Let Priya level up, beside Level up", async () => {
    const user = userEvent.setup();
    const offer = offerOf();
    cue(
      { id: "s1", advancement: { ...MILESTONE, level_waiting: false }, access: { can_level: true, can_offer_level: true } },
      { playedBy: "Priya Nair", offer },
    );
    expect(screen.queryByText(/is waiting/)).toBeNull();
    // Level up is the GM's own, as before; the second choice is the quieter one.
    expect(screen.getByRole("link", { name: "Level up" })).toHaveAttribute("href", "/campaigns/c1/wiki/entry-1/sheet/level-up");
    const let_ = screen.getByRole("button", { name: "Let Priya level up" });
    expect(let_).toHaveClass("btn--ghost", "btn--sm");
    await user.click(let_);
    expect(offer.give).toHaveBeenCalledTimes(1);
    expect(offer.takeBack).not.toHaveBeenCalled();
  });

  it("says who the level is waiting for once the GM has said so, with Take it back", async () => {
    const user = userEvent.setup();
    const offer = offerOf();
    cue({ id: "s1", advancement: MILESTONE, access: { can_level: true, can_offer_level: true } }, { playedBy: "Priya Nair", offer });
    expect(screen.getByText("Level 4 is waiting for Priya")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Level up" })).toHaveClass("btn--ghost");
    expect(screen.queryByRole("button", { name: /^Let / })).toBeNull();
    // Not yet is the player's to say, not the GM's.
    expect(screen.queryByRole("button", { name: "Don’t approve yet" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Take it back" }));
    expect(offer.takeBack).toHaveBeenCalledTimes(1);
    expect(offer.give).not.toHaveBeenCalled();
  });

  it("will not send it twice while it is being said, and names nobody it can't", async () => {
    const user = userEvent.setup();
    const offer = offerOf({ busy: true });
    cue({ id: "s1", advancement: { ...MILESTONE, level_waiting: false }, access: { can_level: true, can_offer_level: true } }, { offer });
    const let_ = screen.getByRole("button", { name: "Let their player level up" });
    expect(let_).toHaveAttribute("aria-busy", "true");
    await user.click(let_);
    expect(offer.give).not.toHaveBeenCalled();
  });

  it("keeps a GM's plain Level up where there is nobody to hand the level to", () => {
    // An XP campaign, or a character nobody plays: the server says no.
    cue({ id: "s1", advancement: { ...MILESTONE, level_waiting: false }, access: { can_level: true, can_offer_level: false } }, { offer: offerOf() });
    expect(screen.getByRole("link", { name: "Level up" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows nothing to a reader who can't level, nor at the last level", () => {
    const { unmount } = cue({ id: "s1", advancement: ADV, access: { can_level: false } });
    expect(screen.queryByRole("link", { name: "Level up" })).toBeNull();
    unmount();
    cue({ id: "s1", advancement: { ...ADV, next_level: null }, access: { can_level: true } });
    expect(screen.queryByRole("link", { name: "Level up" })).toBeNull();
  });

  it("leaves XP out of the header line in a campaign that levels by milestones", () => {
    const { sheet, definition } = buildSheet("pf2e", "ossian-vale-level-6");
    const model = makeModel(sheet, definition);
    expect(identityLine(model, "Priya")).toMatch(/Level 6, 340\/1,000 XP/);
    expect(identityLine(model, "Priya", { xp: false })).toMatch(/Level 6 · /);
    expect(identityLine(model, "Priya", { xp: false })).not.toMatch(/XP/);
  });
});
