/**
 * The quick note (IS-381; D54 as amended by D112; the drawing's `quickNote`).
 *
 * A running log beside the table: a line typed here and kept with Enter goes
 * to the end of the session's **GMs' notes** — a GM has no "just me" note
 * under D97, so a co-GM sees it too — and is there afterwards on the session
 * page. **The server stamps it** with the time into the recording while this
 * session is recording, and with nothing otherwise, so the stamp is always the
 * recording's own clock rather than this screen's.
 *
 * The log is the end of that note, one line to a row, a stamp split off into
 * its own column. It is the note, not this screen's memory: a line a co-GM
 * adds, or one the bot's `/note` sends, turns up on the next refresh.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Icon } from "../../ui/index.js";
import { addQuickNote, fetchSessionNotes } from "../../api/sessions.js";
import { quickNoteWhere } from "../../vocabulary.js";

/** The lines of the note shown in the log: its last few. */
const SHOWN = 6;
const STAMP = /^\[(\d+:\d{2}:\d{2})\]\s*(.*)$/;

/** "[1:12:40] Tomás wants a word" → { at: "1:12:40", text: "Tomás wants a word" }. */
export function logLines(content, max = SHOWN) {
  if (!content) return [];
  return content
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .slice(-max)
    .map((line) => {
      const m = STAMP.exec(line);
      return m ? { at: m[1], text: m[2] } : { at: null, text: line };
    });
}

export function QuickNote({ session, recording, canRecord = true, refreshKey }) {
  const sessionId = session.id;
  const [content, setContent] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const hintId = useId();
  const listRef = useRef(null);

  const load = useCallback(
    () =>
      fetchSessionNotes(sessionId)
        .then((notes) => setContent(notes?.gm?.content ?? ""))
        // Without the log the box still keeps lines; the log fills in on the
        // next refresh.
        .catch(() => {}),
    [sessionId],
  );

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const lines = logLines(content);

  // The newest line is the one to see.
  const count = lines.length;
  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [count, content]);

  const keep = async () => {
    const line = text.trim();
    if (!line || busy) return;
    setBusy(true);
    setError(null);
    try {
      const out = await addQuickNote(sessionId, line);
      setContent(out?.note?.content ?? ((content ? `${content}\n` : "") + out.line));
      setText("");
    } catch (e) {
      setError(
        e?.status === 422 && e.message
          ? e.message
          : "Wayside Table couldn’t keep the note. What you wrote is still here. Press Enter to try again.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="qnote" aria-label="Quick note">
      <span className="label">
        <Icon name="note" /> Quick note
      </span>
      {lines.length > 0 && (
        <ul className="qn" ref={listRef}>
          {lines.map((l, i) => (
            <li key={`${i}-${l.at}-${l.text}`}>
              <span className="qn__t">{l.at ?? ""}</span>
              <span>{l.text}</span>
            </li>
          ))}
        </ul>
      )}
      <textarea
        className="note"
        rows={2}
        aria-label="Quick note"
        aria-describedby={hintId}
        aria-invalid={error ? true : undefined}
        aria-busy={busy || undefined}
        placeholder={
          recording
            ? "Stamped with the recording time"
            : canRecord
              ? "Not recording, so it has no time on it"
              : "Anything to remember"
        }
        value={text}
        readOnly={busy}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            keep();
          }
        }}
      />
      {busy && (
        <p className="qn__where" role="status">
          <span className="spin" aria-hidden="true" /> Keeping it…
        </p>
      )}
      {error && (
        <p className="qn__err" role="alert">
          <Icon name="warning" /> {error}
        </p>
      )}
      <p className="qn__where" id={hintId}>
        {quickNoteWhere(session)}
        <span className="sr-only"> Enter keeps the line.</span>
      </p>
    </section>
  );
}
