/**
 * Shown at the table (IS-017; the drawing's `#shown`; #245's reveals; #730).
 *
 * What the GM revealed during play — a handout, a map, a thing — findable here
 * the next morning by whoever had no phone out. Each one is said with **the
 * time it was shown, in the reader's own zone** ("shown at 9:41 PM CDT"),
 * not on the recording's clock as the drawing has it: a reveal is stamped
 * when it happened, not where it falls in the recording, and the two only
 * line up when the recording started on the dot (Q-14's recommendation).
 * Open shows what the table was shown: the card's player-safe text.
 *
 * In the order they were shown. The section is there only when something was.
 */

import { useState } from "react";
import { Button, Icon, List, ListRow, Modal } from "../../ui/index.js";
import { openPrintHandouts } from "../../api/handouts.js";
import { timeOfDay } from "./read.js";

/**
 * What was shown, to whom, where and when, as the wording framework has it
 * (D391; Wording Review part bs): "Shown to everyone at 9:41 PM CDT", with
 * where else it went ("…, in Discord and Foundry too"); one the GM showed in
 * Foundry is "Shown to everyone in Foundry at 9:41 PM CDT" (#1382, D389). A
 * label: sentence case, no full stop.
 */
function shownLine(r) {
  const time = timeOfDay(r.revealed_at);
  const targets = r.targets ?? [];
  if (targets.includes("from_foundry")) return `Shown to everyone in Foundry at ${time}`;
  const players = targets.includes("players");
  const elsewhere = [targets.includes("discord") && "Discord", targets.includes("foundry") && "Foundry"].filter(Boolean);
  const where = elsewhere.join(" and ");
  if (players && where) return `Shown to everyone at ${time}, in ${where} too`;
  if (where) return `Shown in ${where} at ${time}`;
  return `Shown to everyone at ${time}`;
}

export default function ShownAtTheTable({ reveals }) {
  const [open, setOpen] = useState(null);
  const [asking, setAsking] = useState(false);
  const inOrder = [...reveals].sort((a, b) => Date.parse(a.revealed_at) - Date.parse(b.revealed_at));
  const sessionId = inOrder[0]?.session_id;
  const titles = inOrder.map((r) => r.title);
  const joined = titles.length > 1 ? `${titles.slice(0, -1).join(", ")} and ${titles[titles.length - 1]}` : titles[0];
  return (
    <>
      <List>
        {inOrder.map((r) => (
          <ListRow
            key={r.id}
            leading={<Icon name="handouts" />}
            title={r.title}
            sub={shownLine(r)}
            end={
              <Button variant="ghost" size="sm" onClick={() => setOpen(r)} aria-label={`Open ${r.title}`}>
                Open
              </Button>
            }
          />
        ))}
      </List>
      {inOrder.length >= 2 && sessionId && (
        <p>
          <Button variant="ghost" size="sm" onClick={() => setAsking(true)}>
            Print tonight’s handouts
          </Button>
        </p>
      )}
      {asking && (
        <Modal
          open
          title="Print tonight’s handouts?"
          onClose={() => setAsking(false)}
          actions={
            <>
              <Button variant="ghost" onClick={() => setAsking(false)}>
                Cancel
              </Button>
              <Button
                onClick={() => {
                  openPrintHandouts(sessionId);
                  setAsking(false);
                }}
              >
                Print {inOrder.length} handouts
              </Button>
            </>
          }
        >
          <p>
            {inOrder.length} handouts, one per page: {joined}. Only what the players were shown is printed.
          </p>
        </Modal>
      )}
      {open && (
        <Modal
          open
          title={open.title}
          onClose={() => setOpen(null)}
          actions={
            <>
              <Button variant="ghost" onClick={() => setOpen(null)}>
                Close
              </Button>
              <Button onClick={() => openPrintHandouts(open.session_id, { reveal: [open.id] })}>Print</Button>
            </>
          }
        >
          <p className="prose sess-shown__text">{open.player_text}</p>
          <p className="form__hint">
            {shownLine(open)}
          </p>
        </Modal>
      )}
    </>
  );
}
