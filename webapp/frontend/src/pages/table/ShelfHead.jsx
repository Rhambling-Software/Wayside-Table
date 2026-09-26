/**
 * The shelf's head (TB-004, IS-439; the drawing's `shelfHead`), and the two
 * small menus in it.
 *
 * "Shelf · 5 cards · 2 on the table", then **Add a card** and the shelf's
 * own menu. Add a card is a small menu (D119): **Find something…** opens
 * Find, and **Write a note** writes a card on the shelf itself. The shelf's
 * menu holds **Copy from another session…**, now that the session switcher
 * has gone (D55). **Whole board** (IS-327, D37) turns the board into its
 * overview, scaled to fit, and back to 1:1; it is there once the shelf has a
 * card to see.
 */

import { useState } from "react";
import { Button, Icon, Menu, MenuGroup, MenuItem } from "../../ui/index.js";

export function AddCardMenu({ label = "Add a card", variant, onFind, onWrite, open, onOpen, onClose }) {
  return (
    <Menu
      open={open}
      onOpen={onOpen}
      onClose={onClose}
      label={label}
      trigger={({ ref, props }) => (
        <Button ref={ref} size="sm" variant={variant} {...props}>
          <Icon name="add" /> {label}
        </Button>
      )}
    >
      <MenuGroup>
        <MenuItem icon="search" onSelect={onFind}>
          Find something…
        </MenuItem>
        <MenuItem icon="note" onSelect={onWrite}>
          Write a note
        </MenuItem>
      </MenuGroup>
    </Menu>
  );
}

export function ShelfHead({ count, shown, onFind, onWrite, onCopy, canCopy, overview = false, onWholeBoard }) {
  // One popover open at a time, and the head is what says which.
  const [open, setOpen] = useState(null);
  const close = () => setOpen(null);
  return (
    <div className="shelfhead">
      <h2>
        <Icon name="shelf" /> Shelf
      </h2>
      <span className="faint">
        {count === 1 ? "1 card" : `${count} cards`}
        {count > 0 && ` · ${shown} on the table`}
      </span>
      <span className="grow" />
      {count > 0 && onWholeBoard && (
        <Button size="sm" aria-pressed={overview} onClick={onWholeBoard}>
          Whole board
        </Button>
      )}
      <AddCardMenu
        open={open === "add"}
        onOpen={() => setOpen("add")}
        onClose={close}
        onFind={onFind}
        onWrite={onWrite}
      />
      <Menu
        open={open === "shelf"}
        onOpen={() => setOpen("shelf")}
        onClose={close}
        label="Shelf menu"
        trigger={({ ref, props }) => (
          <Button ref={ref} size="sm" aria-label="Shelf menu" {...props}>
            <Icon name="more" />
          </Button>
        )}
      >
        <MenuGroup>
          <MenuItem
            onSelect={onCopy}
            why={canCopy ? undefined : "There is no other session in this campaign to copy from."}
          >
            Copy from another session…
          </MenuItem>
        </MenuGroup>
      </Menu>
    </div>
  );
}
