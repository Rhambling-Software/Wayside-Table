import { useState } from "react";
import { Bell } from "./index.jsx";

/* Open, because that is the state worth looking at. The bed is room for the
   panel to hang in — the page gives a component that, not the component
   itself.

   A still that starts open stays open (#1020): the panel closes on a press
   anywhere outside it and on Escape, and on this page "outside" is everything
   else, so pressing anything blanked every one of them with nothing to bring
   it back. The one that starts closed is the one that opens and shuts. */
function Demo({ startOpen = true, bed = "34rem", ...rest }) {
  const [open, setOpen] = useState(startOpen);
  return (
    <div style={{ minHeight: bed, display: "flex", justifyContent: "flex-end", alignItems: "flex-start" }}>
      <Bell
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => {
          if (!startOpen) setOpen(false);
        }}
        {...rest}
      />
    </div>
  );
}

const NOTES = [
  {
    id: "n1",
    kind: "question",
    unread: true,
    what: "Marcus asked the table: “Did anyone actually keep the brass split-key?”",
    meta: "The Amberwake Accord · 20 minutes ago",
    href: "/campaigns/amberwake/discussions/41",
  },
  {
    id: "n2",
    kind: "transcript",
    unread: true,
    what: "A transcript to review · Session 13",
    meta: "The Amberwake Accord · 2 hours ago",
    href: "/sessions/13/transcript",
  },
  {
    id: "n3",
    kind: "suggestions",
    unread: true,
    what: "3 wiki suggestions are waiting from Session 13",
    meta: "The Amberwake Accord · yesterday",
    href: "/campaigns/amberwake/wiki/proposals",
  },
  {
    id: "n4",
    kind: "vote",
    unread: false,
    what: "A time vote opened for Session 14 — 4 options",
    meta: "The Amberwake Accord · 2 days ago",
    href: "/sessions/14",
  },
  {
    id: "n5",
    kind: "rsvp",
    unread: false,
    what: "Priya is out for Session 14",
    meta: "The Amberwake Accord · 3 days ago",
    href: "/sessions/14",
  },
  {
    id: "n6",
    kind: "canon",
    unread: false,
    what: "Your answer about the Tidewatch Ledger is now canon",
    meta: "The Amberwake Accord · 6 days ago",
    href: "/campaigns/amberwake/wiki/tidewatch-ledger",
  },
];

export default {
  title: "Bell",
  blurb:
    "The count in the app bar and the panel under it (SH-5): everything you have been told about, newest first. A dialog rather than a menu, because it has controls of its own above and below the list.",
  states: [
    {
      name: "Three unread",
      note: "a dot and heavier text, so the mark never depends on seeing a colour; each row can be marked read on its own",
      render: () => <Demo items={NOTES} onMarkAll={() => {}} onRead={() => {}} />,
    },
    {
      name: "All read",
      note: "no badge on the bell, and nothing for “Mark all read” to do, so it is not there",
      render: () => <Demo items={NOTES.map((n) => ({ ...n, unread: false }))} />,
    },
    {
      name: "Nothing yet",
      note: "a new account; it says what will turn up rather than apologising",
      render: () => <Demo items={[]} />,
    },
    {
      name: "Still coming",
      render: () => <Demo items={[]} loading />,
    },
    {
      name: "It did not load",
      note: "the shared failure shape: what happened, and a way to try again",
      render: () => <Demo items={[]} error="The server did not answer." onRetry={() => {}} />,
    },
    {
      name: "Show older",
      note: "the last thing in the list, when there may be more",
      // Two rows, so the foot of the list is in view without scrolling.
      render: () => <Demo items={NOTES.slice(0, 2)} onRead={() => {}} onMore={() => {}} />,
    },
    {
      name: "Show older, working",
      note: "it reads Loading… and will not fire twice",
      render: () => <Demo items={NOTES.slice(0, 2)} onRead={() => {}} onMore={() => {}} moreBusy />,
    },
    {
      name: "Show older, failed",
      note: "the failure is said above the button, which stays to be tried again",
      render: () => <Demo items={NOTES.slice(0, 2)} onRead={() => {}} onMore={() => {}} moreError />,
    },
    {
      name: "Closed, with three waiting",
      note: "what sits in the app bar",
      render: () => (
        <div className="row">
          <Demo startOpen={false} bed="auto" items={NOTES} />
          <span className="faint">the count is in the bell's name too</span>
        </div>
      ),
    },
  ],
};
