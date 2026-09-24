/**
 * The head every state of the session page shares, and the GM's Manage menu
 * (#730, lane 4; the drawing's `sessHead` and `MANAGE`).
 *
 * A label with the session's number, the title as the heading (or the number,
 * when it has none — D86), and a chip that is **always a word** as well as a
 * colour: the chip names how the time is being found, which is everything
 * `SE-014`'s separate mode badge said. Then what the GM wrote the session is
 * about (`SE-010`), then the one sentence the state leads with.
 */

import { useState } from "react";
import { Button, Chip, Menu, MenuGroup, MenuItem } from "../../ui/index.js";
import { MANAGE, sessionLabel } from "../../vocabulary.js";

export function SessionHead({ session, chip, lead }) {
  const label = sessionLabel(session);
  return (
    <>
      <span className="label">{label}</span>
      <div className="sess__head">
        <h1>{session.title || label}</h1>
        <Chip kind={chip.kind}>{chip.word}</Chip>
      </div>
      {session.description && <p className="prose sess__desc">{session.description}</p>}
      {lead && <p className="doc__lead">{lead}</p>}
    </>
  );
}

/**
 * Manage ▾ (D52): the GM's rarer actions in one menu, the destructive ones
 * last and set apart. `groups` is a list of runs of `{ label, onSelect,
 * danger }`; the last run is drawn after a rule.
 */
export function ManageMenu({ groups }) {
  const [open, setOpen] = useState(false);
  return (
    <Menu
      className="sess__manage"
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label={MANAGE}
      trigger={({ ref, props }) => (
        <Button ref={ref} {...props}>
          {MANAGE} <span aria-hidden="true">{open ? "▴" : "▾"}</span>
        </Button>
      )}
    >
      {groups.map((items, i) => (
        <MenuGroup key={i} last={i > 0 && i === groups.length - 1}>
          {items.map((it) => (
            <MenuItem
              key={it.label}
              className={it.danger ? "menu__danger" : undefined}
              onSelect={it.onSelect}
            >
              {it.label}
            </MenuItem>
          ))}
        </MenuGroup>
      ))}
    </Menu>
  );
}
