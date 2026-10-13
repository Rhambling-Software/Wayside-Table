/**
 * Previously on (IS-006, SE-006 to SE-009) — lifted out of This week (CAMP-1)
 * when the session page's confirmed state needed it (#730, lane 4, SESS-2).
 *
 * Both read the cold open the shelf already computes (#388), which is why it
 * is its own request and its own failure, and both follow the same three
 * rules:
 *
 * - **Nothing to recap is no section at all** — a first session has none,
 *   rather than an empty one. Loading draws nothing either.
 * - **A failure says so, with Try again, and no Hide**: hiding an error is not
 *   hiding the recap, and it would come back next visit anyway.
 * - **Hide is remembered on this device**, in localStorage and wrapped, so a
 *   private window simply shows it again with nothing lost and nothing said.
 *
 * The two pages draw different amounts of it, as their drawings do:
 *
 * - **This week** (`variant="week"`) gives the recap and "Read the full
 *   recap", and Hide takes the section away — remembered against the
 *   *recapped* session, so next week's turns up as usual.
 * - **The session page** (`variant="page"`) gives where the story stopped —
 *   the recap's last two paragraphs — then "Read all of Session 13", the quests
 *   still open (each with a chip, "Open" or "New last time"), and how many
 *   cards the GM's shelf carried forward. Hide folds it to its heading, with
 *   Show beside it, and is remembered per session and per reader.
 */

import { useEffect, useState } from "react";
import { Banner, Button, Chip, Icon, List, ListRow, Section, useAsync } from "../../ui/index.js";
import { fetchShelfColdOpen } from "../../api/shelf.js";
import { PREVIOUSLY_ON, sessionLabel } from "../../vocabulary.js";
import { RecapText } from "../../wiki/RecapText.jsx";
import { countWordCap } from "./words.js";
import "./session.css";

/** The cold open for `sessionId`, read once per session; null reads nothing. */
export function useColdOpen(sessionId) {
  const cold = useAsync(fetchShelfColdOpen);
  const { run } = cold;
  useEffect(() => {
    if (sessionId) run(sessionId);
  }, [sessionId, run]);
  return cold;
}

/** Whether the section has anything to draw: a recap, or a failure to say. */
export const hasRecap = (cold) =>
  Boolean(cold?.failed || (cold?.status === "done" && cold.result?.previously_on));

function readFlag(key) {
  try {
    return localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function writeFlag(key, on) {
  try {
    if (on) localStorage.setItem(key, "1");
    else localStorage.removeItem(key);
  } catch {
    // Hidden (or shown) for this page view either way; it will simply not
    // persist.
  }
}

/** This week's key, against the recapped session (unchanged since lane 3). */
const weekKey = (recapId) => `qb:thisweek:recapHidden:${recapId}`;
/** The session page's, against the session being read and the reader. */
export const pageKey = (sessionId, me) => `qb:session:recapHidden:${me ?? "anon"}:${sessionId}`;

const heading = (
  <>
    <Icon name="recap" /> {PREVIOUSLY_ON}
  </>
);

/**
 * The recap's closing paragraphs: the server's whole ones when it sends them,
 * or the last two of the (possibly cut) summary from an older server.
 */
export function closingOf(recap) {
  if (recap.closing_paragraphs?.length) return recap.closing_paragraphs;
  return (recap.summary || "")
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean)
    .slice(-2);
}

function Failed({ onRetry, id, first }) {
  return (
    <Section id={id} first={first} title={heading}>
      <Banner
        kind="warn"
        title="Last time’s recap would not load"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        The rest of this page is fine.
      </Banner>
    </Section>
  );
}

/* ── This week's ──────────────────────────────────────────────────────────── */

function WeekRecap({ recap, routed }) {
  const [hidden, setHidden] = useState(() => readFlag(weekKey(recap.session_id)));
  if (hidden) return null;
  const hide = () => {
    setHidden(true);
    writeFlag(weekKey(recap.session_id), true);
  };
  return (
    <Section title={heading}>
      <div className="prose">
        <p>
          <RecapText text={recap.summary} links={recap.links} />
        </p>
      </div>
      <div className="row-wrap">
        <Button variant="ghost" size="sm" {...routed(`/sessions/${recap.session_id}`)}>
          Read the full recap
        </Button>
        <Button variant="ghost" size="sm" onClick={hide}>
          Hide this
        </Button>
      </div>
    </Section>
  );
}

/* ── The session page's ───────────────────────────────────────────────────── */

function carriedLine(n) {
  return n === 1
    ? "One card carried forward from last time."
    : `${countWordCap(n)} cards carried forward from last time.`;
}

function PageRecap({ cold, sessionId, me, routed, id }) {
  const key = pageKey(sessionId, me);
  const [hidden, setHidden] = useState(() => readFlag(key));
  const recap = cold.previously_on;
  const loops = cold.open_loops ?? [];
  const carried = cold.carried_count ?? 0;
  const toggle = () => {
    setHidden(!hidden);
    writeFlag(key, !hidden);
  };

  return (
    <Section
      id={id}
      title={heading}
      head={
        <Button variant="ghost" size="sm" aria-expanded={!hidden} onClick={toggle}>
          {hidden ? "Show" : "Hide"}
        </Button>
      }
    >
      {!hidden && (
        <>
          <div className="plate prevon__plate">
            {closingOf(recap).map((p, i) => (
              <p key={i} className="prose prevon__p">
                <RecapText text={p} links={recap.links} />
              </p>
            ))}
            <p className="prevon__more">
              <a className="linkish" {...routed(`/sessions/${recap.session_id}`)}>
                Read all of {sessionLabel({ number: recap.number, title: recap.title })}
              </a>
            </p>
          </div>
          {loops.length > 0 && (
            <div className="prevon__quests">
              <span className="label">Still open</span>
              <List>
                {loops.map((q) => (
                  <ListRow
                    key={q.id}
                    leading={<Icon name="quests" />}
                    title={q.title}
                    end={
                      q.new_last_time ? (
                        <Chip kind="warn">New last time</Chip>
                      ) : (
                        <Chip>Open</Chip>
                      )
                    }
                  />
                ))}
              </List>
            </div>
          )}
          {carried > 0 && (
            <p className="form__hint prevon__carried">
              <Icon name="shelf" /> {carriedLine(carried)}
            </p>
          )}
        </>
      )}
    </Section>
  );
}

/**
 * `cold` is a `useColdOpen` result when the page has already asked (the
 * session page does, so it knows whether to list the section in the
 * Contents); without one the component asks for itself (This week).
 */
export default function PreviouslyOn({ sessionId, cold: given, variant = "week", me, routed, id, first }) {
  const own = useColdOpen(given ? null : sessionId);
  const cold = given ?? own;

  if (cold.failed) return <Failed onRetry={cold.retry} id={id} first={first} />;
  const data = cold.status === "done" ? cold.result : null;
  const recap = data?.previously_on;
  if (!recap) return null;

  if (variant === "page") {
    return <PageRecap cold={data} sessionId={sessionId} me={me} routed={routed} id={id} />;
  }
  // Keyed on the session being recapped: "Hide this" is about *this* recap,
  // so next week's turns up as usual and a second campaign's is its own.
  return <WeekRecap key={recap.session_id} recap={recap} routed={routed} />;
}
