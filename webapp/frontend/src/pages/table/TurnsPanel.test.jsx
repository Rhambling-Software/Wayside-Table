import { render, screen, within } from "@testing-library/react";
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

  it("says what the server said when a change does not go through", async () => {
    await open(FIGHT);
    api.nextTurn.mockRejectedValue(new ApiError("Foundry is running this fight. Change it in Foundry.", 409));
    await userEvent.click(screen.getByRole("button", { name: "Next turn" }));
    expect(await screen.findByText(/Change it in Foundry/)).toBeInTheDocument();
  });
});
