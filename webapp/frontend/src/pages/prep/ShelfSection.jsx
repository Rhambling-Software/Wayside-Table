/**
 * The sheet's Shelf section (D43, IS-319, IS-339): this session's cards, by
 * scene. Filing only — arranging them is Table mode's, and Open the board
 * goes there (D111).
 *
 * A scene can be made here before it has anything in it ("Empty · Nothing in
 * it yet"), and it is made *for this session*, which Planning says. A card
 * with no scene waits in its own group, and its menu files it.
 *
 * A scene is renamed and deleted here too (IS-318, #1020). Deleting is the
 * delete Table mode's Scenes panel has: at once, with an Undo (D12); the
 * server keeps the scene and what was filed in it, the cards read as in no
 * scene ("No scene yet") until then, and the undo files them back.
 *
 * Two things the drawing has are not here, on the owner's recommendations:
 * a scene's Foundry map (P2, nothing talks to Foundry until v5.0.0), and
 * "Shows at the start" on each card (P6: nothing shows a card to the players
 * by itself, so the row says what the card is and where it was carried from).
 */

import { useEffect, useRef, useState } from "react";
import { Banner, Busy, Button, Icon, Menu, MenuGroup, MenuItem, Section } from "../../ui/index.js";
import { whyNot } from "../../utils/plainError.js";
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
      setError(whyNot(err, "save that"));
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

/**
 * A card's menu: which scene it is filed in. Every scene is offered, with the
 * one it is in marked — as the card's menu in Table mode has them (#1020: it
 * used to leave the card's own scene out, so a session with one scene offered
 * "No scene" and nothing else).
 */
function FileMenu({ card, scenes, busy, onFile }) {
  const [open, setOpen] = useState(false);
  const title = displayTitle(card);
  // A card whose scene was deleted still names it; it reads as in none.
  const filedIn = scenes.some((s) => s.id === card.scene_id) ? card.scene_id : null;
  // Nowhere to put it: no menu, rather than one with only "No scene" in it.
  if (!scenes.length) return null;
  const mark = <span aria-hidden="true">✓</span>;
  return (
    <Menu
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label={`File ${title} in`}
      head={<b>File it in</b>}
      trigger={({ ref, props }) => (
        <Button ref={ref} size="sm" variant="ghost" busy={busy} aria-label={filedIn ? `Move to a scene: ${title}` : `File it in a scene: ${title}`} {...props}>
          {filedIn ? "Move" : "File it"}
        </Button>
      )}
    >
      <MenuGroup>
        {scenes.map((s) => (
          <MenuItem
            key={s.id}
            role="menuitemradio"
            aria-checked={filedIn === s.id}
            onSelect={() => filedIn !== s.id && onFile(card, s.id)}
          >
            {filedIn === s.id && mark}
            {s.name}
          </MenuItem>
        ))}
        <MenuItem role="menuitemradio" aria-checked={!filedIn} onSelect={() => filedIn && onFile(card, null)}>
          {!filedIn && mark}
          No scene
        </MenuItem>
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

function SceneGroup({
  scene,
  cards,
  renaming,
  deleting,
  onRename,
  onStartRename,
  onCancelRename,
  onDelete,
  rowProps,
}) {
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
            {/* Takes focus when an Undo brings the scene back; never a tab stop. */}
            <h3 className="sg__name" tabIndex={-1} data-scene-id={scene.id}>
              {scene.name}
            </h3>
            <span className="sg__meta">
              {cards.length ? cardsWord(cards.length) : "Empty"} ·{" "}
              <button type="button" className="linkish" onClick={onStartRename} aria-label={`Rename ${scene.name}`}>
                Rename
              </button>{" "}
              ·{" "}
              {/* At once, with an Undo (D12, IS-318): the same delete as Table
                  mode's Scenes panel. Its cards stay, in no scene. */}
              <button
                type="button"
                className="linkish"
                aria-label={`Delete ${scene.name}`}
                aria-busy={deleting || undefined}
                onClick={() => !deleting && onDelete()}
              >
                {deleting && <span className="spin" aria-hidden="true" />} Delete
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

export function ShelfSection({ session, shelf, carriedFrom, busy, routed, on, notice, focusOn = null }) {
  const [naming, setNaming] = useState(false);
  const [renaming, setRenaming] = useState(null);
  const { cards, scenes, failed } = shelf;
  // Deleting a scene, and undoing it, each take away the button that was
  // pressed, and focus would fall to the page (`focusOn`, from the sheet):
  // - `notice`: the scene's group has gone, or the Undo has become Try again —
  //   focus goes to the notice's first button;
  // - `scene`: the scene is back — focus goes to its name, as Table mode's
  //   Scenes panel puts it on the restored scene's name field.
  const noticeRef = useRef(null);
  useEffect(() => {
    if (!focusOn) return;
    if (focusOn.what === "notice") noticeRef.current?.querySelector("button")?.focus();
    else if (focusOn.what === "scene") {
      noticeRef.current?.parentElement?.querySelector(`[data-scene-id="${focusOn.id}"]`)?.focus();
    }
  }, [focusOn]);
  const loaded = cards != null && scenes != null;
  const live = loaded ? cards : [];
  const unfiled = live.filter((c) => !c.scene_id || !scenes.some((s) => s.id === c.scene_id));
  const rowProps = { sessionId: session.id, carriedFrom, scenes: scenes ?? [], busy, onFile: on.file };

  const head = loaded ? <span className="faint">{cardsWord(live.length)}</span> : null;

  return (
    <Section id="p-shelf" title="Shelf" head={head}>
      <div ref={noticeRef}>{notice}</div>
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
          title="Wayside Table couldn’t load the shelf"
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
            deleting={busy === `scene:${scene.id}`}
            onDelete={() => on.deleteScene(scene, live.filter((c) => c.scene_id === scene.id).length)}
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
