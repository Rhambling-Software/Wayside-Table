/**
 * After the session: what everybody reads (SESS-3, the Read tab; the drawing's
 * `readDoc`; D27, D28, D96; #730, lane 4).
 *
 * "The page this product exists to produce." It leads with when it was, how
 * long it ran and how many were there, then how the time was picked (folded),
 * then — for the GM only — the Read | Review tabs (D27; a player has only
 * this, so no tabs) and, under them, the way back to the evening's table and
 * its sweep (`ShelfLeft`, IS-476). Then:
 *
 * - **What happened**: is it ready (nine states, `read.js`), the summary, the
 *   quiet "Summarised in parts" when it was (or a plain warning when the start of
 *   the transcript was cut off, #1187), **Does this look
 *   right?** for a player while the GM has not approved it (D96), and every
 *   moment the recording heard, folded.
 * - **Shown at the table**, **Highlights**, **Loot & XP** — each only when
 *   there is something (a player with no approved highlights has no section,
 *   SE-113).
 * - **Who was there**: attendance, not RSVPs.
 * - **Notes**: the one notes panel (D97).
 *
 * What is gone from here: the post-session checklist (D28: it is the GM's, on
 * Review), and "Add to your calendar" (the calendar is for sessions still to
 * come, SE-147).
 */

import { useEffect } from "react";
import { Banner, Icon, Section, useAsync } from "../../ui/index.js";
import { fetchAttendance } from "../../api/sessions.js";
import { fetchSessionHighlights } from "../../api/highlights.js";
import { fetchSessionGold, fetchSessionLoot, fetchSessionXp } from "../../api/loot.js";
import { fetchSessionReveals, fetchShelf } from "../../api/shelf.js";
import NotesPanel from "../../components/session/NotesPanel.jsx";
import {
  HIGHLIGHTS,
  LOOT_AND_XP,
  NOTES,
  SHOWN_AT_THE_TABLE,
  WHAT_HAPPENED,
  WHO_WAS_THERE,
} from "../../vocabulary.js";
import { useMinute } from "../../utils/when.js";
import ErasureNotes from "./ErasureNotes.jsx";
import EventLog from "./EventLog.jsx";
import Ledger from "./Ledger.jsx";
import LooksRight from "./LooksRight.jsx";
import PlayTimeline from "./PlayTimeline.jsx";
import PickedFold from "./PickedFold.jsx";
import ReadHighlights from "./ReadHighlights.jsx";
import ShelfLeft from "./ShelfLeft.jsx";
import ShownAtTheTable from "./ShownAtTheTable.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import TranscriptState from "./TranscriptState.jsx";
import WhoWasThere from "./WhoWasThere.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";
import { useRead } from "./useRead.js";
import {
  attendanceRoster,
  firstName,
  readLead,
  readSections,
  stillWorking,
  transcriptState,
} from "./read.js";

/** How often a session still being worked on is read again. */
export const POLL_MS = 15_000;

async function readLedger(sessionId) {
  const [loot, xp, gold] = await Promise.all([
    fetchSessionLoot(sessionId),
    fetchSessionXp(sessionId),
    fetchSessionGold(sessionId),
  ]);
  return { loot: loot ?? [], xp: xp ?? [], gold: gold ?? [] };
}

/**
 * The reads a played session's page makes beside the session itself. Made by
 * the page rather than the view, because their answers decide which headings
 * there are (`readSections`), and the page declares those to the frame.
 * Attendance is read on both tabs — the lead's "four of five there" is the
 * head's, and the head is on both — and the rest on Read only.
 */
export function useReadData(sessionId, { full }) {
  const attendance = useAsync(fetchAttendance);
  const highlights = useAsync(fetchSessionHighlights);
  const reveals = useAsync(fetchSessionReveals);
  const ledger = useAsync(readLedger);
  const { run: readAttendance } = attendance;
  const { run: readHighlights } = highlights;
  const { run: readReveals } = reveals;
  const { run: readLedgerNow } = ledger;

  useEffect(() => {
    if (sessionId) readAttendance(sessionId);
  }, [sessionId, readAttendance]);
  useEffect(() => {
    if (!sessionId || !full) return;
    readHighlights(sessionId);
    readReveals(sessionId);
    readLedgerNow(sessionId);
  }, [sessionId, full, readHighlights, readReveals, readLedgerNow]);

  return { attendance, highlights, reveals, ledger };
}

/** The lead, for the head on either tab. */
export const leadFor = (session, members, data) =>
  readLead(
    session,
    data.attendance.status === "done" ? attendanceRoster(members, data.attendance.result) : null,
  );

/**
 * The summary-note wording, one constant each so a wording change is one line
 * (#1187; provisional, the owner chooses the final words).
 */
export const PARTS_TITLE = "Summarized in parts";
export const PARTS_BODY = "Expected with this AI setup. An admin can see why under Bot settings.";
export const TRUNCATED_WARNING =
  "The start of this session’s transcript was cut off before the AI read it, so the summary may miss early events or name people wrongly. An admin can fix this under Bot settings.";

function Summary({ text, links }) {
  const paragraphs = text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  return (
    <div className="plate sess-plate">
      {paragraphs.map((p, i) => (
        <p className="prose sess-plate__p" key={i}>
          <RecapText text={p} links={links} />
        </p>
      ))}
    </div>
  );
}

export default function ReadView({
  session,
  members,
  me,
  isGm,
  head,
  tabs,
  data,
  routed,
  onChanged,
}) {
  const now = useMinute();
  const gmName = firstName(members.find((m) => m.role === "gm"));
  const ai = useCampaignAi(session.campaign_id);
  const state = transcriptState(session, { isGm, members, now, ai: ai.on });
  const working = stillWorking(session);
  const summary = (session.summary ?? "").trim();
  const note = session.summary_note ?? null;
  const asking = !isGm && Boolean(summary) && !session.content_approved_at && !working;
  // The shelf is the GM's, and nobody else may read it.
  const shelf = useRead(fetchShelf, isGm ? session.id : null);

  // While the recording is still being worked on, read the session again now
  // and then, so "Still working" becomes the summary without a reload.
  useEffect(() => {
    if (!working || !onChanged) return undefined;
    const t = setInterval(onChanged, POLL_MS);
    return () => clearInterval(t);
  }, [working, onChanged]);

  const { highlights, reveals, ledger, attendance } = data;
  // The same answer the Contents was given, so a heading is on the page
  // exactly when its entry is in the rail.
  const drawn = new Set(readSections(data).map((s) => s.id));

  return (
    <>
      {head(leadFor(session, members, data))}

      {session.scheduling_mode === "vote" && (session.time_slots?.length ?? 0) > 1 && (
        <div className="sess__picked">
          <PickedFold session={session} members={members} me={me} />
        </div>
      )}

      {tabs}

      {/* The GM's way back to the evening's table, and to its sweep while
          the shelf has anything on it (IS-476). A player has neither. */}
      {isGm && <ShelfLeft session={session} shelf={shelf.value} routed={routed} className="sess-read__shelf" />}

      <Section first id="summary" title={<><Icon name="recap" /> {WHAT_HAPPENED}</>}>
        {/* The recording's state is what `#recording` has always pointed at
            on a played session (SH-007's redirect, the shelf's link). */}
        <div id="recording" className="sess-read__state">
          <TranscriptState state={state} />
        </div>

        {summary && !working ? (
          <Summary text={summary} links={session.summary_links} />
        ) : (
          <p className="muted sess-read__none">No summary yet.</p>
        )}

        {note && summary && (
          note.truncated ? (
            <Banner kind="warn" className="sess-read__limits">
              {TRUNCATED_WARNING}
            </Banner>
          ) : (
            <Banner kind="quiet" icon={false} className="sess-read__limits" title={PARTS_TITLE}>
              {PARTS_BODY}
            </Banner>
          )
        )}

        <ErasureNotes notes={session.erasure_notes} />

        {asking && <LooksRight session={session} gmName={gmName} onChanged={onChanged} />}

        {summary && !working && <EventLog session={session} />}
      </Section>

      <PlayTimeline sessionId={session.id} />

      {drawn.has("shown") && (
        <Section id="shown" title={<><Icon name="reveal" /> {SHOWN_AT_THE_TABLE}</>}>
          <ShownAtTheTable reveals={reveals.result} />
        </Section>
      )}

      {drawn.has("highlights") && (
        <Section id="highlights" title={<><Icon name="highlights" /> {HIGHLIGHTS}</>}>
          <ReadHighlights read={highlights} sessionId={session.id} />
        </Section>
      )}

      {drawn.has("ledger") && (
        <Section id="ledger" title={<><Icon name="loot" /> {LOOT_AND_XP}</>}>
          <Ledger read={ledger} members={members} campaignId={session.campaign_id} routed={routed} />
        </Section>
      )}

      <Section id="who" title={<><Icon name="attendance" /> {WHO_WAS_THERE}</>}>
        <WhoWasThere read={attendance} members={members} />
      </Section>

      <Section id="notes" title={<><Icon name="note" /> {NOTES}</>}>
        <NotesPanel
          sessionId={session.id}
          isGm={isGm}
          me={me}
          members={members}
          placeholder="Anything to remember"
        />
      </Section>
    </>
  );
}
