/**
 * From Foundry (#1382; D358 to D361; docs/design/foundry-play-record.md).
 *
 * What Foundry saw while the table played, as lines at their time: a small
 * word for the kind, and what happened. It reads its own list and is nothing
 * at all when there is none, or when the read fails: the page is complete
 * without it (no play was recorded, or the server could not say).
 *
 * - **A bookmark** stands out (a rule and a bold word), with its label.
 * - **GM-only lines** wear the "GMs only" chip. The server sends a player none
 *   (D360), so this renders what it is given.
 * - **Turns and rounds** are quiet, so a fight does not drown the rest.
 * - **The time** opens the transcript at that second when the page has one
 *   (`onJump`, the same ask an event's citation makes, D104); otherwise it is
 *   plain text.
 * - Past the first twenty: "Show all N".
 */

import { useEffect, useRef, useState } from "react";
import { Chip, Icon, Section } from "../../ui/index.js";
import { fetchSessionPlay } from "../../api/sessions.js";
import { useRead } from "./useRead.js";

export const FIRST = 20;

/* Every string, for the wording review. */
export const FROM_FOUNDRY = "From Foundry";
export const GMS_ONLY = "GMs only";
export const SHOW_ALL = (n) => `Show all ${n}`;
export const LIST_LABEL = (n) => `${n} ${n === 1 ? "event" : "events"} from Foundry`;
export const AT_IN_TRANSCRIPT = (time) => `At ${time} in the transcript`;
export const BOOKMARK_FALLBACK = "Bookmark";
export const KIND_WORDS = {
  roll: "Roll",
  attack: "Attack",
  damage: "Damage",
  save: "Save",
  skill: "Skill",
  spell: "Spell",
  initiative: "Initiative",
  combat_start: "Combat starts",
  combat_end: "Combat ends",
  round: "Round",
  turn: "Turn",
  chat: "Chat",
  bookmark: "Bookmark",
};
const QUIET = new Set(["turn", "round"]);

const pad = (n) => String(n).padStart(2, "0");

/** "1:03:56" from an hour on, "3:56" before; nothing when there is no time. */
export function clockAt(offset) {
  if (offset == null || !Number.isFinite(Number(offset)) || offset < 0) return null;
  const t = Math.floor(offset);
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const s = t % 60;
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** The transcript's own form of a time, which always has the hour. */
export const stampAt = (offset) => {
  const t = Math.floor(offset);
  return `${Math.floor(t / 3600)}:${pad(Math.floor((t % 3600) / 60))}:${pad(t % 60)}`;
};

/** What a line says. */
export function lineText(e) {
  const summary = (e.summary ?? "").trim();
  if (e.kind === "bookmark") return summary || (e.data?.label ?? "").trim() || BOOKMARK_FALLBACK;
  if (summary) return summary;
  if (e.kind === "chat") {
    const who = e.actor_name || e.user_name;
    const text = String(e.data?.text ?? e.data?.content ?? e.data?.message ?? "").trim();
    return who && text ? `${who}: ${text}` : text || who || KIND_WORDS.chat;
  }
  return KIND_WORDS[e.kind] ?? "";
}

export function PlayLines({ events, onJump }) {
  const [all, setAll] = useState(false);
  const list = useRef(null);
  const focusMore = useRef(false);
  useEffect(() => {
    if (!all || !focusMore.current) return;
    focusMore.current = false;
    list.current?.children?.[FIRST]?.focus();
  }, [all]);

  const rows = all ? events : events.slice(0, FIRST);
  return (
    <>
      <ol className="play" ref={list} aria-label={LIST_LABEL(events.length)}>
        {rows.map((e, i) => {
          const time = clockAt(e.offset_s);
          const cls = ["play__row"];
          if (e.kind === "bookmark") cls.push("play__row--bookmark");
          if (QUIET.has(e.kind)) cls.push("play__row--quiet");
          return (
            <li key={e.id} className={cls.join(" ")} tabIndex={i === FIRST ? -1 : undefined}>
              <span className="play__t">
                {time &&
                  (onJump ? (
                    <button
                      type="button"
                      className="linkish play__jump"
                      aria-label={AT_IN_TRANSCRIPT(time)}
                      onClick={() => onJump(stampAt(e.offset_s))}
                    >
                      {time}
                    </button>
                  ) : (
                    time
                  ))}
              </span>
              <span className="play__what">
                <span className={`play__kind play__kind--${e.kind}`}>{KIND_WORDS[e.kind] ?? e.kind}</span>
                {lineText(e)}
                {e.audience === "gm" && (
                  <Chip kind="gm" icon="gm" className="play__gm">
                    {GMS_ONLY}
                  </Chip>
                )}
              </span>
            </li>
          );
        })}
      </ol>
      {!all && events.length > FIRST && (
        <p className="play__more">
          <button
            type="button"
            className="linkish play__showall"
            onClick={() => {
              focusMore.current = true;
              setAll(true);
            }}
          >
            {SHOW_ALL(events.length)}
          </button>
        </p>
      )}
    </>
  );
}

/** The section: its own read, and nothing at all unless there are lines. */
export default function PlayTimeline({ sessionId, onJump }) {
  const read = useRead(fetchSessionPlay, sessionId);
  const events = Array.isArray(read.value) ? read.value : [];
  if (events.length === 0) return null;
  return (
    <Section id="foundry" title={<><Icon name="events" /> {FROM_FOUNDRY}</>}>
      <PlayLines events={events} onJump={onJump} />
    </Section>
  );
}
