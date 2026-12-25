import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TurnsPanel } from "./TurnsPanel.jsx";
import * as api from "../../api/turns.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/turns.js", () => ({
  fetchTurns: vi.fn(),
  startFight: vi.fn(),
  saveFight: vi.fn(),
  nextTurn: vi.fn(),
  endFight: vi.fn(),
}));

const entry = (id, name, o = {}) => ({ id, name, initiative: null, hidden: false, kind: "character", ...o });
const FIGHT = {
  active: true,
  source: "quest_board",
  round: 3,
  current: "ossian",
  entries: [
    entry("ossian", "Ossian Vale", { initiative: 18 }),
    entry("wren", "Wren Halloway", { initiative: 15 }),
    entry("adder", "Blackfen adder", { initiative: 11, kind: "creature", hidden: true }),
  ],
};
const CARDS = [
  {
    id: "c-adder",
    card_kind: "lore",
    snapshot: { kind: "lore", title: "Blackfen adder", summary: "" },
  },
];

const open = async (fight, cards = CARDS) => {
  api.fetchTurns.mockResolvedValue(fight);
  const onClose = vi.fn();
  render(<TurnsPanel sessionId="s-14" cards={cards} onClose={onClose} />);
  await screen.findByText(/No fight is running|Round \d/);
  return onClose;
};

beforeEach(() => vi.resetAllMocks());

describe("the turns panel", () => {
  it("starts a fight when none runs", async () => {
    await open({ active: false });
    api.startFight.mockResolvedValue({ ...FIGHT, round: 1 });
    await userEvent.click(screen.getByRole("button", { name: "Start a fight" }));
    expect(api.startFight).toHaveBeenCalledWith("s-14");
    expect(await screen.findByText(/Round 1/)).toBeInTheDocument();
  });

  it("shows the round, the rows and marks the current one in words", async () => {
    await open(FIGHT);
    expect(screen.getByText(/Round 3/)).toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: "Turn order" })).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveAttribute("aria-current", "true");
    expect(rows[0]).toHaveTextContent("Current turn: Ossian Vale");
    expect(rows[1]).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("button", { name: "Next turn" })).toBeInTheDocument();
    // A character has no Hidden toggle.
    expect(screen.queryByRole("button", { name: /: Ossian Vale/ })).not.toBeInTheDocument();
  });

  it("sets an initiative when the field is left", async () => {
    await open(FIGHT);
    api.saveFight.mockResolvedValue(FIGHT);
    const field = screen.getByLabelText("Initiative for Wren Halloway");
    await userEvent.clear(field);
    await userEvent.type(field, "20");
    await userEvent.tab();
    expect(api.saveFight).toHaveBeenCalledTimes(1);
    const [, body] = api.saveFight.mock.calls[0];
    expect(body.round).toBe(3);
    expect(body.current).toBe("ossian");
    expect(body.entries.find((e) => e.id === "wren").initiative).toBe(20);
  });

  it("does not save an initiative that did not change", async () => {
    await open(FIGHT);
    await userEvent.click(screen.getByLabelText("Initiative for Wren Halloway"));
    await userEvent.tab();
    expect(api.saveFight).not.toHaveBeenCalled();
  });

  it("goes to the next turn", async () => {
    await open(FIGHT);
    api.nextTurn.mockResolvedValue({ ...FIGHT, current: "wren" });
    await userEvent.click(screen.getByRole("button", { name: "Next turn" }));
    expect(api.nextTurn).toHaveBeenCalledWith("s-14");
    const rows = within(screen.getByRole("list", { name: "Turn order" })).getAllByRole("listitem");
    expect(await within(rows[1]).findByText(/Current turn:/)).toBeInTheDocument();
  });

  it("hides and shows a creature", async () => {
    await open(FIGHT);
    api.saveFight.mockResolvedValue(FIGHT);
    const toggle = screen.getByRole("button", { name: "Hidden from the screen: Blackfen adder" });
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(toggle);
    const [, body] = api.saveFight.mock.calls[0];
    expect(body.entries.find((e) => e.id === "adder").hidden).toBe(false);
  });

  it("removes a row", async () => {
    await open(FIGHT);
    api.saveFight.mockResolvedValue({ ...FIGHT, entries: FIGHT.entries.slice(0, 2) });
    await userEvent.click(screen.getByRole("button", { name: "Remove Blackfen adder" }));
    expect(api.saveFight.mock.calls[0][1].entries.map((e) => e.id)).toEqual(["ossian", "wren"]);
  });

  it("moves the keyboard to the next row's Remove, and keeps the toggle's name fixed (#1735)", async () => {
    await open(FIGHT);
    const wren = screen.getByRole("button", { name: "Remove Wren Halloway" });
    api.saveFight.mockResolvedValue({ ...FIGHT, entries: [FIGHT.entries[0], { ...FIGHT.entries[2], hidden: false }] });
    await userEvent.click(wren);
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove Blackfen adder" })).toHaveFocus());
    expect(screen.getByRole("button", { name: "Hidden from the screen: Blackfen adder" })).toHaveAttribute("aria-pressed", "false");
  });

  it("adds a shelf card as a creature, and a bare name", async () => {
    await open(FIGHT);
    api.saveFight.mockResolvedValue(FIGHT);
    await userEvent.click(screen.getByRole("button", { name: "Add from the shelf" }));
    await userEvent.click(screen.getByRole("button", { name: "Blackfen adder" }));
    let added = api.saveFight.mock.calls[0][1].entries.at(-1);
    expect(added).toMatchObject({ name: "Blackfen adder", kind: "creature", hidden: true, initiative: null });
    expect(added.id).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Add a name" }));
    await userEvent.type(screen.getByLabelText("Name"), "Ferryman");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    added = api.saveFight.mock.calls[1][1].entries.at(-1);
    expect(added).toMatchObject({ name: "Ferryman", kind: "name" });
  });

  it("says so when the shelf has nothing to add", async () => {
    await open(FIGHT, []);
    await userEvent.click(screen.getByRole("button", { name: "Add from the shelf" }));
    expect(screen.getByText("Nothing on the shelf to add.")).toBeInTheDocument();
  });

  it("asks before ending the fight", async () => {
    await open(FIGHT);
    api.endFight.mockResolvedValue(null);
    await userEvent.click(screen.getByRole("button", { name: "End the fight" }));
    expect(api.endFight).not.toHaveBeenCalled();
    const ask = await screen.findByRole("dialog", { name: "End the fight?" });
    await userEvent.click(within(ask).getByRole("button", { name: "End the fight" }));
    expect(api.endFight).toHaveBeenCalledWith("s-14");
    expect(await screen.findByText("No fight is running.")).toBeInTheDocument();
  });

  it("is read only while Foundry runs the fight", async () => {
    await open({ ...FIGHT, source: "foundry" });
    expect(screen.getByText("Foundry is running this fight.")).toBeInTheDocument();
    for (const name of [/Next turn/, /Remove/, /Add from the shelf/, /Add a name/, /End the fight/, /Hidden from the screen/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByLabelText(/Initiative for/)).not.toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Turn order" })).toHaveTextContent("Ossian Vale");
  });

  it("tells the GM when Foundry keeps a creature's name from the players", async () => {
    const entries = [
      entry("a", "The Duke", { kind: "creature", name_hidden: true }),
      entry("b", "Stirge", { kind: "creature", hidden: true, name_hidden: true }),
      entry("c", "Guard", { kind: "creature", name_hidden: false }),
    ];
    await open({ ...FIGHT, source: "foundry", current: "a", entries });
    const rows = within(screen.getByRole("list", { name: "Turn order" })).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent(/The Duke.*Name hidden/);
    expect(within(rows[1]).getByText("Hidden")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Shown")).toBeInTheDocument();
  });

  /** A server that does what PUT does: replaces the fight, and refuses an old one. */
  const server = (start) => {
    const s = { fight: { ...start, updated_at: "v1" }, n: 1 };
    s.write = (body) => {
      s.fight = { ...s.fight, ...body, updated_at: `v${++s.n}` };
      delete s.fight.expected_updated_at;
      return s.fight;
    };
    s.value = (id) => s.fight.entries.find((e) => e.id === id)?.initiative;
    api.saveFight.mockImplementation(async (_s, body) => {
      if (body.expected_updated_at !== s.fight.updated_at) throw new ApiError("Someone else changed the turns just now. Try again.", 409);
      return s.write(body);
    });
    return s;
  };
  const type = async (label, text) => {
    const field = screen.getByLabelText(label);
    await userEvent.clear(field);
    await userEvent.type(field, text);
  };

  it("keeps two initiatives typed one straight after the other", async () => {
    const s = server(FIGHT);
    await open(s.fight);
    const answers = [];
    api.saveFight.mockImplementation((_s, body) => new Promise((r) => answers.push(() => r(s.write(body)))));
    await type("Initiative for Wren Halloway", "20");
    await type("Initiative for Blackfen adder", "12");
    await userEvent.tab();
    // The second waits for the first, and is made from its answer.
    expect(answers).toHaveLength(1);
    await act(async () => answers[0]());
    await waitFor(() => expect(answers).toHaveLength(2));
    await act(async () => answers[1]());
    expect([s.value("wren"), s.value("adder")]).toEqual([20, 12]);
    expect(api.saveFight.mock.calls.map((c) => c[1].expected_updated_at)).toEqual(["v1", "v2"]);
  });

  it("makes the edit again when another GM changed the fight first", async () => {
    const s = server(FIGHT);
    await open(s.fight);
    s.write({ entries: s.fight.entries.map((e) => (e.id === "adder" ? { ...e, initiative: 3 } : e)) });
    api.fetchTurns.mockImplementation(async () => s.fight);
    await type("Initiative for Wren Halloway", "20");
    await userEvent.tab();
    await waitFor(() => expect(s.value("wren")).toBe(20));
    expect(s.value("adder")).toBe(3);
    expect(screen.queryByText("That didn’t go through")).not.toBeInTheDocument();
  });

  it("says so, once, when the refusal is not about a newer fight", async () => {
    await open({ ...FIGHT, updated_at: "v1" });
    api.saveFight.mockRejectedValue(new ApiError("Turns need a confirmed session.", 409));
    await userEvent.click(screen.getByRole("button", { name: "Remove Wren Halloway" }));
    expect(await screen.findByText("Turns need a confirmed session.")).toBeInTheDocument();
    expect(api.saveFight).toHaveBeenCalledTimes(1);
  });

  it("goes to the next turn from the initiative just typed", async () => {
    const s = server(FIGHT);
    await open(s.fight);
    api.nextTurn.mockImplementation(async () => s.write({ current: "wren" }));
    await type("Initiative for Wren Halloway", "20");
    await userEvent.click(screen.getByRole("button", { name: "Next turn" }));
    await waitFor(() => expect(s.fight.current).toBe("wren"));
    expect(s.value("wren")).toBe(20);
  });

  it.each([
    ["ossian", "Ossian Vale", "wren", 3],
    ["adder", "Blackfen adder", "ossian", 4],
  ])("passes the turn on when the row whose turn it is goes (%s)", async (id, name, next, round) => {
    const s = server({ ...FIGHT, current: id });
    await open(s.fight);
    await userEvent.click(screen.getByRole("button", { name: `Remove ${name}` }));
    await waitFor(() => expect(s.fight).toMatchObject({ current: next, round }));
  });

  it("says what the server said when a change does not go through", async () => {
    await open(FIGHT);
    api.nextTurn.mockRejectedValue(new ApiError("Foundry is running this fight. Change it in Foundry.", 409));
    await userEvent.click(screen.getByRole("button", { name: "Next turn" }));
    expect(await screen.findByText(/Change it in Foundry/)).toBeInTheDocument();
  });
});
