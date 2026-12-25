/**
 * Highlights — the lines the table flagged and the GM approved (CAMP-5, #729).
 *
 * Every member reads it and nobody edits it here: a line is added and approved
 * from the session it was said in (SESS-3, SESS-4, lane 4). So the page is a
 * reading surface with one control on it, and three things about it are
 * decisions rather than layout:
 *
 * - **The speaker's choices come from the whole list** (CA-228). The options
 *   are built from the *unfiltered* answer and kept, so picking Nix never
 *   shrinks the list of people you can pick next. Filtering by the thing you
 *   are filtering with is the classic way to lose it.
 * - **A session's date is the session's.** The quote carries when it was
 *   *kept*, which is the morning after at best, so the date under a heading
 *   comes from the timeline (`?kinds=session`) — one small read whose failure
 *   costs the dates and nothing else. Printing `created_at` there would say
 *   the wrong day on a page whose whole job is to say which night a line came
 *   from.
 * - **No session numbering** (#760). The drawing's headings read "Session 13 ·
 *   The Drowned Halls"; a session has no ordinal in Wayside Table, so the
 *   heading is the title the GM gave it.
 *
 * It would not load says so with Try again rather than a way out (CA-231,
 * IS-370): the reader is inside the campaign and has the Contents beside them.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { Banner, Busy, Button, ChipButton, Doc, Section, SectionBoundary, Select, useAsync } from "../ui/index.js";
import { useIsGm } from "../hooks/useCampaignRole.js";
import { fetchTimeline } from "../api/campaigns.js";
import { fetchCampaignQuotes } from "../api/highlights.js";
import { HIGHLIGHTS } from "../vocabulary.js";
import { BestMark } from "./session/lineOfTheNight.jsx";
import "./CampaignHighlights.css";

/** "Mon 8 Sep" — the weekday and the date, in the reader's own order. */
export function dayText(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

/**
 * The quotes, in the order they arrived, gathered under the session each was
 * said in. The server sorts newest-kept first and that order is the page's
 * ("Newest first"), so a group takes its place from its first line rather than
 * from a second sort nobody asked for.
 */
export function bySession(quotes) {
  const groups = [];
  const at = new Map();
  for (const quote of quotes) {
    let group = at.get(quote.session_id);
    if (!group) {
      group = { sessionId: quote.session_id, title: quote.session_title, quotes: [] };
      at.set(quote.session_id, group);
      groups.push(group);
    }
    group.quotes.push(quote);
  }
  return groups;
}

export default function CampaignHighlights() {
  const { id: campaignId } = useParams();
  const { gm } = useIsGm(campaignId);
  const [speaker, setSpeaker] = useState("");
  /* Kept rather than derived: they are the choices the *unfiltered* answer
     offered, and the answer in hand is not that one once a name is picked. */
  const [speakers, setSpeakers] = useState([]);
  // Lines of the night only (#1191). The filter is drawn once any has been seen.
  const [bestOnly, setBestOnly] = useState(false);
  const [hasBest, setHasBest] = useState(false);

  const load = useAsync(
    useCallback(
      async (who, only) => {
        const rows = (await fetchCampaignQuotes(campaignId, { speaker: who || undefined, bestOnly: only || undefined })) ?? [];
        if (!who && !only) {
          setSpeakers([...new Set(rows.map((r) => r.speaker).filter(Boolean))].sort());
        }
        if (rows.some((r) => r.is_best)) setHasBest(true);
        return rows;
      },
      [campaignId],
    ),
  );

  const { run } = load;
  // `run` never changes, so the campaign is named here too: the browser's Back
  // can lead from one campaign's highlights straight to another's (#1687).
  useEffect(() => {
    run(speaker, bestOnly);
  }, [run, campaignId, speaker, bestOnly]);

  /* The dates, and only the dates. A campaign whose timeline will not load
     still gets its highlights, without a second banner about it. */
  const [dates, setDates] = useState({});
  useEffect(() => {
    const ctrl = new AbortController();
    fetchTimeline(campaignId, { kinds: "session" }, { signal: ctrl.signal })
      .then((entries) => {
        const map = {};
        for (const entry of entries ?? []) {
          if (entry.session_id) map[entry.session_id] = entry.at;
        }
        setDates(map);
      })
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId]);

  const quotes = load.status === "done" ? load.result : null;
  const groups = useMemo(() => bySession(quotes ?? []), [quotes]);
  // Drawn once the first answer has been in: before that there is nothing to
  // choose between, and after it the box must not vanish under the reader.
  const filterable = speakers.length > 0 || hasBest || bestOnly;

  return (
    <Doc
      className="qb qb-hl"
      label={HIGHLIGHTS}
      title={HIGHLIGHTS}
      lead="Lines the table flagged and the GM approved. Newest first."
    >
      <SectionBoundary name={HIGHLIGHTS}>
        {filterable && (
          <div className="qb-hl__said">
            {speakers.length > 0 && (
              <Select
                label="Said by"
                value={speaker}
                onChange={(e) => setSpeaker(e.target.value)}
                options={[
                  { value: "", label: "Anyone" },
                  ...speakers.map((s) => ({ value: s, label: s })),
                ]}
              />
            )}
            {(hasBest || bestOnly) && (
              <ChipButton className="qb-hl__best-only" pressed={bestOnly} onClick={() => setBestOnly((b) => !b)}>
                Lines of the night
              </ChipButton>
            )}
          </div>
        )}

        {(load.busy || load.status === "idle") && <Busy>Loading the highlights…</Busy>}

        {load.failed && (
          <Banner
            kind="warn"
            title="Wayside Table couldn’t load the highlights"
            actions={
              <Button size="sm" onClick={load.retry}>
                Try again
              </Button>
            }
          >
            Nothing is lost.
          </Banner>
        )}

        {quotes && quotes.length === 0 && (
          <p className="muted">
            {bestOnly ? "No lines of the night yet." : "No highlights yet."}
            {gm && !bestOnly && " Lines are added from a session’s transcript, after it is played."}
          </p>
        )}

        {groups.map((group) => (
          <Section
            key={group.sessionId}
            /* Every group, not only the top one: the drawing has no rule
               between sessions — the headings do that work — and a rule above
               the first would also cut it off from the box that filters it. */
            first
            title={
              <>
                <Link className="linkish" to={`/sessions/${group.sessionId}`}>
                  {group.title || "A session"}
                </Link>{" "}
                <span className="faint qb-hl__when">{dayText(dates[group.sessionId])}</span>
              </>
            }
          >
            {[...group.quotes.filter((q) => q.is_best), ...group.quotes.filter((q) => !q.is_best)].map((quote) => (
              <blockquote className="quote" key={quote.id}>
                {`“${quote.text}”`}
                {(quote.speaker || quote.is_best) && (
                  <cite>
                    {quote.speaker}
                    {quote.is_best && <BestMark />}
                  </cite>
                )}
              </blockquote>
            ))}
          </Section>
        ))}
      </SectionBoundary>
    </Doc>
  );
}
