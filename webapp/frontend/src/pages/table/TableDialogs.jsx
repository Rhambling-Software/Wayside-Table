/**
 * Table mode's small dialogs: writing a note card (D119), copying another
 * session's shelf (TB-004, TB-005, D55), and the keys (TB-043 to TB-046,
 * IS-009, D117).
 */

import { useState } from "react";
import { Button, Field, Modal, Select, Textarea } from "../../ui/index.js";
import { sessionLabel } from "../../vocabulary.js";

/**
 * Write a note (D119, IS-439): a card written on the shelf itself, with a
 * title and its text. Filed into the scene on show when there is one, so it
 * lands where the GM is looking rather than vanishing from a filtered board.
 */
export function NoteModal({ sceneName, onAdd, onClose }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const empty = !title.trim() && !text.trim();

  const add = async () => {
    setBusy(true);
    setError(null);
    const failed = await onAdd({ title: title.trim(), text: text.trim() });
    setBusy(false);
    if (failed) setError(failed);
    else onClose();
  };

  return (
    <Modal
      open
      onClose={busy ? undefined : onClose}
      title="Write a note"
      actions={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} why={empty ? "Give it a title or some text." : undefined} onClick={add}>
            {busy ? "Adding…" : "Put it on the shelf"}
          </Button>
        </>
      }
    >
      <Field label="Title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
      <Textarea
        label="What it says"
        rows={4}
        value={text}
        maxLength={10000}
        hint={sceneName ? `It goes in ${sceneName}.` : undefined}
        error={error}
        onChange={(e) => setText(e.target.value)}
      />
    </Modal>
  );
}

/**
 * Copy from another session (TB-004, TB-005): the other session's cards come
 * onto this shelf as well, one wiki card per entry as ever. Nothing on this
 * shelf is lost, so it is asked once and not confirmed (D12).
 */
export function CopyFromModal({ sessions, onCopy, onClose }) {
  const [source, setSource] = useState(sessions[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const copy = async () => {
    setBusy(true);
    setError(null);
    const failed = await onCopy(source);
    setBusy(false);
    if (failed) setError(failed);
    else onClose();
  };

  return (
    <Modal
      open
      onClose={busy ? undefined : onClose}
      title="Copy another session’s shelf"
      actions={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} onClick={copy}>
            {busy ? "Copying…" : "Copy its cards here"}
          </Button>
        </>
      }
    >
      <Select
        label="From"
        value={source}
        hint="Its cards are added to this shelf. Nothing here is replaced."
        error={error}
        onChange={(e) => setSource(e.target.value)}
        options={sessions.map((s) => ({
          value: s.id,
          label: s.title && s.number != null ? `${sessionLabel(s)} · ${s.title}` : sessionLabel(s),
        }))}
      />
    </Modal>
  );
}

const Kbd = ({ children }) => <kbd className="kbd">{children}</kbd>;

/**
 * The keys (TB-043 to TB-046, IS-009): what each does, and what a phone does
 * instead. Where they work is part of the answer (D117, WCAG 2.1.4): the
 * single keys only while you are on the board or the stage, so typing a
 * number into a note never puts a card on stage; Ctrl K anywhere.
 */
export function KeysSheet({ onClose }) {
  return (
    <Modal
      open
      onClose={onClose}
      className="modal--wide"
      title="At the table, without the mouse"
      actions={
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <table className="keys__tbl">
        <thead>
          <tr>
            <th scope="col">Keyboard</th>
            <th scope="col">Does</th>
            <th scope="col">On a phone</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>
              <Kbd>1</Kbd>–<Kbd>9</Kbd>
            </td>
            <td>Put that card on stage</td>
            <td>Tap it in the list</td>
          </tr>
          <tr>
            <td>
              <Kbd>→</Kbd> <Kbd>]</Kbd>
            </td>
            <td>Next card in the scene</td>
            <td>›</td>
          </tr>
          <tr>
            <td>
              <Kbd>←</Kbd> <Kbd>[</Kbd>
            </td>
            <td>Previous card</td>
            <td>‹</td>
          </tr>
          <tr>
            <td>
              <Kbd>Esc</Kbd>
            </td>
            <td>Clear the stage</td>
            <td>× on the stage</td>
          </tr>
          <tr>
            <td>
              <Kbd>Ctrl K</Kbd>
            </td>
            <td>Find</td>
            <td>—</td>
          </tr>
          <tr>
            <td>A card’s menu, then Move or Resize</td>
            <td>
              Arrows nudge it, <Kbd>Shift</Kbd> and an arrow further, <Kbd>Enter</Kbd> drops it, <Kbd>Esc</Kbd> puts
              it back
            </td>
            <td>—</td>
          </tr>
        </tbody>
      </table>
      <p className="form__hint">
        The single keys work while you are on the board or the stage, so typing in a note never moves the stage.
        Ctrl K works anywhere.
      </p>
    </Modal>
  );
}
