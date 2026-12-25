// The world's clock, sent to Wayside Table (#1382, D387). Contract:
// docs/design/foundry-push.md, "The clock". No Foundry globals in here: the
// world is reached through injected functions, so the tests drive every path.
//
// READ ONLY. Nothing here, or anywhere in this module, sets the world's time:
// Wayside Table shows what this reports and offers a session's span from it.
//
// What is always there is core's world time (game.time.worldTime, seconds). The
// date on screen comes from whichever system or module displays it, so the
// label is read in this order and is null when none can be read (never a
// guessed date):
//   1. pf2e's World Clock, when the system is pf2e (WorldClock#dateAsString);
//   2. core's game.time.calendar, when a system or module configured one
//      (not the default "Simplified Gregorian", which nobody chose);
//   3. nothing.

export const MIN_GAP_MS = 10000;
export const LABEL_MAX = 120;
export const DEFAULT_CALENDAR_NAME = "Simplified Gregorian";

const clean = (v) => (typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, LABEL_MAX) : "");

/**
 * The date label, or null.
 * deps:
 *   systemId           game.system.id
 *   worldTime          game.time.worldTime
 *   pf2e()             { dateAsString, playersCanView } from game.pf2e, or null
 *   calendar()         game.time.calendar, or null
 *   isDefaultCalendar(cal)  true for core's unconfigured default
 *   localize(key)      game.i18n.localize
 */
export function readDate(deps) {
  const { systemId, worldTime, pf2e, calendar, isDefaultCalendar, localize } = deps;
  try {
    if (systemId === "pf2e") {
      const clock = typeof pf2e === "function" ? pf2e() : null;
      if (clock) {
        // The GM hid the clock from players in pf2e: Wayside Table's members are
        // players too, so it is not passed on.
        if (clock.playersCanView === false) return null;
        const label = clean(clock.dateAsString);
        if (label) return label;
      }
    }
    return coreDate({ worldTime, calendar, isDefaultCalendar, localize });
  } catch {
    return null;
  }
}

/** "Moonday, 14 Pharast 4725" from core's calendar: weekday, day, month, year. */
export function coreDate({ worldTime, calendar, isDefaultCalendar, localize }) {
  const cal = typeof calendar === "function" ? calendar() : null;
  if (!cal || (typeof isDefaultCalendar === "function" && isDefaultCalendar(cal))) return null;
  const parts = cal.timeToComponents(worldTime);
  const months = cal.months?.values;
  const days = cal.days?.values;
  if (!parts || !Array.isArray(months) || !months[parts.month]) return null;
  const name = (entry) => (entry?.name ? clean(localize(entry.name)) : "");
  const month = name(months[parts.month]);
  if (!month || !Number.isInteger(parts.dayOfMonth) || !Number.isInteger(parts.year)) return null;
  const weekday = Array.isArray(days) ? name(days[parts.dayOfWeek]) : "";
  const date = `${parts.dayOfMonth + 1} ${month} ${parts.year}`;
  return weekday ? `${weekday}, ${date}` : date;
}

/**
 * deps:
 *   worldTime()   game.time.worldTime
 *   date()        the label, or null (readDate with the world's functions)
 *   send(frame)   the link's send
 *   isHolder()    whether this browser holds the link
 *   now()         ms
 *   setTimeout / clearTimeout
 *   log           { debug }: never given a date
 */
export function createClock(deps) {
  const { worldTime, date, send, isHolder, now, setTimeout, clearTimeout, log } = deps;
  let timer = null;
  let lastAt = null;

  /** The `clock` event frame, or null when the time is not a number. */
  function frame() {
    const t = Number(worldTime());
    if (!Number.isFinite(t)) return null;
    const label = date();
    return { type: "event", name: "clock", data: { world_time: Math.trunc(t), date_label: label ? clean(label) : null } };
  }

  /** Send it now (the holder just connected, or the gap has passed). */
  function report() {
    if (!isHolder()) return false;
    const f = frame();
    if (!f) return false;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    send(f);
    lastAt = now();
    log.debug("quest-board | clock reported");
    return true;
  }

  return {
    frame,
    report,
    /** updateWorldTime: at most one report per MIN_GAP_MS, the last change of a
     *  burst always sent (a trailing report). */
    changed() {
      if (!isHolder()) return;
      const wait = lastAt === null ? 0 : Math.max(0, lastAt + MIN_GAP_MS - now());
      if (wait === 0) {
        report();
        return;
      }
      if (timer !== null) return;
      timer = setTimeout(() => {
        timer = null;
        report();
      }, wait);
    },
    /** The link is gone or this browser is not the holder. */
    reset() {
      if (timer !== null) clearTimeout(timer);
      timer = null;
      lastAt = null;
    },
  };
}
