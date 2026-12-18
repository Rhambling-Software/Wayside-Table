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
import { timeOfDay } from "./read.js";

/**
 * What was shown, to whom, and where: "shown at 9:41 PM to everyone", with where
 * else it went. A reveal Quest Board also made a journal of in the world says
 * so ("…, and in Foundry"); one the GM showed in Foundry is "shown in Foundry
 * at {time} to everyone" (#1382, D389).
 */
function shownLine(r, { capital = false } = {}) {
  const time = timeOfDay(r.revealed_at);
  const targets = r.targets ?? [];
  let line;
  if (targets.includes("from_foundry")) {
    line = `shown in Foundry at ${time} to everyone`;
  } else {
    const players = targets.includes("players");
    const elsewhere = [targets.includes("discord") && "Discord", targets.includes("foundry") && "Foundry"].filter(Boolean);
    const where = elsewhere.join(" and ");
    let whom = "to everyone";
    if (players && where) whom = `to everyone, and in ${where}`;
    else if (where) whom = `in ${where}`;
    line = `shown at ${time} ${whom}`;
  }
  return capital ? line.charAt(0).toUpperCase() + line.slice(1) : line;
}

export default function ShownAtTheTable({ reveals }) {
  const [open, setOpen] = useState(null);
  const inOrder = [...reveals].sort((a, b) => Date.parse(a.revealed_at) - Date.parse(b.revealed_at));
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
      {open && (
        <Modal
          open
          title={open.title}
          onClose={() => setOpen(null)}
          actions={<Button onClick={() => setOpen(null)}>Close</Button>}
        >
          <p className="prose sess-shown__text">{open.player_text}</p>
          <p className="form__hint">
            {shownLine(open, { capital: true })}.
          </p>
        </Modal>
      )}
    </>
  );
}
