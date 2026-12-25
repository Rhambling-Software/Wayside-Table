/**
 * Timezone-aware datetime helpers (#95).
 *
 * The scheduling bug this fixes: `DateTimePicker` emits a naive
 * `"YYYY-MM-DDTHH:MM"` wall-clock string, and the old submit paths ran it
 * through `new Date(naive).toISOString()`, which interprets the string in the
 * *browser's* zone. A GM in a different zone from the campaign therefore
 * scheduled a different instant than the wall-clock time they typed.
 *
 * The campaign timezone (`campaign.timezone`, IANA string) is the canonical
 * scheduling zone. These helpers convert the naive picker value from the
 * campaign zone to a correct UTC instant on submit, and format stored UTC
 * instants back in the campaign zone (with an explicit zone label) for display.
 *
 * Uses only native `Intl` — no date library — to keep the bundle small (the
 * entry chunk was just cut 64% in #105).
 */

/** The viewer's own IANA zone, e.g. "America/Chicago". */
/** Today where this browser is, as a date input has it: "2026-03-05". */
export function todayInput(now = new Date()) {
  const two = (n) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

/** The first and the last moment of a date input's day, where this browser is. */
export const dayStartIso = (date) => new Date(`${date}T00:00:00`).toISOString();
export const dayEndIso = (date) => new Date(`${date}T23:59:59.999`).toISOString();

export function browserZone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/**
 * The zone to actually use: the campaign's if set, else the viewer's own.
 * A campaign with no timezone falls back to the browser zone (with a settings
 * nudge shown elsewhere), preserving today's behaviour rather than guessing.
 */
export function effectiveZone(timeZone) {
  return timeZone || browserZone();
}

/**
 * Offset, in ms, of `timeZone` from UTC at a specific instant
 * (`wall-clock in zone` − `UTC`). Negative for zones west of UTC. Accounts for
 * DST because it is evaluated at the given instant.
 */
function zoneOffsetMs(instant, timeZone) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(instant);
  const f = {};
  for (const p of parts) f[p.type] = p.value;
  // Reassemble the zone's wall-clock reading as if it were UTC, then diff
  // against the true instant. `% 24` guards the engines that report midnight
  // as hour "24" under h23.
  const asUtc = Date.UTC(
    Number(f.year),
    Number(f.month) - 1,
    Number(f.day),
    Number(f.hour) % 24,
    Number(f.minute),
    Number(f.second),
  );
  return asUtc - instant.getTime();
}

/**
 * Convert a naive `"YYYY-MM-DDTHH:MM"` wall-clock time, interpreted in
 * `timeZone`, to a UTC ISO string (e.g. "2026-08-04T19:00" in America/Chicago →
 * "2026-08-05T00:00:00.000Z").
 *
 * DST-correct: the offset is resolved at the target instant, not a fixed guess,
 * so 19:00 campaign-time yields the right UTC instant in both summer and
 * winter. Returns "" for empty input.
 */
export function zonedNaiveToUtcIso(naive, timeZone) {
  if (!naive) return "";
  const zone = effectiveZone(timeZone);
  const [datePart, timePart = "00:00"] = naive.split("T");
  const [y, mo, d] = datePart.split("-").map(Number);
  const [h, mi] = timePart.split(":").map(Number);

  // Start by treating the wall-clock as if it were already UTC, then subtract
  // the zone offset. Because the offset itself depends on the instant (DST),
  // re-evaluate once at the corrected instant — this second pass resolves the
  // spring-forward/fall-back boundaries. Two passes is sufficient: the only
  // remaining discontinuities are the ~1h DST folds, which a single correction
  // step settles.
  const guessMs = Date.UTC(y, mo - 1, d, h, mi, 0);
  const offset1 = zoneOffsetMs(new Date(guessMs), zone);
  let utcMs = guessMs - offset1;
  const offset2 = zoneOffsetMs(new Date(utcMs), zone);
  if (offset2 !== offset1) utcMs = guessMs - offset2;

  return new Date(utcMs).toISOString();
}

/**
 * The other direction: an instant, as the naive `"YYYY-MM-DDTHH:MM"` wall clock
 * it reads as in `timeZone` — what a picker authoring in the campaign's zone
 * starts from when it is handed a time that already exists ("Start the vote
 * again" offers the current times back, #730). "" for empty input.
 */
export function utcIsoToZonedNaive(instant, timeZone) {
  if (!instant) return "";
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: effectiveZone(timeZone),
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(toDate(instant));
  const f = {};
  for (const p of parts) f[p.type] = p.value;
  return `${f.year}-${f.month}-${f.day}T${String(Number(f.hour) % 24).padStart(2, "0")}:${f.minute}`;
}

/** Coerce an ISO string or Date to a Date. */
function toDate(instant) {
  return instant instanceof Date ? instant : new Date(instant);
}

/**
 * Format a UTC instant in `timeZone` using `Intl` options. Thin wrapper that
 * always pins the zone explicitly (never the implicit browser zone).
 */
export function formatZoned(instant, timeZone, options = {}) {
  if (!instant) return "";
  return toDate(instant).toLocaleString(undefined, {
    timeZone: effectiveZone(timeZone),
    ...options,
  });
}

/** A session's calendar date in the campaign zone, e.g. "9/10/2026". */
export function sessionDateLabel(instant, timeZone) {
  return formatZoned(instant, timeZone, {
    year: "numeric",
    month: "numeric",
    day: "numeric",
  });
}

/**
 * How a session reads in a picker (#374).
 *
 * Untitled sessions used to render as "Untitled session" — every one of them,
 * identically — which made a dropdown of four unnamed occurrences of a weekly
 * game unusable: there was nothing in it to choose *between*. A session that
 * has no title still has a date, and the date is what a GM knows it by.
 */
export function sessionPickerLabel(session, timeZone) {
  if (!session) return "";
  if (session.title) return session.title;
  // D300: an untitled session is "Session N", with its date to tell a run of
  // them apart.
  const name = session.number != null ? `Session ${session.number}` : null;
  if (session.confirmed_time) {
    const date = sessionDateLabel(session.confirmed_time, timeZone);
    return name ? `${name} · ${date}` : date;
  }
  return name ?? "Session";
}

/** Short zone label for an instant, e.g. "CDT" / "GMT+1". "" if unavailable. */
export function zoneShortLabel(instant, timeZone) {
  if (!instant) return "";
  const parts = new Intl.DateTimeFormat(undefined, {
    timeZone: effectiveZone(timeZone),
    timeZoneName: "short",
  }).formatToParts(toDate(instant));
  const tz = parts.find((p) => p.type === "timeZoneName");
  return tz ? tz.value : "";
}

const SESSION_TIME_FMT = {
  weekday: "short",
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
};

/**
 * Standard session/slot time display: the instant rendered in the campaign zone
 * with an explicit zone label appended (e.g. "Tue, Aug 4, 2026, 7:00 PM CDT"),
 * so a time is never ambiguous about which zone it is in.
 */
export function formatSessionTime(instant, timeZone, options = {}) {
  if (!instant) return "";
  const zone = effectiveZone(timeZone);
  const body = formatZoned(instant, zone, { ...SESSION_TIME_FMT, ...options });
  const label = zoneShortLabel(instant, zone);
  return label ? `${body} ${label}` : body;
}

// ── Floating (date-only) values — milestones ─────────────────────────────────
//
// Milestone dates are calendar dates, not instants: "the Duke's ball is on
// Aug 4" should read Aug 4 for everyone, in every zone. They are anchored at
// UTC noon on write and always displayed in UTC, so no viewer offset can push
// the label onto an adjacent day. (Legacy rows were written at UTC midnight,
// which also displays correctly under UTC, so no migration is needed.)

/** A "YYYY-MM-DD" date input value → a UTC-noon ISO instant for storage. */
export function floatingDateToUtcIso(dateStr) {
  if (!dateStr) return null;
  return `${dateStr}T12:00:00.000Z`;
}

/** Format a stored floating-date instant as a calendar date, in UTC. */
export function formatFloatingDate(instant, options = {}) {
  if (!instant) return "";
  return toDate(instant).toLocaleDateString(undefined, {
    timeZone: "UTC",
    year: "numeric",
    month: "short",
    day: "numeric",
    ...options,
  });
}

/** A stored floating-date instant → "YYYY-MM-DD" for a date input, in UTC. */
export function utcIsoToDateInput(instant) {
  if (!instant) return "";
  return toDate(instant).toISOString().slice(0, 10);
}
