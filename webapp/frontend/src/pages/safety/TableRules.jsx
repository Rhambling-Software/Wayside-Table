/**
 * Table rules & safety — `/campaigns/:id/safety` (CAMP-18, #121; lane 7,
 * #733; the drawing is `lane6.html`'s `safetyDoc`).
 *
 * What this table has agreed to leave out of the game (**lines**) and what
 * happens off-screen (**veils**). Everyone in the campaign reads it; a GM
 * changes it; anyone can add to it **anonymously**.
 *
 * - **The player's page** (IS-207, IS-208, IS-017): the two lists, the
 *   suggest card, and the foot saying that a spoken word counts as much.
 * - **The GM's page** (IS-209, IS-212) adds "Waiting for you", the one queue
 *   that suggestions from here and concerns flagged from a session share, and
 *   the lists' Edit, Remove and "+ Add". Remove is immediate, with Undo (D12's
 *   first tier; the server keeps the entry). Adding a waiting one opens its
 *   wording for the GM to adjust; dismissing it deletes it, with no undo,
 *   because there is nothing to keep.
 *
 * **Nothing on this page could name a sender, because nothing the server has
 * could** (#121). A waiting row says what, which session, and which *day*
 * (T3(a)); an entry carries no "from a suggestion". The page does not try to
 * soften that into "probably" anywhere.
 *
 * **D20.** This is not a page anybody opens every week, and its sentences are
 * the reason somebody presses Send — so the lead, the promise on the card and
 * the foot are all kept as drawn.
 *
 * **No GM is ever named (T10(b), D174)**, only counted, from the member
 * list; a failure to read that list only loses the count ("the GMs"), never
 * the page.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  Icon,
  InlineError,
  Modal,
  Section,
  SectionBoundary,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { fetchMembers } from "../../api/campaigns.js";
import {
  acceptSubmission,
  addSafetyEntry,
  dismissSubmission,
  fetchSafety,
  removeSafetyEntry,
  restoreSafetyEntry,
  updateSafetyEntry,
} from "../../api/safety.js";
import { TABLE_RULES, sessionLabel } from "../../vocabulary.js";
import { plainError } from "../../utils/plainError.js";
import { SuggestCard } from "./SuggestCard.jsx";
import { gmNamesOf, sentOn, whoChangesIt } from "./words.js";
import "./TableRules.css";

/** A line or a veil is a phrase, not an essay (the server's own limit). */
export const ENTRY_MAX = 500;

const LISTS = {
  line: {
    key: "lines",
    title: "Lines",
    icon: "no",
    gloss: "not in this game at all",
    add: "+ Add a line",
    one: "line",
  },
  veil: {
    key: "veils",
    title: "Veils",
    icon: "maybe",
    gloss: "can happen, off-screen",
    add: "+ Add a veil",
    one: "veil",
  },
};

const byPlace = (a, b) => a.sort - b.sort || String(a.created_at).localeCompare(String(b.created_at));

/** The page's data with one entry put where it now belongs — or taken out. */
export function placeEntry(data, entry) {
  const lines = data.lines.filter((e) => e.id !== entry.id);
  const veils = data.veils.filter((e) => e.id !== entry.id);
  if (!entry.removed_at) (entry.kind === "line" ? lines : veils).push(entry);
  return { ...data, lines: lines.sort(byPlace), veils: veils.sort(byPlace) };
}

/** "A veil, suggested", "A concern, from Session 13" — what a waiting row is. */
export function waitingChip(submission) {
  switch (submission.kind) {
    case "line":
      return "A line, suggested";
    case "veil":
      return "A veil, suggested";
    case "unsure":
      return "Line or veil, not sure which";
    default:
      return submission.session ? `A concern, from ${sessionLabel(submission.session)}` : "A concern";
  }
}

const tooLong = (text) =>
  text.trim().length > ENTRY_MAX ? `A line or veil can be at most ${ENTRY_MAX} characters.` : null;

/* ── A line or a veil ─────────────────────────────────────────────────────── */

function EntryRow({ entry, canEdit, onSave, onRemove }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(entry.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const editRef = useRef(null);
  const moved = useRef(false);

  useEffect(() => {
    if (!moved.current) return;
    if (!editing) editRef.current?.focus();
  }, [editing]);

  const stop = () => {
    moved.current = true;
    setEditing(false);
    setText(entry.text);
    setError(null);
  };

  const save = async () => {
    const wrong = !text.trim() ? "A line or veil can’t be empty." : tooLong(text);
    if (wrong) {
      setError(wrong);
      return;
    }
    if (text.trim() === entry.text) {
      stop();
      return;
    }
    setBusy(true);
    setError(null);
    const failed = await onSave(entry, text.trim());
    setBusy(false);
    if (failed) setError(failed);
    else {
      moved.current = true;
      setEditing(false);
    }
  };

  if (editing) {
    return (
      <li className="rules__editing">
        <form
          className="rules__form"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <input
            className="field rules__field"
            aria-label={`Edit this ${LISTS[entry.kind].one}`}
            value={text}
            // eslint-disable-next-line jsx-a11y/no-autofocus -- opened by the Edit just pressed
            autoFocus
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                stop();
              }
            }}
          />
          <span className="rules__acts">
            <Button size="sm" variant="primary" type="submit" busy={busy}>
              Save
            </Button>
            <Button size="sm" onClick={stop}>
              Cancel
            </Button>
          </span>
        </form>
        {error && <InlineError>{error}</InlineError>}
      </li>
    );
  }

  return (
    <li>
      <span className="rules__t">{entry.text}</span>
      {canEdit && (
        <span className="rules__acts">
          <Button
            size="sm"
            variant="ghost"
            ref={editRef}
            aria-label={`Edit “${entry.text}”`}
            onClick={() => {
              setText(entry.text);
              setEditing(true);
            }}
          >
            Edit
          </Button>
          <Button size="sm" variant="ghost" aria-label={`Remove “${entry.text}”`} onClick={() => onRemove(entry)}>
            Remove
          </Button>
        </span>
      )}
    </li>
  );
}

function AddEntry({ kind, onAdd }) {
  const list = LISTS[kind];
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const openRef = useRef(null);
  const moved = useRef(false);

  useEffect(() => {
    if (moved.current && !open) openRef.current?.focus();
  }, [open]);

  const close = () => {
    moved.current = true;
    setOpen(false);
    setText("");
    setError(null);
  };

  const add = async () => {
    const wrong = !text.trim() ? "A line or veil can’t be empty." : tooLong(text);
    if (wrong) {
      setError(wrong);
      return;
    }
    setBusy(true);
    setError(null);
    const failed = await onAdd(kind, text.trim());
    setBusy(false);
    if (failed) setError(failed);
    else {
      // Stays open for the next one: agreeing a table's lines is usually a
      // handful at once, and the field is where the GM's hands already are.
      setText("");
    }
  };

  if (!open) {
    return (
      <div className="qb-safety__add">
        <Button variant="ghost" ref={openRef} onClick={() => setOpen(true)}>
          {list.add}
        </Button>
      </div>
    );
  }
  return (
    <form
      className="qb-safety__add rules__form"
      onSubmit={(e) => {
        e.preventDefault();
        add();
      }}
    >
      <input
        className="field rules__field"
        aria-label={`A new ${list.one}`}
        value={text}
        // eslint-disable-next-line jsx-a11y/no-autofocus -- opened by the "+ Add" just pressed
        autoFocus
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            close();
          }
        }}
      />
      <span className="rules__acts">
        <Button size="sm" variant="primary" type="submit" busy={busy}>
          Add
        </Button>
        <Button size="sm" onClick={close}>
          Stop adding
        </Button>
      </span>
      {error && <InlineError className="rules__err">{error}</InlineError>}
    </form>
  );
}

function EntryList({ kind, entries, canEdit, onSave, onRemove, onAdd, notice, headRef }) {
  const list = LISTS[kind];
  return (
    <Section
      id={list.key}
      title={
        <span tabIndex={-1} ref={headRef}>
          <Icon name={list.icon} /> {list.title} <span className="faint qb-safety__gloss">· {list.gloss}</span>
        </span>
      }
    >
      {notice}
      {entries.length ? (
        <ul className="rules">
          {entries.map((entry) => (
            <EntryRow key={entry.id} entry={entry} canEdit={canEdit} onSave={onSave} onRemove={onRemove} />
          ))}
        </ul>
      ) : (
        <p className="muted">Nothing agreed yet.</p>
      )}
      {canEdit && <AddEntry kind={kind} onAdd={onAdd} />}
    </Section>
  );
}

/* ── The queue ────────────────────────────────────────────────────────────── */

function WaitingRow({ submission, onAccept, onDismiss }) {
  const day = sentOn(submission.submitted_on);
  const add = (kind, primary, label) => (
    <Button size="sm" variant={primary ? "primary" : "default"} onClick={() => onAccept(submission, kind)}>
      {label}
    </Button>
  );
  let acts;
  if (submission.kind === "concern") acts = add("veil", false, "Add a veil for it");
  else if (submission.kind === "line")
    acts = (
      <>
        {add("line", true, "Add as a line")}
        {add("veil", false, "Add as a veil")}
      </>
    );
  else if (submission.kind === "veil")
    acts = (
      <>
        {add("veil", true, "Add as a veil")}
        {add("line", false, "Add as a line")}
      </>
    );
  else
    acts = (
      <>
        {add("line", false, "Add as a line")}
        {add("veil", false, "Add as a veil")}
      </>
    );
  return (
    <li>
      <span className="rules__t">
        <Chip>{waitingChip(submission)}</Chip> {submission.text}
        {day && <span className="faint"> · {day}</span>}
      </span>
      <span className="rules__acts">
        {acts}
        <Button size="sm" variant="ghost" onClick={() => onDismiss(submission)}>
          Dismiss
        </Button>
      </span>
    </li>
  );
}

function AcceptDialog({ submission, kind, onAdd, onClose }) {
  const concern = submission.kind === "concern";
  // A suggestion is offered in its own words for the GM to adjust; a concern
  // is a story about a scene, not a line, so the GM writes the veil.
  const [text, setText] = useState(concern ? "" : submission.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const quoteId = useId();

  const add = async () => {
    const wrong = !text.trim() ? "Write how it will read first." : tooLong(text);
    if (wrong) {
      setError(wrong);
      return;
    }
    setBusy(true);
    setError(null);
    const failed = await onAdd(submission, kind, text.trim());
    setBusy(false);
    if (failed) setError(failed);
  };

  return (
    <Modal
      open
      onClose={() => !busy && onClose()}
      title={concern ? "Add a veil for it" : `Add it as a ${LISTS[kind].one}`}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={busy} onClick={add}>
            Add it
          </Button>
        </>
      }
    >
      {concern && (
        <blockquote className="qb-safety__quote" id={quoteId}>
          {submission.text}
        </blockquote>
      )}
      <Field
        label="As it will read"
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-describedby={concern ? quoteId : undefined}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            add();
          }
        }}
        error={error}
      />
    </Modal>
  );
}

function DismissDialog({ submission, onDismiss, onClose }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const what = submission.kind === "concern" ? "concern" : "suggestion";
  return (
    <Modal
      open
      onClose={() => !busy && onClose()}
      title={`Dismiss this ${what}?`}
      actions={
        <>
          <Button onClick={onClose}>Keep it</Button>
          <Button
            variant="primary"
            busy={busy}
            onClick={async () => {
              setBusy(true);
              setError(null);
              const failed = await onDismiss(submission);
              setBusy(false);
              if (failed) setError(failed);
            }}
          >
            Dismiss it
          </Button>
        </>
      }
    >
      <p>It is deleted. Nothing about it is kept, and there was never a name on it.</p>
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function TableRules() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const [page, setPage] = useState({ id: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const [members, setMembers] = useState({ id: null, list: [] });
  // One notice at a time, in the section it is about: Undo after a Remove,
  // or what did not happen.
  const [notice, setNotice] = useState(null);
  const [undoing, setUndoing] = useState(false);
  const [dialog, setDialog] = useState(null);
  const [focusTo, setFocusTo] = useState(null);
  const undoRef = useRef(null);
  const waitingHead = useRef(null);
  const lineHead = useRef(null);
  const veilHead = useRef(null);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchSafety(campaignId, { signal: ctrl.signal })
      .then((data) => setPage({ id: campaignId, data, error: null }))
      .catch((error) => {
        if (error?.name !== "AbortError") setPage({ id: campaignId, data: null, error });
      });
    return () => ctrl.abort();
  }, [campaignId, attempt]);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchMembers(campaignId, { signal: ctrl.signal })
      .then((list) => setMembers({ id: campaignId, list: Array.isArray(list) ? list : [] }))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId]);

  // Where focus goes when the thing it was on has gone (a row accepted or
  // dismissed, a removed entry's Undo).
  useEffect(() => {
    if (!focusTo) return;
    const target = { undo: undoRef, waiting: waitingHead, line: lineHead, veil: veilHead }[focusTo.to];
    target?.current?.focus();
  }, [focusTo]);

  const data = page.id === campaignId ? page.data : null;
  const error = page.id === campaignId ? page.error : null;
  const setData = useCallback((fn) => setPage((p) => ({ ...p, data: fn(p.data) })), []);

  if (!data) {
    return (
      <Doc className="qb qb-safety" label={TABLE_RULES} title={TABLE_RULES}>
        {error ? (
          <Banner
            kind="warn"
            title="Wayside Table couldn’t load Table rules & safety"
            actions={
              <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
                Try again
              </Button>
            }
          >
            Nothing on it has changed.
          </Banner>
        ) : (
          <Busy>Loading the table’s rules…</Busy>
        )}
      </Doc>
    );
  }

  const gm = Boolean(data.can_edit);
  const memberList = members.id === campaignId ? members.list : [];
  const names = gmNamesOf(memberList, { except: gm ? user?.id : null });
  const waiting = gm ? (data.waiting ?? []) : [];

  /* ── What the GM does ─────────────────────────────────────────────────── */

  const say = (where, title, text, extra = {}) => setNotice({ where, title, text, ...extra });

  const save = async (entry, text) => {
    try {
      const saved = await updateSafetyEntry(campaignId, entry.id, { text });
      setData((d) => placeEntry(d, saved));
      return null;
    } catch (e) {
      return plainError(e, "Wayside Table couldn’t save that. It still reads as it did. Try again.");
    }
  };

  const add = async (kind, text) => {
    try {
      const added = await addSafetyEntry(campaignId, { kind, text });
      setData((d) => placeEntry(d, added));
      if (notice?.where === kind) setNotice(null);
      return null;
    } catch (e) {
      return plainError(e, `Wayside Table couldn’t add that ${LISTS[kind].one}. Try again.`);
    }
  };

  const remove = async (entry) => {
    setNotice(null);
    try {
      const gone = await removeSafetyEntry(campaignId, entry.id);
      setData((d) => placeEntry(d, { ...entry, ...gone, removed_at: gone?.removed_at ?? "now" }));
      say(entry.kind, `Removed “${entry.text}”`, null, { undo: entry });
      setFocusTo({ to: "undo" });
    } catch (e) {
      say(entry.kind, `Wayside Table couldn’t remove “${entry.text}”`, plainError(e, "It’s still on the list. Try again."), {
        retry: () => remove(entry),
      });
    }
  };

  const undo = async (entry) => {
    setUndoing(true);
    try {
      const back = await restoreSafetyEntry(campaignId, entry.id);
      setData((d) => placeEntry(d, { ...entry, ...back, removed_at: null }));
      setNotice(null);
      setFocusTo({ to: entry.kind });
    } catch (e) {
      say(entry.kind, `“${entry.text}” didn’t come back`, plainError(e, "It is still removed."), {
        retry: () => undo(entry),
      });
    } finally {
      setUndoing(false);
    }
  };

  const afterQueue = (left) => {
    setDialog(null);
    setFocusTo({ to: left > 0 ? "waiting" : "line" });
  };

  const accept = async (submission, kind, text) => {
    try {
      const entry = await acceptSubmission(campaignId, submission.id, { kind, text });
      setData((d) => ({
        ...placeEntry(d, entry),
        waiting: (d.waiting ?? []).filter((s) => s.id !== submission.id),
      }));
      afterQueue(waiting.length - 1);
      return null;
    } catch (e) {
      if (e?.status === 404) {
        setData((d) => ({ ...d, waiting: (d.waiting ?? []).filter((s) => s.id !== submission.id) }));
        setDialog(null);
        say("waiting", "That one is no longer waiting", "Another GM has already added or dismissed it.");
        setFocusTo({ to: "waiting" });
        return null;
      }
      return plainError(e, "Wayside Table couldn’t add it. It’s still waiting. Try again.");
    }
  };

  const dismiss = async (submission) => {
    try {
      await dismissSubmission(campaignId, submission.id);
      setData((d) => ({ ...d, waiting: (d.waiting ?? []).filter((s) => s.id !== submission.id) }));
      afterQueue(waiting.length - 1);
      return null;
    } catch (e) {
      if (e?.status === 404) {
        setData((d) => ({ ...d, waiting: (d.waiting ?? []).filter((s) => s.id !== submission.id) }));
        setDialog(null);
        say("waiting", "That one is no longer waiting", "Another GM has already added or dismissed it.");
        setFocusTo({ to: "waiting" });
        return null;
      }
      return plainError(e, "Wayside Table couldn’t dismiss it. It’s still waiting. Try again.");
    }
  };

  const noticeFor = (where) =>
    notice?.where === where ? (
      <Banner
        kind={notice.undo ? "quiet" : "warn"}
        className="qb-safety__notice"
        title={notice.title}
        actions={
          notice.undo ? (
            <Button size="sm" ref={undoRef} busy={undoing} onClick={() => undo(notice.undo)}>
              Undo
            </Button>
          ) : (
            <>
              {notice.retry && (
                <Button
                  size="sm"
                  onClick={() => {
                    const again = notice.retry;
                    setNotice(null);
                    again();
                  }}
                >
                  Try again
                </Button>
              )}
              <Button size="sm" variant="ghost" aria-label="Dismiss" onClick={() => setNotice(null)}>
                <Icon name="close" />
              </Button>
            </>
          )
        }
      >
        {notice.text}
      </Banner>
    ) : null;

  return (
    <Doc
      className="qb qb-safety"
      label={TABLE_RULES}
      title={TABLE_RULES}
      lead={`What this table has agreed to leave out of the game, and what happens off-screen. Everyone can read it; ${whoChangesIt({ gm, names })}.`}
    >
      {gm && (waiting.length > 0 || notice?.where === "waiting") && (
        <Section
          first
          id="waiting"
          title={
            <span tabIndex={-1} ref={waitingHead}>
              <Icon name="needs-you" /> Waiting for you{" "}
              {waiting.length > 0 && <span className="faint qb-safety__gloss">· {waiting.length}</span>}
            </span>
          }
        >
          {waiting.length > 0 && (
            <p className="faint qb-safety__small qb-safety__nobody">
              Nobody’s name is on these. There is no way to find out who sent them.
            </p>
          )}
          {noticeFor("waiting")}
          {waiting.length > 0 && (
            <ul className="rules">
              {waiting.map((s) => (
                <WaitingRow
                  key={s.id}
                  submission={s}
                  onAccept={(sub, kind) => setDialog({ kind: "accept", submission: sub, as: kind })}
                  onDismiss={(sub) => setDialog({ kind: "dismiss", submission: sub })}
                />
              ))}
            </ul>
          )}
        </Section>
      )}

      <SectionBoundary name="Lines">
        <EntryList
          kind="line"
          entries={data.lines}
          canEdit={gm}
          onSave={save}
          onRemove={remove}
          onAdd={add}
          notice={noticeFor("line")}
          headRef={lineHead}
        />
      </SectionBoundary>
      <SectionBoundary name="Veils">
        <EntryList
          kind="veil"
          entries={data.veils}
          canEdit={gm}
          onSave={save}
          onRemove={remove}
          onAdd={add}
          notice={noticeFor("veil")}
          headRef={veilHead}
        />
      </SectionBoundary>

      {!gm && (
        <Section>
          <SuggestCard campaignId={campaignId} gmNames={names} />
        </Section>
      )}

      <p className="faint qb-safety__foot">
        Anyone can stop or skip a scene at the table by saying so. Nothing here replaces that; it is for what is
        easier to write than to say.
      </p>

      {dialog?.kind === "accept" && (
        <AcceptDialog
          key={dialog.submission.id}
          submission={dialog.submission}
          kind={dialog.as}
          onAdd={accept}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "dismiss" && (
        <DismissDialog
          key={dialog.submission.id}
          submission={dialog.submission}
          onDismiss={dismiss}
          onClose={() => setDialog(null)}
        />
      )}
    </Doc>
  );
}
