/**
 * The GM's forms and questions on the session page (SESS-1, #730): adding a
 * time, moving a pencilled-in one, editing the title, and the three questions
 * that cost something — removing a time, cancelling, and putting it to a vote
 * again.
 *
 * **Times are authored in the campaign's zone, and say so** ("Time · CDT"),
 * exactly as the session form does (lane 3, `SessionForm.jsx`): a GM sets a
 * game for eight o'clock at the table, and a laptop that travelled must not
 * shift it. D17 governs how an instant is *displayed*; these author them.
 *
 * Each question says what it costs in numbers (D12's middle tier): "The four
 * answers already given for it are deleted."
 */

import { useEffect, useId, useState } from "react";
import {
  Banner,
  Button,
  DateTime,
  Field,
  Form,
  FormActions,
  Icon,
  Modal,
  Textarea,
  useAsync,
} from "../../ui/index.js";
import { fetchReschedulePreview, updateSession } from "../../api/sessions.js";
import { utcIsoToZonedNaive, zonedNaiveToUtcIso } from "../../utils/datetime.js";
import { sessionLabel } from "../../vocabulary.js";
import { authoringZone, onDayAt, slotDay } from "./sessionText.js";
import { useEditToken } from "./useEditToken.js";

/** The most times a vote may offer, and the fewest. The server says so too. */
export const MAX_TIMES = 5;
export const MIN_TIMES = 2;

/** A picker value with a day *and* a time — the only kind that is an instant. */
const complete = (naive) => /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(naive || "");

function ZoneLabel({ word, zone }) {
  return (
    <>
      {word} <span className="faint form__zone">· {zone}</span>
    </>
  );
}

/* ── Adding a time (SE-119) ───────────────────────────────────────────────── */

/**
 * The non-destructive way to widen a vote. Up to five times; the form says so
 * only once it matters, and that sentence is also why Add it cannot be used.
 */
export function AddTime({ timeZone, near, full, busy, onAdd, onCancel }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState(null);
  const capId = useId();
  const submit = () => {
    if (full) return;
    if (!complete(value)) {
      setError("Pick a day and a time.");
      return;
    }
    setError(null);
    onAdd(zonedNaiveToUtcIso(value, timeZone));
  };
  return (
    <Form className="addtime" onSubmit={submit} aria-label="Another time">
      <span className="label">Another time</span>
      <DateTime
        label={
          <ZoneLabel word="Time" zone={authoringZone(timeZone, near ? new Date(near) : new Date())} />
        }
        value={value}
        onChange={(v) => {
          setValue(v ?? "");
          setError(null);
        }}
        error={error}
      />
      {full && (
        <p className="form__hint addtime__cap" id={capId}>
          <Icon name="warning" /> <b>A vote can offer at most 5 times.</b> Remove one first.
        </p>
      )}
      <FormActions>
        <Button
          type="submit"
          variant="primary"
          busy={busy}
          aria-disabled={full || undefined}
          aria-describedby={full ? capId : undefined}
        >
          Add the time
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── Moving a pencilled-in time (D99, #804) ───────────────────────────────── */

const STOPPED = {
  moved_by_hand: "which the GM moved by hand",
  cancelled: "which is canceled",
  played: "which has been played",
  voting: "which is still being voted on",
  pencilled: "which is only penciled in",
};

/**
 * What else a move takes with it, before the GM saves: in a series, the
 * sessions after it move where they would collide (D99). "Two later sessions
 * move with it: …", or where the walk stopped and why.
 */
export function RippleNote({ preview }) {
  if (!preview) return null;
  const moves = preview.moves ?? [];
  const stop = preview.stopped_at;
  const same = preview.same_day ?? [];
  return (
    <div className="form__hint ripple">
      {/* D299: a nudge, not a block. The way out is another day, or taking the
          other one out of the way. */}
      {same.map((s) => (
        <p key={s.session_id}>
          {sessionLabel(s)} is already on {onDayAt(s.when)}. Pick another day, or delete or cancel
          that one.
        </p>
      ))}
      {moves.length > 0 && (
        <p>
          {moves.length} later {moves.length === 1 ? "session moves" : "sessions move"}{" "}
          with it:{" "}
          {moves
            .map((m) => `${sessionLabel(m)}, ${slotDay(m.from ?? m.to)} → ${slotDay(m.to)}`)
            .join("; ")}
          .
        </p>
      )}
      {stop && (
        <p>
          It stops at {sessionLabel(stop)}, {STOPPED[stop.reason] ?? "which can’t move"}; that one
          stays where it is.
        </p>
      )}
    </div>
  );
}

/** What a move costs, said under the time (D99). */
const MOVE_COST = {
  pencilled: "The answers so far were about the old time, so Wayside Table clears them.",
  confirmed: "Wayside Table tells everyone who has answered and asks them again.",
};

/**
 * Move it (`SE-018`), for a pencilled-in or a confirmed session: one time,
 * entered in the campaign's zone. The answers so far were about the old time,
 * so the move clears them and everyone is asked again (D99) — which the form
 * says, because it is the cost.
 */
export function MoveIt({ session, busy, onMove, onCancel }) {
  const timeZone = session.campaign_timezone;
  const at = session.confirmed_time ?? session.time_slots?.[0]?.proposed_time ?? null;
  const cost = session.status === "confirmed" ? MOVE_COST.confirmed : MOVE_COST.pencilled;
  const [value, setValue] = useState(() => utcIsoToZonedNaive(at, timeZone));
  const [error, setError] = useState(null);
  const preview = useAsync(fetchReschedulePreview);
  const { run: runPreview } = preview;
  const iso = complete(value) ? zonedNaiveToUtcIso(value, timeZone) : null;
  const inSeries = Boolean(session.series_id);

  // Asked again whenever the time is a whole one; a newer ask drops an older
  // answer (`useAsync`), so the note is always about the time on screen.
  useEffect(() => {
    if (inSeries && iso) runPreview(session.id, iso);
  }, [inSeries, iso, session.id, runPreview]);

  const submit = () => {
    if (!iso) {
      setError("Pick a day and a time.");
      return;
    }
    onMove(iso);
  };

  return (
    <Form className="addtime" onSubmit={submit} aria-label="Move it to">
      <span className="label">Move it to</span>
      <DateTime
        label={<ZoneLabel word="Time" zone={authoringZone(timeZone, at ? new Date(at) : new Date())} />}
        value={value}
        onChange={(v) => {
          setValue(v ?? "");
          setError(null);
        }}
        error={error}
      />
      {inSeries && iso && preview.status === "done" && <RippleNote preview={preview.result} />}
      <p className="form__hint">{cost}</p>
      <FormActions>
        <Button type="submit" variant="primary" busy={busy}>
          Move the session
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/* ── Edit the title and description (SE-011, SE-020) ──────────────────────── */

/**
 * The title and what it is about, saved against the version the page loaded
 * (#403). Someone else's save in between is a 409, and then what the GM typed
 * stays in the boxes; loading the other version is theirs to ask for.
 */
export function EditDetails({ open, session, onClose, onSaved, onReload }) {
  const [title, setTitle] = useState(session.title ?? "");
  const [description, setDescription] = useState(session.description ?? "");
  const [clash, setClash] = useState(false);
  const about = (s) => JSON.stringify([s.title ?? "", s.description ?? ""]);
  const from = useEditToken(about(session), session.updated_at);
  const save = useAsync(async () => {
    try {
      await updateSession(session.id, {
        title: title.trim() || null,
        description: description.trim() || null,
        expected_updated_at: from.token,
      });
    } catch (e) {
      if (e?.status === 409) {
        setClash(true);
        return false;
      }
      throw e;
    }
    await onSaved();
    return true;
  });

  const loadTheirs = async () => {
    const fresh = await onReload();
    if (fresh) {
      setTitle(fresh.title ?? "");
      setDescription(fresh.description ?? "");
      from.begin(about(fresh), fresh.updated_at);
    }
    setClash(false);
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Edit the title and description"
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            busy={save.busy}
            onClick={async () => {
              const ok = await save.run();
              if (ok) onClose();
            }}
          >
            Save the title and description
          </Button>
        </>
      }
    >
      <Field
        label="Title"
        value={title}
        placeholder={sessionLabel(session)}
        maxLength={200}
        onChange={(e) => setTitle(e.target.value)}
      />
      <Textarea
        label="What it’s about"
        rows={3}
        value={description}
        maxLength={5000}
        onChange={(e) => setDescription(e.target.value)}
      />
      {clash && (
        <Banner
          kind="warn"
          title="Someone else changed this session while you were editing"
          actions={
            <Button size="sm" onClick={loadTheirs}>
              Load their changes
            </Button>
          }
        >
          Your edits are unsaved. Loading theirs replaces them.
        </Banner>
      )}
      {save.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t save your changes">
          What you typed is still here. Try Save again.
        </Banner>
      )}
    </Modal>
  );
}

/* ── Removing a time (SE-118) ─────────────────────────────────────────────── */

/** What removing a time costs, in numbers. */
export function removeCost(answers) {
  if (answers === 0) return "Nobody has answered for it yet. The other times keep their answers.";
  if (answers === 1) return "Wayside Table deletes the 1 answer already given for it. The other times keep theirs.";
  return `Wayside Table deletes the ${answers} answers already given for it. The other times keep theirs.`;
}

export function RemoveTime({ slot, answers, busy, onKeep, onRemove }) {
  return (
    <Modal
      open={Boolean(slot)}
      onClose={onKeep}
      title={slot ? `Remove ${slotDay(slot.proposed_time)} from the vote?` : ""}
      actions={
        <>
          <Button onClick={onKeep}>Keep the time</Button>
          <Button variant="danger" busy={busy} onClick={onRemove}>
            Remove the time
          </Button>
        </>
      }
    >
      <p>{removeCost(answers)}</p>
    </Modal>
  );
}

/* ── Cancelling (SE-023, D101) ────────────────────────────────────────────── */

/**
 * What cancelling costs, and why — "for the people you are telling", because
 * the reason goes into the email and the Discord notice (D101).
 */
export function CancelSession({ open, day, label, busy, onKeep, onCancel }) {
  const [reason, setReason] = useState("");
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={day ? `Cancel ${day}’s session?` : `Cancel ${label}?`}
      actions={
        <>
          <Button onClick={onKeep}>Keep the session</Button>
          <Button variant="danger" busy={busy} onClick={() => onCancel(reason)}>
            Cancel the session
          </Button>
        </>
      }
    >
      <p>
        Wayside Table tells everyone at the table, on Discord and by email if they asked for it. The
        notes and times stay, so you can put it back on the calendar later.
      </p>
      <Field
        label="Why, for the people you’re telling"
        value={reason}
        maxLength={500}
        placeholder="3 of us are out and I have no voice"
        onChange={(e) => setReason(e.target.value)}
      />
    </Modal>
  );
}

/* ── Deleting a session nothing has happened on (D298, #1156) ─────────────── */

/**
 * D12's confirmation for a removal that cannot be taken back: what happens, in
 * a sentence or two. Only offered while the server says `can_delete`, so
 * nobody was told about it and nothing is on it. A series session is not made
 * again.
 */
export function DeleteSession({ open, label, inSeries, busy, error, onKeep, onDelete }) {
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={`Delete ${label}?`}
      actions={
        <>
          <Button onClick={onKeep}>Keep the session</Button>
          <Button variant="danger" busy={busy} onClick={onDelete}>
            Delete the session
          </Button>
        </>
      }
    >
      <p>
        Wayside Table deletes it permanently and tells nobody. This can’t be undone.
        {inSeries ? " The series won’t make it again." : ""}
      </p>
      {error && (
        <p className="form__err" role="alert">
          <Icon name="warning" /> {error}
        </p>
      )}
    </Modal>
  );
}

/* ── Putting it to a vote (SE-019; Q-19, D100) ────────────────────────────── */

/**
 * "Start the vote again" on an open vote, and "Let the table vote instead" on
 * a pencilled-in session (D100): the same question, because it is the same
 * act — new times replace the old ones and every answer so far is cleared.
 * It says so first, in the danger colour, then asks for two to five times.
 *
 * `from` is `"vote"`, `"pencilled"` or `"confirmed"` (the confirmed page's
 * "Back to voting", which asks as a vote's does, less the "add one instead" it
 * has nothing to add to); `answers` is how many are lost.
 */
export function StartVote({ open, session, from, answers, busy, error, onClose, onStart, onAddInstead }) {
  const timeZone = session.campaign_timezone;
  const initial = () => {
    const now = (session.time_slots ?? []).map((s) => utcIsoToZonedNaive(s.proposed_time, timeZone));
    while (now.length < MIN_TIMES) now.push("");
    return now.slice(0, MAX_TIMES);
  };
  const [times, setTimes] = useState(initial);
  const [tooFew, setTooFew] = useState(false);
  // The zone's abbreviation near the times being offered, since summer time
  // moves it; now, when there are none yet.
  const near = session.time_slots?.[0]?.proposed_time;
  const zone = authoringZone(timeZone, near ? new Date(near) : new Date());

  const set = (i, v) => {
    setTimes((prev) => prev.map((t, j) => (j === i ? (v ?? "") : t)));
    setTooFew(false);
  };
  const submit = () => {
    const filled = times.filter(complete);
    if (filled.length < MIN_TIMES) {
      setTooFew(true);
      return;
    }
    onStart(filled.map((t) => zonedNaiveToUtcIso(t, timeZone)));
  };

  const lost =
    answers === 0
      ? null
      : from === "pencilled"
        ? `The vote replaces the ${answers === 1 ? "answer" : `${answers} answers`} so far.`
        : `Wayside Table deletes the ${answers === 1 ? "answer" : `${answers} answers`} you already have`;

  return (
    <Modal
      open={open}
      onClose={onClose}
      className="modal--wide"
      title={from === "pencilled" ? "Let the table vote instead?" : "Put this back to a vote?"}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="danger" busy={busy} onClick={submit}>
            Start the vote
          </Button>
        </>
      }
    >
      {from === "pencilled" ? (
        <p>
          {lost ? <b className="modal__danger">{lost}</b> : "Nobody has answered yet."} Wayside Table
          asks everyone to vote on the times below.
        </p>
      ) : (
        <>
          <p>
            {lost ? (
              <>
                <b className="modal__danger">{lost}</b>, and Wayside Table asks everyone again.
              </>
            ) : (
              "Nobody has answered yet. Wayside Table asks everyone again."
            )}
          </p>
          {/* Only where there is a vote to add a time to: a confirmed
              session going back to voting has none yet. */}
          {onAddInstead && (
            <p>
              To offer another time and keep every answer,{" "}
              <Button variant="ghost" size="sm" onClick={onAddInstead}>
                add a time instead
              </Button>
              .
            </p>
          )}
        </>
      )}

      <span className="label">Times to vote on</span>
      <div className="startvote__times">
        {times.map((t, i) => (
          <div key={i} className="startvote__row">
            <DateTime
              label={<ZoneLabel word={`Time ${i + 1}`} zone={zone} />}
              value={t}
              onChange={(v) => set(i, v)}
            />
            {times.length > MIN_TIMES && (
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Remove time ${i + 1}`}
                onClick={() => setTimes((prev) => prev.filter((_, j) => j !== i))}
              >
                Remove the time
              </Button>
            )}
          </div>
        ))}
      </div>
      {times.length < MAX_TIMES && (
        <Button variant="ghost" size="sm" onClick={() => setTimes((prev) => [...prev, ""])}>
          <Icon name="add" /> Add another time
        </Button>
      )}
      {tooFew && (
        <p className="form__err" role="alert">
          <Icon name="warning" /> <b>Offer at least 2 times.</b> 1 time isn’t a vote. To set a time,
          move the session instead.
        </p>
      )}
      {error && (
        <p className="form__err">
          <Icon name="warning" /> {error}
        </p>
      )}
    </Modal>
  );
}

/* ── Mark as played (SE-022, D52) ─────────────────────────────────────────── */

/**
 * D12's middle tier: what happens, in a sentence, before it happens. Marking
 * it played is undone from the Sessions list ("Mark as not played"), so it
 * asks rather than warns.
 */
export function MarkPlayed({ open, label, busy, onKeep, onMark }) {
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={`Mark ${label} as played?`}
      actions={
        <>
          <Button onClick={onKeep}>Leave it unplayed</Button>
          <Button variant="primary" busy={busy} onClick={onMark}>
            Mark as played
          </Button>
        </>
      }
    >
      <p>
        It moves to Played, and Wayside Table stops asking who’s in. Wayside Table processes any
        recording as usual.
      </p>
    </Modal>
  );
}

/* ── Putting a cancelled session back (CA-150) ────────────────────────────── */

/** What happens, and what stays: why it was called off is kept (D101). */
export function PutBack({ open, label, session, busy, onKeep, onPutBack }) {
  // As the server decides it: with no time still ahead, nobody is told.
  const ahead = session.confirmed_time
    ? new Date(session.confirmed_time) > new Date()
    : (session.time_slots ?? []).some((s) => new Date(s.proposed_time) > new Date());
  return (
    <Modal
      open={open}
      onClose={onKeep}
      title={`Put ${label} back on the calendar?`}
      actions={
        <>
          <Button onClick={onKeep}>Leave it canceled</Button>
          <Button variant="primary" busy={busy} onClick={onPutBack}>
            Put it back on the calendar
          </Button>
        </>
      }
    >
      <p>
        {ahead
          ? "It goes back to Upcoming as it was, and Wayside Table tells everyone."
          : "It goes back to Upcoming as it was. Its time has passed, so Wayside Table doesn’t tell anyone."}{" "}
        Why it was canceled stays in its history.
      </p>
    </Modal>
  );
}
