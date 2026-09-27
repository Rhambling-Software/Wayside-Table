/**
 * The sheet's Shelf section (D43, IS-319, IS-339): this session's cards, by
 * scene. Filing only — arranging them is Table mode's, and Open the board
 * goes there (D111).
 *
 * A scene can be made here before it has anything in it ("Empty · Nothing in
 * it yet"), and it is made *for this session*, which Planning says. A card
 * with no scene waits in its own group, and its menu files it.
 *
 * Two things the drawing has are not here, on the owner's recommendations:
 * a scene's Foundry map (P2, nothing talks to Foundry until v5.0.0), and
 * "Shows at the start" on each card (P6: nothing shows a card to the players
 * by itself, so the row says what the card is and where it was carried from).
 */

import { useState } from "react";
import { Banner, Busy, Button, Icon, Menu, MenuGroup, MenuItem, Section } from "../../ui/index.js";
import { displayTitle, kindOf } from "../table/cardKinds.js";
import { cards as cardsWord, numbered } from "./prepText.js";

export function NameForm({ label, initial = "", action, onSave, onCancel }) {
  const [name, setName] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async (e) => {
    e.preventDefault();
    const clean = name.trim();
    if (!clean) {
      setError("Give the scene a name.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onSave(clean);
    } catch (err) {
      setError(err?.message || "That did not save. Try again.");
      setBusy(false);
    }
  };
  return (
    <form className="sg__form" onSubmit={submit}>
      <span className="row-wrap">
        <input
          className="field sg__input"
          aria-label={label}
          value={name}
          maxLength={80}
          // A form the GM just opened: the field is what they came for.
          // eslint-disable-next-line jsx-a11y/no-autofocus
          autoFocus
          aria-invalid={error ? true : undefined}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") onCancel();
          }}
        />
        <Button type="submit" size="sm" variant="primary" busy={busy}>
          {action}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </span>
      {error && (
        <p className="sg__error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

/** A card's menu: which scene it is filed in. */
function FileMenu({ card, scenes, busy, onFile }) {
  const [open, setOpen] = useState(false);
  const title = displayTitle(card);
  const others = scenes.filter((s) => s.id !== card.scene_id);
  // Nowhere else to put it: no menu, rather than an empty one.
  if (!card.scene_id && !others.length) return null;
  return (
    <Menu
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label={`File ${title} in`}
      head={<b>File it in</b>}
      trigger={({ ref, props }) => (
        <Button ref={ref} size="sm" variant="ghost" busy={busy} aria-label={`File in a scene: ${title}`} {...props}>
          {card.scene_id ? "Move" : "File it"}
        </Button>
      )}
    >
      <MenuGroup last>
        {card.scene_id && <MenuItem onSelect={() => onFile(card, null)}>No scene</MenuItem>}
        {others.map((s) => (
          <MenuItem key={s.id} onSelect={() => onFile(card, s.id)}>
            {s.name}
          </MenuItem>
        ))}
      </MenuGroup>
    </Menu>
  );
}

function CardRow({ card, sessionId, carriedFrom, scenes, busy, onFile }) {
  const carried = card.pin_origin_session_id && card.pin_origin_session_id !== sessionId;
  return (
    <li>
      <div className="list__main">
        <div className="list__title">
          {displayTitle(card)} <span className="faint sg__kind">· {kindOf(card)}</span>
        </div>
        {carried && (
          <div className="list__sub">
            Carried from {numbered(carriedFrom.get(card.pin_origin_session_id))}
          </div>
        )}
      </div>
      <span className="list__end">
        <FileMenu card={card} scenes={scenes} busy={busy === `file:${card.id}`} onFile={onFile} />
      </span>
    </li>
  );
}

function SceneGroup({ scene, cards, renaming, onRename, onStartRename, onCancelRename, rowProps }) {
  return (
    <div className="sg">
      <div className="sg__head">
        {renaming ? (
          <NameForm
            label="Scene name"
            initial={scene.name}
            action="Save"
            onSave={onRename}
            onCancel={onCancelRename}
          />
        ) : (
          <>
            <h3 className="sg__name">{scene.name}</h3>
            <span className="sg__meta">
              {cards.length ? cardsWord(cards.length) : "Empty"} ·{" "}
              <button type="button" className="linkish" onClick={onStartRename} aria-label={`Rename ${scene.name}`}>
                Rename
              </button>
            </span>
          </>
        )}
      </div>
      {cards.length ? (
        <ul className="list">
          {cards.map((c) => (
            <CardRow key={c.id} card={c} {...rowProps} />
          ))}
        </ul>
      ) : (
        <div className="sg__empty">Nothing in it yet.</div>
      )}
    </div>
  );
}

export function ShelfSection({ session, shelf, carriedFrom, busy, routed, on, notice }) {
  const [naming, setNaming] = useState(false);
  const [renaming, setRenaming] = useState(null);
  const { cards, scenes, failed } = shelf;
  const loaded = cards != null && scenes != null;
  const live = loaded ? cards : [];
  const unfiled = live.filter((c) => !c.scene_id || !scenes.some((s) => s.id === c.scene_id));
  const rowProps = { sessionId: session.id, carriedFrom, scenes: scenes ?? [], busy, onFile: on.file };

  const head = loaded ? <span className="faint">{cardsWord(live.length)}</span> : null;

  return (
    <Section id="p-shelf" title="Shelf" head={head}>
      {notice}
      {/* Their own row, under the heading: beside it, one of the two wrapped
          alone onto the next line (the drawing's render check). */}
      <div className="row-wrap sg__acts">
        <Button size="sm" {...routed(`/sessions/${session.id}/table`)}>
          <Icon name="table" /> Open the board
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setNaming(true)} aria-expanded={naming}>
          <Icon name="add" /> New scene
        </Button>
      </div>
      {failed && (
        <Banner
          kind="warn"
          title="The shelf would not load"
          actions={
            <Button size="sm" onClick={on.reload}>
              Try again
            </Button>
          }
        >
          The rest of the sheet is fine.
        </Banner>
      )}
      {!loaded && !failed && <Busy>Loading the shelf…</Busy>}
      {naming && (
        <div className="sg">
          <NameForm
            label="Name the new scene"
            action="Make the scene"
            onSave={async (name) => {
              await on.makeScene(name);
              setNaming(false);
            }}
            onCancel={() => setNaming(false)}
          />
        </div>
      )}
      {loaded &&
        scenes.map((scene) => (
          <SceneGroup
            key={scene.id}
            scene={scene}
            cards={live.filter((c) => c.scene_id === scene.id)}
            renaming={renaming === scene.id}
            onStartRename={() => setRenaming(scene.id)}
            onCancelRename={() => setRenaming(null)}
            onRename={async (name) => {
              await on.renameScene(scene, name);
              setRenaming(null);
            }}
            rowProps={rowProps}
          />
        ))}
      {loaded && unfiled.length > 0 && (
        <div className="sg">
          <div className="sg__head">
            <h3 className="sg__name">No scene yet</h3>
            <span className="sg__meta">
              {cardsWord(unfiled.length)} · file it from its menu, or leave it
            </span>
          </div>
          <ul className="list">
            {unfiled.map((c) => (
              <CardRow key={c.id} card={c} {...rowProps} />
            ))}
          </ul>
        </div>
      )}
      {loaded && !scenes.length && !live.length && !naming && (
        <p className="muted">Nothing on the shelf yet.</p>
      )}
    </Section>
  );
}
