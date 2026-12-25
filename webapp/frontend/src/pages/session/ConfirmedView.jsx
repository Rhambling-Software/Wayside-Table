/**
 * A confirmed session (SESS-2; the drawing's `confirmedDoc`; #730, lane 4).
 *
 * "The page a player opens on Sunday night to check they said yes." So it
 * leads with the day and the count — "Monday, in five days. Three in, one
 * maybe, one out." — then `When` (the one time, the calendar, and for the GM
 * Move it and Manage), `Are you in?`, `Previously on`, the GM's `Recording`,
 * and the notes.
 *
 * Three things above the first section, each only when it is true:
 *
 * - **Just confirmed** (D50), the GM's: the soft answers given while it was
 *   pencilled in carried over, and everyone else is now asked. Derived — see
 *   `confirmed.js`'s `carriedOver`.
 * - **The GM's meta line**: which series made it and the way to manage that
 *   series (IS-368), and Prep this session (SE-003). A session that came from
 *   pencilled in was never a series', so it has no series half.
 * - **At risk** (SE-017), in the words each reader needs: the GM set the
 *   quorum; a player's campaign needs it. It says nothing has been cancelled,
 *   because that is what a player reading "at risk" fears.
 *
 * The reader's own time, always with its abbreviation, and the table's day
 * only when it is another day (D17). The calendar is offered only while the
 * evening is still to come (SE-150).
 */

import { useEffect, useMemo, useState } from "react";
import { Banner, Busy, Button, Icon, Section, useAsync } from "../../ui/index.js";
import { fetchRsvps } from "../../api/sessions.js";
import { fetchCampaignSeries } from "../../api/series.js";
import AreYouIn from "../../components/session/AreYouIn.jsx";
import RemindUnanswered from "../../components/session/RemindUnanswered.jsx";
import NotesPanel from "../../components/session/NotesPanel.jsx";
import PreviouslyOn from "../../components/session/PreviouslyOn.jsx";
import { CalendarMenu } from "../../components/session/calendar.jsx";
import { lowerFirst, ruleLine } from "../../components/seriesText.js";
import { useMinute } from "../../utils/when.js";
import { ARE_YOU_IN, NOTES, WHEN } from "../../vocabulary.js";
import { ManageMenu } from "./SessionHead.jsx";
import PickedFold from "./PickedFold.jsx";
import RecordingSection from "./RecordingSection.jsx";
import WhenLine from "./WhenLine.jsx";
import { MoveIt, StartVote } from "./forms.jsx";
import {
  atRiskBody,
  atRiskTitle,
  carriedOver,
  carriedWords,
  confirmedLead,
} from "./confirmed.js";
import { weekdayOf } from "./sessionText.js";

/**
 * The series that made this session, if one did — for the meta line's rule
 * ("every other Monday") and the calendar's event length. Null while unknown,
 * and for a session no series made.
 */
function useSeries(session) {
  const read = useAsync(fetchCampaignSeries);
  const { run } = read;
  useEffect(() => {
    if (session.series_id) run(session.campaign_id);
  }, [session.series_id, session.campaign_id, run]);
  if (!session.series_id || read.status !== "done") return null;
  return (Array.isArray(read.result) ? read.result : []).find((s) => s.id === session.series_id) ?? null;
}

export default function ConfirmedView({
  session,
  members,
  me,
  isGm,
  head,
  manage,
  voteQuestion,
  cold,
  routed,
  onChanged,
}) {
  const now = useMinute();
  const at = session.confirmed_time;
  const series = useSeries(session);

  /* ── Who is coming ────────────────────────────────────────────────────── */
  // `GET …/rsvps` is the roster, whole: each row is who the person is and who
  // they play, as well as their answer (the server's one roster builder).
  const [rsvps, setRsvps] = useState(null);
  const load = useAsync(fetchRsvps);
  const { run: runLoad } = load;
  useEffect(() => {
    runLoad(session.id, { cache: false }).then((r) => {
      if (r) setRsvps(r);
    });
  }, [session.id, session.updated_at, runLoad]);
  const reload = async () => {
    const fresh = await fetchRsvps(session.id, { cache: false });
    if (fresh) setRsvps(fresh);
  };
  const answers = useMemo(() => (rsvps ?? []).filter((r) => r.status).length, [rsvps]);

  const carried = rsvps && isGm ? carriedOver(session, rsvps, now) : 0;
  const risk = session.at_risk_detail;
  const [moving, setMoving] = useState(false);
  const toCome = at && Date.parse(at) > now;

  const prep = `/sessions/${session.id}/prep`;
  const manageSeries = series
    ? `/campaigns/${session.campaign_id}/sessions?series=${series.id}`
    : null;

  return (
    <>
      {carried > 0 && (
        <Banner kind="quiet" className="sess__failed" title="Confirmed">
          {carriedWords(carried)}
        </Banner>
      )}

      {head(confirmedLead(session, rsvps, now, me))}

      {isGm && (
        <p className="sess__meta">
          {series && (
            <span className="sess__series">
              <Icon name="sessions" /> Made by the series · {lowerFirst(ruleLine(series))}{" "}
              <a className="linkish" {...routed(manageSeries)}>
                Manage the series
              </a>
            </span>
          )}
          <span className="sess__meta-sep" />
          <Button variant="ghost" size="sm" {...routed(prep)}>
            <Icon name="prep" /> Prep this session
          </Button>
        </p>
      )}

      {risk && (
        <Banner kind="warn" className="sess__risk" title={atRiskTitle(risk, isGm)}>
          {rsvps ? atRiskBody(rsvps) : "Nothing has been canceled and nobody has to do anything."}
        </Banner>
      )}

      <Section first id="when" title={<><Icon name="clock" /> {WHEN}</>}>
        <WhenLine at={at} tableZone={session.campaign_timezone} />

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

        <div className="row-wrap sess__acts">
          {toCome && (
            <CalendarMenu session={session} minutes={series?.default_duration_minutes} />
          )}
          {isGm && !moving && <Button onClick={() => setMoving(true)}>Move the session</Button>}
          {isGm && (
            <span className="sess__manageat">
              <ManageMenu groups={manage.groups} />
            </span>
          )}
        </div>

        {session.scheduling_mode === "vote" && (session.time_slots?.length ?? 0) > 1 && (
          <PickedFold session={session} members={members} me={me} />
        )}
      </Section>

      <Section id="who" title={<><Icon name="vote" /> {ARE_YOU_IN}</>}>
        {rsvps == null && load.failed ? (
          <Banner
            kind="warn"
            className="sess__said"
            title="Wayside Table couldn’t load who is coming"
            actions={
              <Button size="sm" onClick={() => load.retry().then((r) => r && setRsvps(r))}>
                Try again
              </Button>
            }
          >
            The rest of this page is fine.
          </Banner>
        ) : rsvps == null ? (
          <Busy>Loading who is coming…</Busy>
        ) : (
          <AreYouIn
            session={session}
            roster={rsvps}
            me={me}
            onSaved={reload}
            layout="table"
            saidClass="sess__said"
          />
        )}
        {rsvps != null && (
          <RemindUnanswered
            session={session}
            roster={rsvps}
            isGm={isGm}
            className="sess__remind"
            onSent={onChanged}
          />
        )}
      </Section>

      <PreviouslyOn
        variant="page"
        id="prev"
        cold={cold}
        sessionId={session.id}
        me={me}
        routed={routed}
      />

      {isGm && <RecordingSection session={session} routed={routed} onChanged={onChanged} />}

      <Section id="notes" title={<><Icon name="note" /> {NOTES}</>}>
        <NotesPanel
          sessionId={session.id}
          isGm={isGm}
          me={me}
          members={members}
          placeholder={at ? `Anything to remember before ${weekdayOf(at)}` : "Anything to remember"}
        />
      </Section>

      {voteQuestion.open && (
        <StartVote
          open
          session={session}
          from="confirmed"
          answers={answers}
          busy={voteQuestion.busy}
          error={voteQuestion.error}
          onClose={voteQuestion.close}
          onStart={voteQuestion.start}
        />
      )}
    </>
  );
}
