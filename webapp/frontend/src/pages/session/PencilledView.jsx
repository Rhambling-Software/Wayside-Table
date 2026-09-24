/**
 * A session pencilled in (SESS-1, D50; the drawing's `pencilledDoc`; #730).
 *
 * A time with a question mark on it. Players can say whether they could make
 * it — a **soft** answer: no reminder, nothing in anyone's calendar — and the
 * GM has something to go on when deciding whether to confirm. The answers
 * carry over when it is confirmed, so nobody is asked twice.
 *
 * **The GM is not asked.** The drawing's first render asked the GM who had
 * pencilled it in whether they could make it, and that was the fault it was
 * redrawn to fix. The GM gets Confirm it, Move it and Manage instead, and is
 * not counted in "3 of 5 have said".
 */

import { useEffect, useState } from "react";
import { Banner, Busy, Button, Icon, Section, useAsync } from "../../ui/index.js";
import { fetchRsvps, setMyRsvp } from "../../api/sessions.js";
import AnswerButtons from "../../components/session/AnswerButtons.jsx";
import NotesPanel from "../../components/session/NotesPanel.jsx";
import Roster from "../../components/session/Roster.jsx";
import { COULD_YOU_MAKE_IT, NOTES, WHEN } from "../../vocabulary.js";
import { whenText } from "../../utils/when.js";
import { ManageMenu } from "./SessionHead.jsx";
import { MoveIt, StartVote } from "./forms.jsx";
import { tableDayIfOther, weekdayOf } from "./sessionText.js";

/** The sections this view draws, in order, for the Contents (#730). */
export const PENCILLED_SECTIONS = [
  { id: "when", label: WHEN },
  { id: "who", label: COULD_YOU_MAKE_IT },
  { id: "notes", label: NOTES },
];

/** The one time a pencilled-in session has, or null for one with none yet. */
export const pencilledAt = (session) => session.time_slots?.[0]?.proposed_time ?? null;

/** "Pencilled in for Monday. Not fixed yet." — the reader's Monday (D17). */
export function pencilledLead(session) {
  const at = pencilledAt(session);
  return at ? `Pencilled in for ${weekdayOf(at)}. Not fixed yet.` : "Pencilled in, with no time yet.";
}

/**
 * "Mon, Sep 22, 8:00 PM CDT" — `whenText`, split so the zone can be drawn
 * faint as the drawing does, without ever being dropped.
 */
function WhenLine({ at }) {
  const text = whenText(at);
  const m = /^(.*?)(\s+\S+)$/.exec(text);
  return (
    <p className="hero__when sess__when">
      {m ? (
        <>
          {m[1]}
          <span className="faint">{m[2]}</span>
        </>
      ) : (
        text
      )}
    </p>
  );
}

export default function PencilledView({
  session,
  members,
  me,
  isGm,
  gmName,
  head,
  manage,
  voteQuestion,
}) {
  const at = pencilledAt(session);
  const theirs = at ? tableDayIfOther(at, session.campaign_timezone) : null;

  /* ── Who could make it ────────────────────────────────────────────────── */
  const [rsvps, setRsvps] = useState(null);
  const load = useAsync(fetchRsvps);
  const { run: runLoad } = load;
  useEffect(() => {
    runLoad(session.id).then((r) => {
      if (r) setRsvps(r);
    });
  }, [session.id, session.updated_at, runLoad]);

  const statusOf = new Map((rsvps ?? []).map((r) => [r.user_id, r.status ?? null]));
  const roster = members.map((m) => ({ ...m, status: statusOf.get(m.user_id) ?? null }));
  const players = roster.filter((r) => r.role !== "gm");
  const said = players.filter((r) => r.status != null).length;

  const [asking, setAsking] = useState(null);
  const [saved, setSaved] = useState(null);
  const mineFromServer = statusOf.get(me) ?? null;
  const pick = saved ?? mineFromServer;
  const answer = useAsync(async (status) => {
    await setMyRsvp(session.id, status);
    setSaved(status);
    const fresh = await fetchRsvps(session.id);
    if (fresh) setRsvps(fresh);
    return status;
  });
  const say = (status) => {
    setAsking(status);
    answer.run(status);
  };

  /* ── The GM's move ────────────────────────────────────────────────────── */
  const [moving, setMoving] = useState(false);

  return (
    <>
      {head(pencilledLead(session))}

      <Section first id="when" title={<><Icon name="clock" /> {WHEN}</>}>
        {at ? (
          <>
            <WhenLine at={at} />
            {theirs && (
              <p className="form__hint">
                <Icon name="warning" /> The table calls this {theirs}’s session.
              </p>
            )}
          </>
        ) : (
          <p className="muted sess__empty">No time yet.</p>
        )}

        {isGm && moving && (
          <MoveIt
            session={session}
            busy={manage.busy}
            onMove={async (iso) => {
              if (await manage.move(iso)) setMoving(false);
            }}
            onCancel={() => setMoving(false)}
          />
        )}

        {isGm && (
          <div className="row-wrap sess__acts">
            {at ? (
              <Button variant="primary" onClick={() => manage.confirm(null)}>
                Confirm it
              </Button>
            ) : (
              <Button variant="primary" why="It needs a time first.">
                Confirm it
              </Button>
            )}
            {!moving && (
              <Button onClick={() => setMoving(true)}>{at ? "Move it" : "Give it a time"}</Button>
            )}
            <span className="sess__manageat">
              <ManageMenu groups={manage.groups} />
            </span>
          </div>
        )}
      </Section>

      <Section id="who" title={<><Icon name="vote" /> {COULD_YOU_MAKE_IT}</>}>
        {!isGm && at && (
          <>
            <AnswerButtons
              label={COULD_YOU_MAKE_IT}
              pick={pick}
              saving={answer.busy ? asking : null}
              onPick={say}
            />
            {answer.busy ? (
              <p className="form__hint">Saving…</p>
            ) : answer.failed ? (
              <Banner
                kind="warn"
                className="sess__said"
                title="That did not save"
                actions={
                  <Button size="sm" onClick={answer.retry}>
                    Try again
                  </Button>
                }
              >
                It still says what it said before.
              </Banner>
            ) : pick ? (
              <p className="form__hint">
                <Icon name="good" /> Noted. {gmName || "The GM"} sees it before deciding.
              </p>
            ) : null}
          </>
        )}

        {rsvps == null && load.failed ? (
          <Banner
            kind="warn"
            className="sess__said"
            title="Who could make it would not load"
            actions={
              <Button size="sm" onClick={() => load.retry().then((r) => r && setRsvps(r))}>
                Try again
              </Button>
            }
          >
            The rest of this page is fine.
          </Banner>
        ) : rsvps == null ? (
          <Busy>Loading who could make it…</Busy>
        ) : (
          <>
            <div className="spread sess__sofar">
              <span className="label">So far</span>
              <span className="faint">
                {said} of {players.length} have said
              </span>
            </div>
            <Roster roster={roster} end={(row) => (row.role === "gm" ? null : undefined)} />
          </>
        )}
      </Section>

      {voteQuestion.open && (
        <StartVote
          open
          session={session}
          from="pencilled"
          answers={said}
          busy={voteQuestion.busy}
          error={voteQuestion.error}
          onClose={voteQuestion.close}
          onStart={voteQuestion.start}
        />
      )}

      <Section id="notes" title={<><Icon name="note" /> {NOTES}</>}>
        <NotesPanel
          sessionId={session.id}
          isGm={isGm}
          me={me}
          members={members}
          placeholder={at ? `Anything to remember before ${weekdayOf(at)}` : "Anything to remember"}
        />
      </Section>
    </>
  );
}
