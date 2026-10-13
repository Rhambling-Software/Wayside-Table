/**
 * Add to your calendar (SE-147, SE-148, SE-150) — lifted out of This week
 * (CAMP-1) when the session page needed the same two ways in (#730, lane 4,
 * SESS-2).
 *
 * Only while there is a time to add and the evening has not started: an
 * invitation to an event under way is no use to anyone, and a cancelled one
 * has none (D9). D20 retired the `.ics` compatibility note (SE-149): true, read
 * once, and furniture from then on.
 *
 * **The event lasts as long as the session is planned for** — its `end_time`,
 * or the series' default duration — and not the fixed four hours it always was
 * (the drawing's caption). Four hours stays only as the last resort for a
 * one-off session nobody gave an end, because that is what the `.ics` the
 * server builds says too, and the two ways in must agree.
 *
 * The `.ics` is a plain download from the backend rather than a blob built
 * here, so the event's times are computed once, server-side, from the same
 * fields the subscription feed and the emailed invites use.
 *
 * Two drawings of it:
 * - **This week** (`CalendarPanel`): a labelled pair of buttons in the side
 *   column.
 * - **The session page** (`CalendarMenu`): one "Add to your calendar ▾" beside
 *   the time, opening a menu named for what each item does.
 */

import { useState } from "react";
import { Button, Icon, Menu, MenuGroup, MenuItem } from "../../ui/index.js";
import { sessionLabel } from "../../vocabulary.js";

/** Four hours: the server's own default, for a session with no end at all. */
const FALLBACK_MINUTES = 240;

/** YYYYMMDDTHHMMSSZ, which is what Google's template URL wants. */
const gcalStamp = (date) => date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");

/** When the event ends: `end_time`, else `minutes` after the start. */
export function eventEnd(session, minutes) {
  const start = new Date(session.confirmed_time);
  // An end that is not after the start is no end (#1159: a moved session once
  // kept its old one).
  if (session.end_time) {
    const end = new Date(session.end_time);
    if (end > start) return end;
  }
  return new Date(start.getTime() + (minutes || FALLBACK_MINUTES) * 60_000);
}

export function googleCalendarUrl(session, { minutes } = {}) {
  const start = new Date(session.confirmed_time);
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: session.title || sessionLabel(session),
    dates: `${gcalStamp(start)}/${gcalStamp(eventEnd(session, minutes))}`,
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

export const icsHref = (session) => `/api/sessions/${session.id}/calendar.ics`;

/** This week's: two buttons under a label. */
export function CalendarPanel({ session }) {
  return (
    <div>
      <span className="label">
        <Icon name="calendar-add" /> Add to your calendar
      </span>
      <div className="row-wrap">
        <Button
          size="sm"
          href={googleCalendarUrl(session)}
          target="_blank"
          rel="noopener noreferrer"
        >
          Google Calendar
        </Button>
        <Button size="sm" href={icsHref(session)} download>
          Download .ics
        </Button>
      </div>
    </div>
  );
}

/**
 * The session page's: one button beside the time, and a menu (lane 0's, so
 * the keyboard and Escape work as everywhere else). Google opens in a new
 * tab, said with ↗ and in words for a screen reader; the `.ics` downloads.
 */
export function CalendarMenu({ session, minutes }) {
  const [open, setOpen] = useState(false);
  return (
    <Menu
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label="Add to your calendar"
      align="left"
      trigger={({ ref, props }) => (
        <Button ref={ref} {...props}>
          <Icon name="events" /> Add to your calendar{" "}
          <span aria-hidden="true">{open ? "▴" : "▾"}</span>
        </Button>
      )}
    >
      <MenuGroup>
        <MenuItem
          onSelect={() =>
            window.open(googleCalendarUrl(session, { minutes }), "_blank", "noopener,noreferrer")
          }
        >
          Google Calendar <span aria-hidden="true">↗</span>
          <span className="sr-only"> (opens in a new tab)</span>
        </MenuItem>
        <MenuItem onSelect={() => window.location.assign(icsHref(session))}>
          Apple Calendar, Outlook and others (.ics)
        </MenuItem>
      </MenuGroup>
    </Menu>
  );
}
