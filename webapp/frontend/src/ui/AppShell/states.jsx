import { useId } from "react";
import { AppShell, Book, SkipLink } from "./index.jsx";
import { AppBar } from "../AppBar/index.jsx";
import { Contents } from "../Contents/index.jsx";
import { Footer } from "../Footer/index.jsx";
import { CAMPAIGN_GROUPS, BACK } from "../Contents/states.jsx";

const LINKS = [
  { label: "The project", href: "#" },
  { label: "Help", href: "#" },
  { label: "Accessibility", href: "#" },
];

const rail = (
  <Contents
    title="The Amberwake Accord"
    meta={
      <>
        Pathfinder 2e · 6 members
        <br />
        You run it
      </>
    }
    groups={CAMPAIGN_GROUPS}
    back={BACK}
  />
);

const page = (
  <div style={{ padding: "var(--sp-5)" }}>
    <span className="label">This week</span>
    <h2>Session 14</h2>
    <p className="muted">Mon 22 Sep, 8:00 PM · 3 in, 1 maybe, 1 out.</p>
  </div>
);

/* The same bar in both frames, crumb and title and all: the container query is
   what picks between them, not the caller. */
const bar = (
  <AppBar
    crumb={[{ label: "The Amberwake Accord", href: "#" }, { label: "This week" }]}
    title="This week"
    sub="The Amberwake Accord"
    onContents={() => {}}
  />
);

/* Its own id per still: /design draws every state once per theme, and two
   `<main>`s answering to one id would leave the link going to the first. */
function SkipStill() {
  const id = useId();
  return (
    <AppShell style={{ height: 260 }}>
      <SkipLink target={id} shown />
      {bar}
      <Book mainId={id}>{page}</Book>
    </AppShell>
  );
}

export default {
  title: "AppShell",
  blurb:
    "The frame everything sits in. `.app` is the query container: every phone rule in the library is a container query on it, so one markup draws both and nothing asks how wide the window is.",
  states: [
    {
      name: "The Book: a rail and the document",
      note: "The frame takes the whole row, so the container query is in its desktop form.",
      width: "full",
      render: () => (
        <div style={{ overflowX: "auto" }}>
          <AppShell style={{ width: "100%", minWidth: 720, height: 420 }}>
            {bar}
            <Book rail={rail}>{page}</Book>
            <Footer version="4.5.0" links={LINKS} />
          </AppShell>
        </div>
      ),
    },
    {
      name: "The same Book, narrowed",
      note: "Nothing re-rendered: below 640px the rail goes and the bar's Contents button arrives.",
      width: "phone",
      render: () => (
        <AppShell style={{ width: 390, height: 420 }}>
          {bar}
          <Book rail={rail}>{page}</Book>
          <Footer version="4.5.0" links={LINKS} />
        </AppShell>
      ),
    },
    {
      name: "A Book with no rail",
      note: "Home before you have joined anything, and every full-width page.",
      width: "full",
      render: () => (
        <AppShell style={{ height: 260 }}>
          <AppBar crumb={[{ label: "Home" }]} />
          <Book>{page}</Book>
        </AppShell>
      ),
    },
    {
      name: "Skip to the page, focused",
      note: "The first thing a keyboard reaches on every page (IS-292). Out of sight until then, and over the app bar when it arrives.",
      width: "full",
      render: () => <SkipStill />,
    },
  ],
};
