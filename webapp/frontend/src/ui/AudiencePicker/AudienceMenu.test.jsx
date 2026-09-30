import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { AudienceControl, AudienceMenu, AudiencePill } from "./AudienceMenu.jsx";
import { alwaysIncluded, audiencePhrase, audienceText, sameAudience, toWire } from "./audience.js";

const DANA = { user_id: "d", name: "Dana" };
const TOMAS_GM = { user_id: "t", name: "Tomás" };
const PRIYA = { user_id: "p", name: "Priya" };
const PLAYERS = [
  { user_id: "p", name: "Priya", character: { character_id: "cp", name: "Ossian Vale" } },
  { user_id: "m", name: "Marcus", character: { character_id: "cm", name: "Wren Halloway" } },
  { user_id: "i", name: "Ines", character: { character_id: "ci", name: "Nix Tallow" } },
];
const roster = (me, gms = [DANA]) => ({
  me,
  total: 4,
  gms,
  players: PLAYERS,
  characters: PLAYERS.map((p) => ({
    character_id: p.character.character_id,
    name: p.character.name,
    played_by: { user_id: p.user_id, name: p.name },
  })),
  outsideParty: ["Dana"],
});
const aud = (kind, over = {}) => ({ kind, people: [], by: "players", gms: [DANA], ...over });

describe("audienceText (T10(b), D174: never a GM's name)", () => {
  it("says the wide ones in the drawing's words", () => {
    expect(audienceText(aud("table"))).toBe("Everyone at the table");
    expect(audienceText(aud("party"))).toBe("The party");
    expect(audienceText(aud("gm"))).toBe("GMs only");
  });

  it("never names the GM to the player who chose it, and names the player to the GM", () => {
    const mine = aud("mine", { user: PRIYA });
    expect(audienceText(mine, { me: "p" })).toBe("Just you and the GM");
    expect(audienceText(mine, { me: "d" })).toBe("Priya and you");
  });

  it("says “the GMs” with two GMs, and still with more than two — one GM only with one", () => {
    expect(audienceText(aud("mine", { user: PRIYA, gms: [DANA, TOMAS_GM] }), { me: "p" })).toBe(
      "Just you and the GMs",
    );
    expect(
      audienceText(aud("mine", { user: PRIYA, gms: [DANA, TOMAS_GM, { user_id: "o", name: "Odile" }] }), {
        me: "p",
      }),
    ).toBe("Just you and the GMs");
  });

  it("a co-GM reading a colleague's audience reads “you” for themself, never the other's name", () => {
    // Dana and Tomás both GM; Tomás reads a thread chosen for other players.
    const chosen = aud("chosen", { people: [{ user_id: "m", name: "Marcus" }], gms: [DANA, TOMAS_GM] });
    expect(audienceText(chosen, { me: "t" })).toBe("Marcus, you and the GM");
  });

  it("lists chosen people with “you” last, and the GM after that", () => {
    const chosen = aud("chosen", { people: [{ user_id: "t2", name: "Tomás" }, { user_id: "i", name: "Ines" }] });
    expect(audienceText(chosen, { me: "d" })).toBe("Tomás, Ines and you");
    expect(audienceText(chosen, { me: "i" })).toBe("Tomás, you and the GM");
  });

  it("lower-cases the generic ones mid-sentence and leaves names alone", () => {
    expect(audiencePhrase(aud("party"))).toBe("the party");
    expect(audiencePhrase(aud("mine", { user: PRIYA }), { me: "p" })).toBe("just you and the GM");
    expect(audiencePhrase(aud("mine", { user: PRIYA }), { me: "d" })).toBe("Priya and you");
  });

  it("says who is always included, one GM or more, never by name", () => {
    expect(alwaysIncluded([DANA])).toBe("The GM is always included.");
    expect(alwaysIncluded([DANA, TOMAS_GM])).toBe("The GMs are always included.");
  });

  it("sends only ids, and compares by who", () => {
    const a = aud("chosen", { people: [{ user_id: "m", name: "Marcus" }, { character_id: "ci", name: "Nix" }] });
    expect(toWire(a)).toEqual({ kind: "chosen", people: [{ user_id: "m" }, { character_id: "ci" }], by: "players" });
    expect(toWire(aud("party"))).toEqual({ kind: "party" });
    expect(sameAudience(a, { ...a, people: [...a.people].reverse() })).toBe(true);
    expect(sameAudience(a, aud("chosen"))).toBe(false);
  });
});

describe("AudiencePill", () => {
  it("says who can see it, with the narrow ones in the GM tint, never a GM's name", () => {
    render(<AudiencePill audience={aud("mine", { user: PRIYA })} me="p" />);
    const pill = screen.getByText("Just you and the GM").closest(".audpill");
    expect(pill).toHaveClass("audpill--mine");
    expect(pill).toHaveTextContent("Who can see it: Just you and the GM");
  });
});

describe("AudienceMenu", () => {
  it("gives a player four choices, the narrow one never naming the GM", () => {
    render(<AudienceMenu value={aud("mine", { user: PRIYA })} roster={roster(PRIYA)} />);
    const dialog = screen.getByRole("dialog", { name: "Who can see this" });
    const radios = within(dialog).getAllByRole("radio");
    expect(radios).toHaveLength(4);
    expect(within(dialog).getByRole("radio", { name: /Just you and the GM/ })).toBeChecked();
    expect(within(dialog).queryByRole("radio", { name: /GMs only/ })).not.toBeInTheDocument();
    expect(dialog).toHaveTextContent("The GM is always included.");
  });

  it("gives a GM GMs only in place of just-you", () => {
    render(<AudienceMenu gm value={aud("table")} roster={roster(DANA)} />);
    expect(screen.getByRole("radio", { name: /GMs only/ })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Just you/ })).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Everyone at the table/ })).toHaveAccessibleName(
      /All four of you/,
    );
  });

  it("lists players first for a note, and never the player writing", async () => {
    function Host() {
      const [v, setV] = useState(aud("chosen"));
      return <AudienceMenu value={v} onChange={setV} roster={roster(PRIYA)} use="note" />;
    }
    render(<Host />);
    expect(screen.getByText("A note for fewer people")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Players" })).toBeChecked();
    expect(screen.queryByRole("checkbox", { name: /Priya/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: /Marcus/ }));
    expect(screen.getByRole("checkbox", { name: /Marcus/ })).toBeChecked();
    await userEvent.click(screen.getByRole("radio", { name: "Characters" }));
    expect(screen.getByRole("checkbox", { name: /Ossian Vale played by Priya/ })).not.toBeChecked();
    expect(screen.queryByRole("checkbox", { name: /^Marcus/ })).not.toBeInTheDocument();
  });

  it("lists characters first for an article (IS-126)", () => {
    render(<AudienceMenu gm use="article" value={aud("chosen", { by: "characters" })} roster={roster(DANA)} />);
    expect(screen.getByRole("radio", { name: "Characters" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /Nix Tallow played by Ines/ })).toBeInTheDocument();
  });
});

describe("AudienceControl", () => {
  function Host({ start = aud("mine", { user: PRIYA }), onDone = () => {}, me = PRIYA, gm = false }) {
    const [v, setV] = useState(start);
    return (
      <form onSubmit={(e) => e.preventDefault()}>
        <button type="button">Before</button>
        <AudienceControl value={v} onChange={setV} onDone={onDone} roster={roster(me)} gm={gm} />
        <label>
          <input type="checkbox" /> Send it to them on Discord
        </label>
      </form>
    );
  }

  it("closes on the click past it, not the press, so the click still lands (#918)", async () => {
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: /Who can see this/ }));
    await userEvent.click(screen.getByRole("radio", { name: /Chosen people/ }));
    const discord = screen.getByRole("checkbox", { name: "Send it to them on Discord" });
    // A press alone leaves it open: closing here is what moved a dialog's
    // layout out from under the release.
    fireEvent.mouseDown(discord);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await userEvent.click(discord);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(discord).toBeChecked();
  });

  it("is a button that says it opens a dialog, and what it chooses", () => {
    render(<Host />);
    const pill = screen.getByRole("button", { name: "Who can see this: Just you and the GM" });
    expect(pill).toHaveAttribute("aria-haspopup", "dialog");
    expect(pill).toHaveAttribute("aria-expanded", "false");
  });

  it("opens on the current choice, and Escape closes it back onto the pill", async () => {
    const onDone = vi.fn();
    render(<Host onDone={onDone} />);
    const pill = screen.getByRole("button", { name: /Who can see this/ });
    await userEvent.click(pill);
    expect(pill).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("radio", { name: /Just you and the GM/ })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(pill).toHaveFocus();
    expect(onDone).toHaveBeenCalledWith(expect.objectContaining({ kind: "mine" }));
  });

  it("closes when a pointer picks a whole answer, with that answer", async () => {
    const onDone = vi.fn();
    render(<Host onDone={onDone} />);
    await userEvent.click(screen.getByRole("button", { name: /Who can see this/ }));
    await userEvent.click(screen.getByRole("radio", { name: /The party/ }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(onDone).toHaveBeenLastCalledWith(expect.objectContaining({ kind: "party" }));
    expect(screen.getByRole("button", { name: "Who can see this: The party" })).toHaveFocus();
  });

  it("stays open for chosen people, and Enter is done rather than submit", async () => {
    const onDone = vi.fn();
    render(<Host onDone={onDone} />);
    await userEvent.click(screen.getByRole("button", { name: /Who can see this/ }));
    await userEvent.click(screen.getByRole("radio", { name: /Chosen people/ }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    const marcus = screen.getByRole("checkbox", { name: /Marcus/ });
    await userEvent.click(marcus);
    await userEvent.keyboard("{Enter}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(onDone).toHaveBeenLastCalledWith(
      expect.objectContaining({
        kind: "chosen",
        people: [
          { user_id: "p", name: "Priya" },
          { user_id: "m", name: "Marcus" },
        ],
      }),
    );
    expect(screen.getByRole("button", { name: "Who can see this: Marcus, you and the GM" })).toBeInTheDocument();
  });

  it("keeps Tab inside the dialog while it is open", async () => {
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: /Who can see this/ }));
    const dialog = screen.getByRole("dialog");
    for (let i = 0; i < 6; i += 1) {
      await userEvent.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await userEvent.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
  });

  it("moves the choice with the arrows without closing", async () => {
    render(<Host start={aud("table")} me={DANA} gm />);
    await userEvent.click(screen.getByRole("button", { name: /Who can see this/ }));
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /The party/ })).toBeChecked();
  });
});
