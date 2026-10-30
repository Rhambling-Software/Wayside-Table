import { useEffect, useRef, useState } from "react";
import { Search } from "./index.jsx";

/* The campaign the whole prototype is set in. Invented, like the rest of the
   fiction: one GM, one party, one tidal coast. */
const CORPUS = [
  {
    id: "s13",
    kind: "session",
    title: "Session 13 — The Twelfth Landing",
    line: "Sat 13 September · the ledger opened, and the tide was already turning",
    href: "/sessions/13",
  },
  {
    id: "s12",
    kind: "session",
    title: "Session 12 — Low Tide at Sallow Reach",
    line: "Sat 30 August · the ferry, and what the tide left behind",
    href: "/sessions/12",
  },
  {
    id: "s14",
    kind: "session",
    title: "Session 14",
    line: "Thu 25 September · four times on the table, three votes in",
    href: "/sessions/14",
  },
  {
    id: "p-ossian",
    kind: "person",
    title: "Ossian Vale",
    line: "Tidecaller · he/him · played by Priya (she/her)",
    href: "/campaigns/amberwake/members/priya",
  },
  {
    id: "p-dana",
    kind: "person",
    title: "Dana Whitlock",
    line: "Runs the table · she/her",
    href: "/campaigns/amberwake/members/dana",
  },
  {
    id: "w-kettlebridge",
    kind: "wiki",
    title: "Kettlebridge",
    line: "Place · a ferry town on the tidal road, and the last bridge before the reach",
    href: "/campaigns/amberwake/wiki/kettlebridge",
  },
  {
    id: "w-ledger",
    kind: "wiki",
    title: "The Tidewatch Ledger",
    line: "Thing · a coastal map of a dozen landings, not one of them named",
    href: "/campaigns/amberwake/wiki/tidewatch-ledger",
  },
  {
    id: "s11",
    kind: "session",
    title: "Session 11 — The Tide Gate",
    line: "Sat 16 August · the gate, and who was on the far side of it",
    href: "/sessions/11",
  },
  {
    id: "w-ferryman",
    kind: "wiki",
    title: "The Ferryman's Tithe",
    line: "Lore · GMs only · what the tide is owed, and by whom",
    href: "/campaigns/amberwake/wiki/ferrymans-tithe",
    gm: true,
  },
  {
    id: "r-drowning",
    kind: "rule",
    title: "Drowning and Suffocation",
    line: "Rule · you can hold your breath for rounds equal to 5 + your Constitution modifier",
    href: "/campaigns/amberwake/rules/drowning",
  },
];

const find = (q) => {
  const needle = q.trim().toLowerCase();
  if (!needle) return [];
  return CORPUS.filter((r) => `${r.title} ${r.line}`.toLowerCase().includes(needle));
};

/* A still that still works: typing in the box searches the fiction, so a
   reviewer can see the grouping change rather than take it on trust. */
function Demo({ start = "", results, transcripts: hasSwitch = false, deepStart = false, bed = "36rem", ...rest }) {
  const [q, setQ] = useState(start);
  const [deep, setDeep] = useState(deepStart);
  /* The panel closes on a press anywhere outside it, and on Escape, with its
     own state — which on this page meant pressing *anything* (another
     specimen, the Light/Dark switch) blanked every still that was showing a
     panel, with nothing to bring it back (#1020). The box and its text are
     this Demo's, so the Demo draws a fresh Search after such a press, and the
     panel is there again. The component is unchanged. */
  const [again, setAgain] = useState(0);
  const bedRef = useRef(null);
  useEffect(() => {
    const redraw = () => setAgain((n) => n + 1);
    const onPress = (e) => {
      if (!bedRef.current?.contains(e.target)) redraw();
    };
    const onKey = (e) => e.key === "Escape" && redraw();
    document.addEventListener("mousedown", onPress, true);
    document.addEventListener("touchstart", onPress, true);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPress, true);
      document.removeEventListener("touchstart", onPress, true);
      document.removeEventListener("keydown", onKey);
    };
  }, []);
  return (
    <div ref={bedRef} style={{ minHeight: bed, display: "flex", justifyContent: "flex-end", alignItems: "flex-start" }}>
      <Search
        key={again}
        value={q}
        onChange={setQ}
        results={results ?? find(q)}
        campaign="The Amberwake Accord"
        seeAllHref={`/campaigns/amberwake/search?q=${encodeURIComponent(q)}`}
        groupHref={(kind) => `/campaigns/amberwake/search?q=${encodeURIComponent(q)}&kind=${kind}`}
        transcripts={hasSwitch ? { value: deep, onChange: setDeep } : undefined}
        {...rest}
      />
    </div>
  );
}

const SPOKEN = [
  {
    id: "t1",
    kind: "session",
    title: "Session 13 — The Twelfth Landing",
    line: "“The tide has turned. That passage is under four feet of black water.” — Marcus (Wren), 00:19",
    href: "/sessions/13/transcript#t=19",
    spoken: true,
  },
  ...find("tide"),
];

export default {
  title: "Search",
  blurb:
    "The app bar's search (SH-9): one campaign, never another. Results are grouped by kind and the query is marked where it fell, so a result says why it was found.",
  states: [
    {
      name: "Nothing typed",
      note: "no panel until there is something to look for",
      render: () => <Demo bed="auto" />,
    },
    {
      name: "Dana has typed “tide”",
      note: "grouped by kind, the match marked in the title and the line; a GM-only record says so",
      render: () => <Demo start="tide" />,
    },
    {
      name: "One letter",
      note: "CA-095: it waits for a second, because one matches most of the campaign",
      render: () => <Demo start="t" bed="10rem" />,
    },
    {
      name: "Searching a person",
      note: "one word, two kinds: the character, and the session whose line mentions her",
      render: () => <Demo start="priya" />,
    },
    {
      name: "Working",
      render: () => <Demo start="tide" results={[]} loading />,
    },
    {
      name: "Nothing found",
      note: "it names the campaign and what was asked for",
      render: () => <Demo start="kettle bells" results={[]} bed="10rem" />,
    },
    {
      name: "Search is not answering",
      render: () => <Demo start="tide" results={[]} error bed="12rem" />,
    },
    {
      name: "D16's switch, on",
      note: "the GM's alone — a player's results never reach a transcript, and there is no switch in their panel; four sessions, so three and the rest offered",
      render: () => <Demo start="tide" results={SPOKEN} transcripts deepStart bed="44rem" />,
    },
  ],
};
