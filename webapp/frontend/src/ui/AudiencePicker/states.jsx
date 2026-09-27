import { useState } from "react";
import { AudiencePicker, audienceLabel } from "./index.jsx";
import { AudienceControl, AudienceMenu, AudiencePill } from "./AudienceMenu.jsx";

function Live() {
  const [v, setV] = useState("mine");
  return (
    <div className="stack-2">
      <AudiencePicker value={v} onChange={setV} />
      <span className="faint">{audienceLabel(v)} — and the GM, always.</span>
    </div>
  );
}

/* The shared fiction: Dana runs The Amberwake Accord; five play in it. */
const DANA = { user_id: "u-dana", name: "Dana" };
const PLAYERS = [
  { user_id: "u-priya", name: "Priya", character: { character_id: "c-ossian", name: "Ossian Vale" } },
  { user_id: "u-marcus", name: "Marcus", character: { character_id: "c-wren", name: "Wren Halloway" } },
  { user_id: "u-tomas", name: "Tomás", character: { character_id: "c-bastian", name: "Bastian Crowe" } },
  { user_id: "u-ines", name: "Ines", character: { character_id: "c-nix", name: "Nix Tallow" } },
  { user_id: "u-ade", name: "Ade", character: { character_id: "c-quill", name: "Sister Quill" } },
];
const roster = (me) => ({
  me,
  total: 6,
  gms: [DANA],
  players: PLAYERS,
  characters: PLAYERS.map((p) => ({
    character_id: p.character.character_id,
    name: p.character.name,
    played_by: { user_id: p.user_id, name: p.name },
  })),
  outsideParty: ["Dana"],
});
const PRIYA = PLAYERS[0];
const P = { user_id: PRIYA.user_id, name: PRIYA.name };
const TOMAS = { user_id: "u-tomas", name: "Tomás" };
const INES = { user_id: "u-ines", name: "Ines" };
const gms = [DANA];

const A = {
  table: { kind: "table", people: [], by: "players", gms },
  party: { kind: "party", people: [], by: "players", gms },
  mine: { kind: "mine", user: P, people: [], by: "players", gms },
  chosen: { kind: "chosen", people: [TOMAS, INES], by: "players", gms },
  gm: { kind: "gm", people: [], by: "players", gms },
};

function Menu({ me, gm, start, use }) {
  const [v, setV] = useState(start);
  return (
    <div style={{ maxWidth: "24rem" }}>
      <AudienceMenu value={v} onChange={setV} roster={roster(me)} gm={gm} use={use} />
    </div>
  );
}

function Control({ me, gm, start }) {
  const [v, setV] = useState(start);
  return (
    <div style={{ minHeight: "30rem" }}>
      <AudienceControl value={v} onChange={setV} roster={roster(me)} gm={gm} />
    </div>
  );
}

export default {
  title: "AudiencePicker",
  blurb:
    "Who can see something. Five audiences, the GM inside every one; anything narrower than the table reads in the GM tint. The chip row is the compact switch; the pill and its dialog are the drawn control, and name people.",
  states: [
    {
      name: "All five",
      render: () => <AudiencePicker value="table" />,
    },
    {
      name: "The narrow ones are tinted",
      note: "Chosen or not: the tint says who can see it, not which one is picked.",
      render: () => <AudiencePicker value="gm" />,
    },
    {
      name: "It moves",
      note: "Click one, or focus the row and use the arrow keys.",
      render: () => <Live />,
    },
    {
      name: "A player's four",
      note: "No GMs-only for a player; their own default is the narrow one.",
      render: () => <AudiencePicker value="mine" options={["table", "party", "mine", "chosen"]} />,
    },
    {
      name: "A GM looking at someone else's",
      note: "viewerName names whose it is, so the GM does not read it as their own.",
      render: () => <AudiencePicker value="mine" viewerName="Priya" options={["table", "party", "mine", "gm"]} />,
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => <AudiencePicker value="party" />,
    },
    {
      name: "How it reads, closed",
      note: "On a thread, a note or a block. The last is Priya's own, as she reads it.",
      render: () => (
        <div className="row-wrap">
          <AudiencePill audience={A.table} me="u-dana" />
          <AudiencePill audience={A.party} me="u-dana" />
          <AudiencePill audience={A.mine} me="u-dana" />
          <AudiencePill audience={A.chosen} me="u-dana" />
          <AudiencePill audience={A.gm} me="u-dana" />
          <AudiencePill audience={A.mine} me="u-priya" />
        </div>
      ),
    },
    {
      name: "Two or more GMs, never named (T10(b), D174)",
      note: "Every GM is inside every audience, but the words never name one — “the GMs” whether there are two or three, so an added co-GM never makes an old sentence wrong.",
      render: () => (
        <div className="row-wrap">
          <AudiencePill audience={{ ...A.mine, gms: [DANA, TOMAS] }} me="u-priya" />
          <AudiencePill
            audience={{ ...A.mine, gms: [DANA, TOMAS, { user_id: "u-x", name: "Odile" }] }}
            me="u-priya"
          />
        </div>
      ),
    },
    {
      name: "A player starting a thread",
      note: "Priya. The default is the narrowest, and it says what that means.",
      render: () => <Menu me={P} start={A.mine} />,
    },
    {
      name: "The GM, writing a note for two players",
      note: "Players first, because a note in a thread is to people.",
      render: () => <Menu me={DANA} gm use="note" start={A.chosen} />,
    },
    {
      name: "The GM, choosing by character",
      note: "What the wiki's GM blocks will use: characters first.",
      render: () => (
        <Menu
          me={DANA}
          gm
          use="article"
          start={{
            kind: "chosen",
            by: "characters",
            gms,
            people: [
              { character_id: "c-bastian", name: "Bastian Crowe" },
              { character_id: "c-nix", name: "Nix Tallow" },
            ],
          }}
        />
      ),
    },
    {
      name: "The pill as a control",
      note: "It opens the picker under it; Escape or Enter closes it and focus goes back to the pill.",
      render: () => <Control me={P} start={A.mine} />,
    },
  ],
};
