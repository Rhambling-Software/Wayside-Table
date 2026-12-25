/**
 * Moving a cancelled session's notes (CA-149, CA-194 to CA-196; the drawing's
 * `mergeModal`, under SESS-7; #730).
 *
 * Into another session of the campaign, each named with its number, its date
 * and what state it is in, because "Session 14" alone does not say whether it
 * has happened. The note is editable before it lands — it was written for an
 * evening that never happened — and the modal says, before anything is sent,
 * that it **replaces** the table note there rather than adding to it, or that
 * there is none there yet.
 *
 * The move itself is `moveTableNote`, the one the Sessions list's "Merge
 * notes" uses (#811).
 */

import { useEffect, useMemo, useState } from "react";
import { Banner, Busy, Button, Icon, Modal, Select, Textarea, useAsync } from "../../ui/index.js";
import { fetchSessionNotes, fetchSessions } from "../../api/sessions.js";
import { moveTableNote } from "../../components/session/moveNotes.js";
import { sessionLabel } from "../../vocabulary.js";
import { slotDay } from "./sessionText.js";

const STATE_WORDS = {
  confirmed: "confirmed",
  in_progress: "being played",
  completed: "played",
};

/** "finding a time", "penciled in", "confirmed", "played". */
function stateOf(s) {
  if (s.status === "proposed") return s.scheduling_mode === "tentative" ? "penciled in" : "finding a time";
  return STATE_WORDS[s.status] ?? s.status;
}

/** "Session 14 · Mon, Sep 22 · confirmed", with the title when it has one. */
export function targetName(s) {
  return [
    sessionLabel(s),
    s.number != null ? s.title : null,
    s.confirmed_time ? slotDay(s.confirmed_time) : null,
    stateOf(s),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Where a note can go: not here, and not another evening that was called off. */
export function targetsOf(sessions, sourceId) {
  const list = (Array.isArray(sessions) ? sessions : []).filter(
    (s) => s.id !== sourceId && s.status !== "cancelled",
  );
  const upcoming = list
    .filter((s) => s.status !== "completed")
    .sort((a, b) => (Date.parse(a.confirmed_time) || Infinity) - (Date.parse(b.confirmed_time) || Infinity));
  const played = list
    .filter((s) => s.status === "completed")
    .sort((a, b) => (Date.parse(b.confirmed_time) || 0) - (Date.parse(a.confirmed_time) || 0));
  return [...upcoming, ...played];
}

export default function MoveNotes({ source, note, onClose, onMoved }) {
  const label = sessionLabel(source);
  const [text, setText] = useState(note ?? "");
  const [target, setTarget] = useState("");

  const list = useAsync(fetchSessions);
  const { run: runList } = list;
  useEffect(() => {
    runList(source.campaign_id).then((all) => {
      const first = targetsOf(all, source.id)[0];
      if (first) setTarget((t) => t || first.id);
    });
  }, [source.campaign_id, source.id, runList]);
  const targets = useMemo(
    () => targetsOf(list.status === "done" ? list.result : [], source.id),
    [list.status, list.result, source.id],
  );
  const into = targets.find((t) => t.id === target) ?? null;

  // Whether the target already has a table note: that is what "replaces"
  // is about.
  const theirs = useAsync(fetchSessionNotes);
  const { run: runTheirs } = theirs;
  useEffect(() => {
    if (target) runTheirs(target);
  }, [target, runTheirs]);
  const hasOne = theirs.status === "done" && Boolean((theirs.result?.table?.content || "").trim());

  const move = useAsync(async () => {
    await moveTableNote(target, text);
    await onMoved(into);
  });

  const why = !target
    ? list.busy || list.status === "idle"
      ? "Wayside Table is still loading the sessions."
      : "There’s no other session to move it into."
    : !text.trim()
      ? "There’s nothing to move."
      : undefined;

  return (
    <Modal
      open
      onClose={onClose}
      className="modal--wide"
      title={`Move the notes from ${label}`}
      actions={
        <>
          <Button onClick={onClose} disabled={move.busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={move.busy} why={why} onClick={() => move.run()}>
            Move the notes
          </Button>
        </>
      }
    >
      {list.failed ? (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the other sessions"
          actions={
            <Button size="sm" onClick={() => list.retry()}>
              Try again
            </Button>
          }
        >
          Nothing has moved.
        </Banner>
      ) : list.status !== "done" ? (
        <Busy>Loading the sessions…</Busy>
      ) : (
        <Select
          label="Into"
          value={target}
          disabled={move.busy}
          onChange={(e) => setTarget(e.target.value)}
        >
          {targets.length === 0 && <option value="">No other session</option>}
          {targets.map((t) => (
            <option key={t.id} value={t.id}>
              {targetName(t)}
            </option>
          ))}
        </Select>
      )}
      <Textarea
        label="The note, as it will read"
        rows={5}
        value={text}
        disabled={move.busy}
        placeholder={`${label} had no note for the table. Write one here, or cancel.`}
        onChange={(e) => setText(e.target.value)}
      />
      {into &&
        theirs.status === "done" &&
        (hasOne ? (
          <p className="form__hint">
            <Icon name="warning" /> <b>This replaces the table note on {sessionLabel(into)}.</b> It
            doesn’t add to it.
          </p>
        ) : (
          <p className="form__hint">{sessionLabel(into)} has no table note yet.</p>
        ))}
      {move.failed && (
        <p className="form__err">
          <Icon name="warning" /> Wayside Table couldn’t move the notes. Nothing changed. Try again.
        </p>
      )}
    </Modal>
  );
}
