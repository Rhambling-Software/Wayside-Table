/**
 * The Foundry strip on a character's sheet (#1249): absent without a world,
 * the first send, the one-time choice (both previews), the differs banner and
 * Update from Foundry, an old module, and the closed/connected lines.
 */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FoundryStrip, POLL_FOR_MS, POLL_MS, SAYS, lineText, noteText } from "./FoundryStrip.jsx";

const api = vi.hoisted(() => ({
  fetchPageFoundrySheet: vi.fn(),
  sendCharacter: vi.fn(),
  chooseCharacterSource: vi.fn(),
  fetchCharacterDiff: vi.fn(),
  updateFromFoundry: vi.fn(),
}));
vi.mock("../../api/foundry.js", () => api);

const base = { available: true, character_id: "ch1", has_sheet: true, connected: false, waiting: false, old_module: false };
const ask = (state) => api.fetchPageFoundrySheet.mockResolvedValue({ ...base, ...state });
const draw = (props = {}) => render(<FoundryStrip campaignId="c1" entryId="e1" version={4} {...props} />);

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
});

test("nothing is drawn when the campaign has no Foundry world for this", async () => {
  api.fetchPageFoundrySheet.mockResolvedValue({ available: false });
  const { container } = draw();
  await waitFor(() => expect(api.fetchPageFoundrySheet).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

test("nothing is drawn when the read fails", async () => {
  api.fetchPageFoundrySheet.mockRejectedValue(new Error("no"));
  const { container } = draw();
  await waitFor(() => expect(api.fetchPageFoundrySheet).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

test("an unlinked character is offered Send to Foundry, and sending says it is waiting", async () => {
  ask({ state: "none", can_send: true });
  api.sendCharacter.mockResolvedValue({ command: { id: "x" }, delivery: "waiting" });
  draw();
  const send = await screen.findByRole("button", { name: SAYS.send });
  expect(screen.getByText(SAYS.sendSub)).toBeInTheDocument();
  await userEvent.click(send);
  expect(api.sendCharacter).toHaveBeenCalledWith("c1", "ch1", {});
  expect(await screen.findByText(SAYS.waiting)).toBeInTheDocument();
});

test("a refused send says why, with Try again", async () => {
  ask({ state: "none", can_send: true });
  api.sendCharacter.mockRejectedValue(new Error("Pair a Foundry world in Settings first."));
  draw();
  await userEvent.click(await screen.findByRole("button", { name: SAYS.send }));
  expect(await screen.findByText(/Pair a Foundry world/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: SAYS.retry })).toBeInTheDocument();
});

test("an old module is one line and no button", async () => {
  ask({ state: "none", can_send: true, old_module: true });
  draw();
  expect(await screen.findByText(SAYS.oldModule)).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
});

test("a pending character is asked which is right, with no Send", async () => {
  ask({ state: "pending", can_send: false, observed_at: "2026-11-24T10:00:00Z" });
  draw();
  expect(await screen.findByText(SAYS.chooseTitle(null))).toBeInTheDocument();
  expect(SAYS.chooseTitle("Ossian Vale")).toBe(
    "Ossian Vale is in Foundry as well, and the 2 versions may differ. Which version should Wayside Table use?",
  );
  expect(screen.getByRole("button", { name: SAYS.useMine })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: SAYS.useTheirs })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: SAYS.send })).toBeNull();
});

test("Foundry's version comes first and is the recommended one (D374)", async () => {
  ask({ state: "pending", can_send: false });
  draw();
  const theirs = await screen.findByRole("button", { name: SAYS.useTheirs });
  const mine = screen.getByRole("button", { name: SAYS.useMine });
  expect(theirs.compareDocumentPosition(mine) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByText(SAYS.recommended)).toBeInTheDocument();
});

test("a change made here waits while Foundry's build differs (D374)", async () => {
  ask({ state: "differs", can_send: true, connected: true, held: true, differs: { count: 1, summary: ["Level 3 → 4"] } });
  draw();
  expect(await screen.findByText(SAYS.held)).toBeInTheDocument();
  expect(SAYS.held).toBe("Waiting: Foundry has changes to look at first.");
});

test("no waiting line when nothing is held", async () => {
  ask({ state: "differs", can_send: true, connected: true, differs: { count: 1, summary: ["Level 3 → 4"] } });
  draw();
  expect(await screen.findByText(SAYS.differs)).toBeInTheDocument();
  expect(screen.queryByText(SAYS.held)).toBeNull();
});

test("use Wayside Table's sheet: the preview lists what Foundry will change, then confirms", async () => {
  ask({ state: "pending", can_send: false });
  api.chooseCharacterSource
    .mockResolvedValueOnce({ choice: "quest_board", committed: false, lines: [{ kind: "value", path: "level", from: 3, to: 5 }, { kind: "added", field: "feats", name: "Toughness" }] })
    .mockResolvedValueOnce({ choice: "quest_board", committed: true, lines: [] });
  draw();
  await userEvent.click(await screen.findByRole("button", { name: SAYS.useMine }));
  expect(await screen.findByText(SAYS.willChange)).toBeInTheDocument();
  expect(screen.getByText("Level: 3 → 5")).toBeInTheDocument();
  expect(screen.getByText("Feats added: Toughness")).toBeInTheDocument();
  expect(api.chooseCharacterSource).toHaveBeenCalledWith("c1", "ch1", { choice: "quest_board", confirm: false, expected_version: 4 });
  ask({ state: "linked", can_send: true });
  await userEvent.click(screen.getByRole("button", { name: SAYS.confirm }));
  expect(api.chooseCharacterSource).toHaveBeenLastCalledWith("c1", "ch1", { choice: "quest_board", confirm: true, expected_version: 4 });
  expect(await screen.findByText(/In Foundry/)).toBeInTheDocument();
});

test("use Foundry's character: previews, then hands the new sheet to the page", async () => {
  ask({ state: "pending", can_send: false });
  const onSheet = vi.fn();
  api.chooseCharacterSource
    .mockResolvedValueOnce({ committed: false, changes: [{ path: "level", from: 3, to: 5 }] })
    .mockResolvedValueOnce({ committed: true, sheet: { id: "s1", version: 5 } });
  draw({ onSheet });
  await userEvent.click(await screen.findByRole("button", { name: SAYS.useTheirs }));
  expect(await screen.findByText("Level: 3 → 5")).toBeInTheDocument();
  ask({ state: "linked", can_send: true });
  await userEvent.click(screen.getByRole("button", { name: SAYS.confirm }));
  await waitFor(() => expect(onSheet).toHaveBeenCalledWith({ committed: true, sheet: { id: "s1", version: 5 } }));
});

test("a character with no sheet can only be made from Foundry's", async () => {
  ask({ state: "pending", can_send: false, has_sheet: false });
  draw();
  expect(await screen.findByRole("button", { name: SAYS.makeFromFoundry })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: SAYS.useMine })).toBeNull();
});

test("a linked character: when it was last heard, and Send again", async () => {
  ask({ state: "linked", can_send: true, play_at: new Date(Date.now() - 5 * 60_000).toISOString(), connected: true });
  draw();
  expect(await screen.findByText(/In Foundry/)).toBeInTheDocument();
  expect(screen.getByText(/From Foundry,/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: SAYS.sendAgain })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: SAYS.send })).toBeNull();
  expect(screen.getByText(SAYS.controlsLocked)).toBeInTheDocument();
});

test("with the world closed the controls say Foundry will replace them", async () => {
  ask({ state: "linked", can_send: true, connected: false });
  draw();
  expect(await screen.findByText(SAYS.controlsClosed)).toBeInTheDocument();
  expect(screen.queryByText(SAYS.controlsLocked)).toBeNull();
});

test("the build differs: a banner with the summary, the list, and Update from Foundry", async () => {
  ask({ state: "differs", can_send: true, differs: { count: 3, summary: ["Level 5 → 6", "2 feats added"] } });
  const onSheet = vi.fn();
  api.fetchCharacterDiff.mockResolvedValue({ hash: "h1", lines: [{ kind: "value", path: "level", from: 5, to: 6 }, { kind: "added", field: "feats", name: "Mercy" }] });
  api.updateFromFoundry.mockResolvedValue({ committed: true, sheet: { id: "s1", version: 5 } });
  draw({ onSheet });
  expect(await screen.findByText(SAYS.differs)).toBeInTheDocument();
  expect(screen.getByText("Level 5 → 6 · 2 feats added")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: SAYS.seeDiff }));
  expect(await screen.findByText("Feats added: Mercy")).toBeInTheDocument();
  ask({ state: "linked", can_send: true });
  await userEvent.click(screen.getByRole("button", { name: SAYS.update }));
  expect(api.updateFromFoundry).toHaveBeenCalledWith("c1", "ch1", { confirm: true, expected_version: 4, expected_hash: "h1" });
  await waitFor(() => expect(onSheet).toHaveBeenCalled());
  expect(await screen.findByText(SAYS.updated)).toBeInTheDocument();
  expect(screen.queryByText(SAYS.differs)).toBeNull();
});

test("an update the server refuses shows the reason and reloads", async () => {
  ask({ state: "differs", can_send: true, differs: { count: 1, summary: ["Level 5 → 6"] } });
  api.updateFromFoundry.mockRejectedValue(new Error("Foundry’s build changed. Look at what’s different again."));
  draw();
  await userEvent.click(await screen.findByRole("button", { name: SAYS.update }));
  expect(await screen.findByText(/build changed/)).toBeInTheDocument();
  expect(api.fetchPageFoundrySheet).toHaveBeenCalledTimes(2);
});

test("lines read as a person would say them", () => {
  expect(lineText({ kind: "value", path: "skills.athletics.rank", from: 1, to: 2 })).toBe("Athletics: Trained → Expert");
  expect(lineText({ kind: "value", path: "saves.reflex.rank", from: 0, to: 3 })).toBe("Reflex save: Untrained → Master");
  expect(lineText({ kind: "value", path: "class_dc.rank", from: null, to: 1 })).toBe("Class DC: none → Trained");
  expect(lineText({ kind: "value", path: "ancestry.hp", from: null, to: 8 })).toBe("Ancestry hit points: none → 8");
  expect(lineText({ kind: "value", path: "abilities.cha.mod", from: 0, to: 3 })).toBe("Charisma: 0 → 3");
  expect(lineText({ kind: "value", path: "proficiency.light.rank", from: 0, to: 1 })).toBe("Light armor: Untrained → Trained");
  expect(lineText({ kind: "value", path: "proficiency.martial.rank", from: 1, to: 2 })).toBe("Martial weapons: Trained → Expert");
  expect(lineText({ kind: "value", path: "class.key_attribute", from: "str", to: "dex" })).toBe("Key attribute: str → dex");
  expect(lineText({ kind: "removed", field: "inventory", name: "Scale Mail" })).toBe("Items removed: Scale Mail");
  expect(lineText({ kind: "lore", name: "Witch Cult", from: null, to: 1 })).toBe("Lore Witch Cult: none → 1");
});

test("the preview's notes say what Keep Wayside Table's leaves as it is", async () => {
  ask({ state: "pending", can_send: false });
  api.chooseCharacterSource.mockResolvedValueOnce({
    choice: "quest_board",
    committed: false,
    lines: [{ kind: "value", path: "level", from: 3, to: 5 }],
    notes: ["abilities", "kept:class", "kept_items", "nonsense"],
  });
  draw();
  await userEvent.click(await screen.findByRole("button", { name: SAYS.useMine }));
  expect(await screen.findByText(SAYS.notes.abilities)).toBeInTheDocument();
  expect(screen.getByText(SAYS.notes.kept("class"))).toBeInTheDocument();
  expect(screen.getByText(SAYS.notes.kept_items)).toBeInTheDocument();
  expect(noteText("nonsense")).toBe("");
});

test("what a send couldn't find in Foundry's compendium is listed", async () => {
  ask({ state: "linked", can_send: true, connected: true, report: [{ kind: "skipped", name: "Homebrew Feat" }, { kind: "differs", path: "level" }, { kind: "skipped", name: "Lucky Charm" }] });
  draw();
  expect(await screen.findByText(SAYS.notSent("Homebrew Feat, Lucky Charm"))).toBeInTheDocument();
});

test("a D&D send says what came from the other rules and which hit points were averaged", async () => {
  ask({
    state: "linked",
    can_send: true,
    connected: true,
    report: [
      { kind: "other_edition", rules: "2014", names: ["Longbow", "Goodberry"] },
      { kind: "hp_average", levels: [3, 4, 5] },
    ],
  });
  draw();
  expect(await screen.findByText(SAYS.otherEdition("2014", "Longbow, Goodberry"))).toBeInTheDocument();
  expect(screen.getByText("Hit points for levels 3, 4 and 5 used the class average.")).toBeInTheDocument();
  expect(SAYS.hpAverage([2])).toBe("Hit points for level 2 used the class average.");
});

test("a character with two classes in Foundry is told where its levels are set", async () => {
  ask({ state: "linked", can_send: true, connected: true, report: [{ kind: "multiclass" }] });
  draw();
  expect(await screen.findByText(SAYS.multiclass)).toBeInTheDocument();
});

test("D&D lines read as a person would say them", () => {
  expect(lineText({ kind: "value", path: "abilities.dex.score", from: 14, to: 16 })).toBe("Dexterity: 14 → 16");
  expect(lineText({ kind: "value", path: "abilities.dex.save_prof", from: false, to: true })).toBe("Dexterity saving throw: Not proficient → Proficient");
  expect(lineText({ kind: "value", path: "skills.sleight_of_hand.prof", from: "none", to: "expertise" })).toBe("Sleight of hand: None → Expertise");
  expect(lineText({ kind: "added", field: "species", name: "Human" })).toBe("Species added: Human");
  expect(noteText("kept:species")).toBe(SAYS.notes.kept("species"));
});

test("a Honey Heist hat Foundry has no key for is said, and the diff reads in the sheet's words", async () => {
  ask({ state: "linked", can_send: true, connected: true, report: [{ kind: "hat_not_sent", text: "A flat cap" }] });
  draw();
  expect(await screen.findByText(SAYS.hatNotSent("A flat cap"))).toBeInTheDocument();
  expect(lineText({ kind: "value", path: "kind", from: "Grizzly", to: "Honey badger" })).toBe("Kind of bear: Grizzly → Honey badger");
  expect(lineText({ kind: "value", path: "role", from: "Muscle", to: "Face" })).toBe("Role in the heist: Muscle → Face");
  expect(lineText({ kind: "value", path: "bear", from: 3, to: 5 })).toBe("Bear: 3 → 5");
});

test("a send waiting while the world is open doesn't say it waits for a GM", async () => {
  ask({ state: "linked", can_send: true, connected: true, waiting: true });
  draw();
  expect(await screen.findByText(/In Foundry/)).toBeInTheDocument();
  expect(screen.queryByText(SAYS.waiting)).toBeNull();
});

test("a send with nothing new says Foundry already has it", async () => {
  ask({ state: "linked", can_send: true, connected: true });
  api.sendCharacter.mockResolvedValue({ command: null, delivery: "unchanged" });
  draw();
  await userEvent.click(await screen.findByRole("button", { name: SAYS.sendAgain }));
  expect(await screen.findByText(SAYS.unchanged)).toBeInTheDocument();
  expect(screen.queryByText(SAYS.sent)).toBeNull();
});

describe("Try again repeats what failed (#1747)", () => {
  const differs = { state: "differs", can_send: true, connected: true, differs: { count: 1, summary: ["Level 3 to 4"] } };

  test("a failed Update from Foundry is tried again as an update, never a send", async () => {
    ask(differs);
    api.updateFromFoundry.mockRejectedValueOnce(new Error("Wayside Table didn't answer.")).mockResolvedValue({ sheet: { version: 5 } });
    const onSheet = vi.fn();
    draw({ onSheet });
    await userEvent.click(await screen.findByRole("button", { name: SAYS.update }));
    await userEvent.click(await screen.findByRole("button", { name: SAYS.retry }));
    await waitFor(() => expect(onSheet).toHaveBeenCalledWith({ sheet: { version: 5 } }));
    expect(api.updateFromFoundry).toHaveBeenCalledTimes(2);
    expect(api.sendCharacter).not.toHaveBeenCalled();
    expect(screen.queryByText(/didn't answer/)).toBeNull();
  });

  test("the error stays when the page can't be read again either", async () => {
    ask(differs);
    api.updateFromFoundry.mockRejectedValue(new Error("Wayside Table didn't answer."));
    draw();
    const button = await screen.findByRole("button", { name: SAYS.update });
    api.fetchPageFoundrySheet.mockRejectedValue(new Error("Wayside Table didn't answer."));
    await userEvent.click(button);
    expect(await screen.findByRole("button", { name: SAYS.retry })).toBeEnabled();
  });

  test("a build that changed since it was looked at is not taken by Try again", async () => {
    ask(differs);
    api.fetchCharacterDiff.mockResolvedValue({ hash: "h1", lines: [{ kind: "added", field: "feats", name: "Toughness" }] });
    api.updateFromFoundry.mockRejectedValue(Object.assign(new Error("Foundry's build changed. Look at what's different again."), { status: 409 }));
    draw();
    await userEvent.click(await screen.findByRole("button", { name: SAYS.seeDiff }));
    await screen.findByText(/Toughness/);
    await userEvent.click(screen.getByRole("button", { name: SAYS.update }));
    await screen.findByText(/build changed/);
    expect(screen.queryByRole("button", { name: SAYS.retry })).toBeNull();
    expect(screen.queryByText(/Toughness/)).toBeNull();
    expect(screen.getByRole("button", { name: SAYS.seeDiff })).toBeEnabled();
  });

  test("a list that failed to load is asked for again", async () => {
    ask(differs);
    api.fetchCharacterDiff.mockRejectedValueOnce(new Error("Wayside Table didn't answer.")).mockResolvedValue({ hash: "h1", lines: [{ kind: "added", field: "feats", name: "Toughness" }] });
    draw();
    await userEvent.click(await screen.findByRole("button", { name: SAYS.seeDiff }));
    await userEvent.click(await screen.findByRole("button", { name: SAYS.retry }));
    expect(await screen.findByText(/Toughness/)).toBeInTheDocument();
    expect(api.sendCharacter).not.toHaveBeenCalled();
  });
});

describe("a send nobody answers (#1747)", () => {
  afterEach(() => vi.useRealTimers());
  const pass = async (ms) => {
    for (let t = 0; t < ms; t += POLL_MS) await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
  };

  test("after 30 s the strip says so and offers to check again", async () => {
    vi.useFakeTimers();
    ask({ state: "linked", can_send: true, connected: true, waiting: true });
    draw();
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByRole("button", { name: SAYS.sending })).toBeDisabled();
    expect(screen.queryByText(SAYS.noAnswer)).toBeNull();
    await pass(POLL_FOR_MS);
    expect(screen.getByText(SAYS.noAnswer)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: SAYS.sending })).toBeNull();
    const asked = api.fetchPageFoundrySheet.mock.calls.length;
    await pass(POLL_FOR_MS);
    expect(api.fetchPageFoundrySheet).toHaveBeenCalledTimes(asked);

    fireEvent.click(screen.getByRole("button", { name: SAYS.checkAgain }));
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.queryByText(SAYS.noAnswer)).toBeNull();
    ask({ state: "linked", can_send: true, connected: true, waiting: false });
    await pass(POLL_MS);
    expect(screen.getByRole("button", { name: SAYS.sendAgain })).toBeEnabled();
    expect(screen.queryByRole("button", { name: SAYS.checkAgain })).toBeNull();
  });
});

test("says when Foundry isn’t keeping this character up to date (#1776)", async () => {
  ask({ state: "linked", can_send: true, connected: true, watched: true, in_world: false });
  const { unmount } = draw();
  expect(await screen.findByText(SAYS.notInWorld)).toBeInTheDocument();
  expect(screen.queryByText(SAYS.controlsLocked)).toBeNull();
  unmount();
  ask({ state: "linked", can_send: true, connected: true, watched: false, in_world: true });
  draw();
  expect(await screen.findByText(SAYS.notWatched)).toBeInTheDocument();
});
