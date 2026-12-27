/**
 * Everything that happened (SE-069, SE-071, SE-072; the drawing's `eventLog`;
 * #568's endpoint; #730).
 *
 * Folded under the summary: every verified event the recording produced, in
 * order, as the recording heard them. The summary is written from at most a
 * few dozen of them, so nothing a session produced lives only in a paragraph
 * that had room for it.
 *
 * - **Filters**: All, Reveals, Decisions — the two kinds a reader comes back
 *   for. Pressed chips (`aria-pressed`), one at a time.
 * - **Each row**: the time on the transcript's clock (Q-14: the clock the
 *   events already carry), who, what, and the kind as a word. A moment nobody
 *   could be attached to says "Unclear", faint (SE-071).
 * - **The GM** also sees what they struck, struck through, "struck by a GM ·
 *   only GMs see it" (SE-072, IS-242); the server sends a player none.
 * - **The table's own business** (`table_admin`: rules calls, a token moved) is
 *   not in the story and not in this list; the Review tab folds it.
 * - It shows the first ten, then "… and N more" and a way to show them.
 *
 * With no events there is no fold at all — a session summarised before
 * events were kept has none, and an empty heading says nothing. A list that
 * couldn't load says so (#1820).
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { ChipButton, InlineError, useAsync } from "../../ui/index.js";
import { fetchSessionEventLog } from "../../api/sessions.js";
import { clockOf } from "./read.js";

export const FIRST = 10;
const TABLE_ADMIN = "table_admin";
const STRUCK = "struck";
const KIND_WORDS = {
  reveal: "Reveal",
  decision: "Decision",
  combat: "Combat",
  travel: "Travel",
  social: "Social",
};
const FILTERS = [
  { id: "all", label: "All", kinds: null },
  { id: "reveal", label: "Reveals", kinds: ["reveal"] },
  { id: "decision", label: "Decisions", kinds: ["decision"] },
];

export default function EventLog({ session }) {
  const read = useAsync(fetchSessionEventLog);
  const { run } = read;
  useEffect(() => {
    run(session.id);
  }, [session.id, session.summary, run]);

  const [filter, setFilter] = useState("all");
  const [all, setAll] = useState(false);
  // "Show them" goes away as it is used, so focus moves to the first row it
  // brought, rather than falling back to the top of the page.
  const list = useRef(null);
  const focusMore = useRef(false);
  useEffect(() => {
    if (!all || !focusMore.current) return;
    focusMore.current = false;
    list.current?.children?.[FIRST]?.focus();
  }, [all]);

  const story = useMemo(
    () => (read.result?.events ?? []).filter((e) => e.kind !== TABLE_ADMIN),
    [read.result],
  );
  // A struck event is the GM's to see, not one of the session's moments.
  const moments = story.filter((e) => e.gm_action !== STRUCK).length;
  const kinds = FILTERS.find((f) => f.id === filter)?.kinds;
  const shown = kinds ? story.filter((e) => kinds.includes(e.kind)) : story;
  const rows = all ? shown : shown.slice(0, FIRST);
  const more = shown.length - rows.length;

  if (read.failed) {
    return <InlineError onRetry={read.retry}>Wayside Table couldn’t load the list of what happened.</InlineError>;
  }
  if (read.status !== "done" || story.length === 0) return null;

  return (
    <details className="log sess-log">
      <summary>
        <span className="log__chev" aria-hidden="true">
          ›
        </span>
        <span className="log__sum">Everything that happened</span>
        <span className="log__sub">
          {moments} {moments === 1 ? "moment" : "moments"}, in order, as the recording heard them
        </span>
      </summary>
      <div className="log__body">
        <div className="log__filters" role="group" aria-label="Show">
          {FILTERS.map((f) => (
            <ChipButton
              key={f.id}
              pressed={filter === f.id}
              onClick={() => {
                setFilter(f.id);
                setAll(false);
              }}
            >
              {f.label}
            </ChipButton>
          ))}
        </div>
        {shown.length === 0 ? (
          <p className="muted sess__empty">
            {filter === "reveal" ? "Nothing was revealed." : "No decisions were recorded."}
          </p>
        ) : (
          <ol className="events" ref={list}>
            {rows.map((e, i) => {
              const struck = e.gm_action === STRUCK;
              const who = e.actors?.length ? e.actors.join(", ") : null;
              return (
                <li
                  key={e.beat_id ?? `${e.timestamp}-${i}`}
                  className={`events__row${struck ? " events__row--struck" : ""}`}
                  tabIndex={i === FIRST ? -1 : undefined}
                >
                  <span className="events__t">{clockOf(e.timestamp) ?? e.timestamp}</span>
                  <span className="events__what">
                    <span className={`events__who${who ? "" : " faint"}`}>{who ?? "Unclear"}</span>
                    {" · "}
                    {e.summary}
                    {KIND_WORDS[e.kind] && (
                      <span className={`ev-kind ev-kind--${e.kind}`}>{KIND_WORDS[e.kind]}</span>
                    )}
                    {struck && <span className="ev-struck">struck by a GM · only GMs see it</span>}
                  </span>
                </li>
              );
            })}
            {more > 0 && (
              <li className="events__row events__row--more">
                <span className="events__t" />
                <span className="events__what faint">
                  … and {more} more{" "}
                  <button
                    type="button"
                    className="linkish"
                    onClick={() => {
                      focusMore.current = true;
                      setAll(true);
                    }}
                  >
                    Show them
                  </button>
                </span>
              </li>
            )}
          </ol>
        )}
      </div>
    </details>
  );
}
