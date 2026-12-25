/**
 * "Add to shelf", everywhere on the sheet (TB-085, D43).
 *
 * The shelf is this session's, so the only question left is which scene: the
 * button opens "Add to the shelf, in" — No scene, the campaign's scenes, and
 * New scene… — and the choice files the card as it goes on. A scene made
 * here is made for this session (Planning reads it as "Made for Session 14").
 *
 * A plan's part says it in a line of the plan rather than as a button, which
 * is `link`.
 */

import { useState } from "react";
import { Button, Field, Menu, MenuGroup, MenuItem, Modal } from "../../ui/index.js";

export function AddToShelf({
  what,
  scenes,
  busy = false,
  link = false,
  inline = false,
  label = "Add to shelf",
  onAdd,
  onNewScene,
}) {
  const [open, setOpen] = useState(false);
  const [naming, setNaming] = useState(false);

  const newScene = naming && (
    <NewSceneModal
      action="Make it, and add"
      onClose={() => setNaming(false)}
      onMake={async (name) => {
        const scene = await onNewScene(name);
        setNaming(false);
        await onAdd(scene.id);
      }}
    />
  );

  /* In the margin the choice opens in place, under the button: the margin
     scrolls on its own, and a popover hung off it would be cut off at its
     edge (the render check). The same choices, as a disclosure. */
  if (inline) {
    return (
      <span className="shelfpick">
        <Button
          size="sm"
          busy={busy}
          aria-expanded={open}
          aria-label={`${label}: ${what}`}
          onClick={() => setOpen((o) => !o)}
        >
          {label}
        </Button>
        {open && (
          <span className="shelfpick__list" role="group" aria-label="Add to the shelf, in">
            <span className="drawer__sub">Add to the shelf, in</span>
            <button type="button" className="linkish linkish--block" onClick={() => { setOpen(false); onAdd(null); }}>
              No scene
            </button>
            {(scenes ?? []).map((s) => (
              <button key={s.id} type="button" className="linkish linkish--block" onClick={() => { setOpen(false); onAdd(s.id); }}>
                {s.name}
              </button>
            ))}
            <button type="button" className="linkish linkish--block" onClick={() => { setOpen(false); setNaming(true); }}>
              New scene…
            </button>
          </span>
        )}
        {newScene}
      </span>
    );
  }

  return (
    <>
      <Menu
        open={open}
        onOpen={() => !busy && setOpen(true)}
        onClose={() => setOpen(false)}
        label="Add to the shelf, in"
        head={<b>Add to the shelf, in</b>}
        align="left"
        trigger={({ ref, props }) =>
          link ? (
            <button
              ref={ref}
              type="button"
              className="linkish linkish--block plan__act"
              aria-label={`${label}: ${what}`}
              aria-busy={busy || undefined}
              aria-disabled={busy || undefined}
              {...props}
            >
              {label}
            </button>
          ) : (
            <Button ref={ref} size="sm" busy={busy} aria-label={`${label}: ${what}`} {...props}>
              {label}
            </Button>
          )
        }
      >
        <MenuGroup>
          <MenuItem onSelect={() => onAdd(null)}>No scene</MenuItem>
          {(scenes ?? []).map((s) => (
            <MenuItem key={s.id} onSelect={() => onAdd(s.id)}>
              {s.name}
            </MenuItem>
          ))}
        </MenuGroup>
        <MenuGroup last>
          <MenuItem icon="add" onSelect={() => setNaming(true)}>
            New scene…
          </MenuItem>
        </MenuGroup>
      </Menu>
      {newScene}
    </>
  );
}

/** Naming a new scene, from a menu that has no room for a field. */
export function NewSceneModal({ onClose, onMake, action = "Make the scene" }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const submit = async (e) => {
    e?.preventDefault?.();
    const clean = name.trim();
    if (!clean) {
      setError("Give the scene a name.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onMake(clean);
    } catch (err) {
      setError(err?.message || "Wayside Table couldn’t make the scene. Try again.");
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title="A new scene"
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} onClick={submit}>
            {action}
          </Button>
        </>
      }
    >
      <form onSubmit={submit}>
        <Field
          label="Name"
          value={name}
          maxLength={80}
          onChange={(e) => setName(e.target.value)}
          error={error}
        />
      </form>
    </Modal>
  );
}
