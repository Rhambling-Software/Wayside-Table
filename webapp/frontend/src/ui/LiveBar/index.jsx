/**
 * LiveBar — the live-session bar (SH-6). Each state says its own words.
 *
 *   <LiveBar state="recording" session="Session 14" since="1:42:17"
 *            meta="In progress since 8:04 PM CDT"
 *            action={{ label: "Back to the table", href: "/…/table" }} />
 *
 * The state that matters is IS-306: whether a session is in progress and
 * whether the bot is recording are **independent facts**. A table can sit down,
 * mark the session in progress and never start the bot; the bot can drop out of
 * the voice channel while the session carries on. A bar with one state would
 * tell five people their evening is being captured when it is not — so each
 * has its own state, and none of them leans on its colour:
 *
 *   recording  it is being captured, and the clock is the proof
 *   playing    in progress, nothing being recorded — deliberately not the live
 *              colour, because a red bar that means "fine" teaches people to
 *              read red as "fine"
 *   stale      it was recording and the reading is old (IS-001's honesty rule)
 *
 * On a phone the bar is sticky and shares the only row of chrome the screen
 * has, so `meta` is dropped by the stylesheet. That is why the state is in the
 * bold line and never in the meta: anything carried only in the meta would, on
 * a phone, be carried by the bar's tint alone, which is exactly what IS-295
 * forbids and in the one place it would matter most.
 *
 * A microphone recording belongs to the device it runs on, not to the page
 * (#1726), so the bar also speaks for this device while its recorder is off
 * screen. `mic` is one that is being captured; the other five are the ways it
 * can need somebody, and each is said in the bold line like the rest:
 *
 *   mic-failing  still recording, and Wayside Table isn't saving it
 *   mic-muted    still recording, and hearing nothing: a phone call has the microphone
 *   mic-sending  stopped, and the end is still being sent
 *   mic-unsent   stopped, and the end couldn't be sent
 *   mic-stopped  the microphone stopped by itself
 *
 * `since` is the figure that moves. Only `recording` and `mic` draw one — a bar that
 * claims to be recording has to show something running — and it is the pulsing
 * `.dot--live` beside it that says so without words, standing still for anyone
 * who asked for less motion. The bar is a live region, so the figure is kept out
 * of it: a screen reader says the state once, not the time every second (#1761).
 */

import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";
import "./LiveBar.css";

const STATES = {
  recording: { cls: "", said: "recording" },
  playing: { cls: "livebar--quiet", icon: "table", said: "not being recorded" },
  mic: { cls: "", said: "recording from a microphone" },
  "mic-failing": { cls: "livebar--stale", icon: "warning", said: "the recording isn’t being saved" },
  "mic-muted": { cls: "livebar--stale", icon: "warning", said: "the microphone is muted" },
  "mic-sending": { cls: "livebar--quiet", icon: "clock", said: "sending the end of the recording" },
  "mic-unsent": { cls: "livebar--stale", icon: "warning", said: "the end of the recording isn’t sent" },
  "mic-stopped": { cls: "livebar--stale", icon: "warning", said: "the recording on this device stopped" },
  stale: { cls: "livebar--stale", icon: "warning", said: "recording may have stopped" },
};

export function LiveBar({ state = "recording", session, since, meta, action, className, ...rest }) {
  const s = STATES[state] ?? STATES.recording;
  return (
    <div className={cx("livebar", s.cls, className)} role="status" {...rest}>
      {s.icon ? (
        <Icon name={s.icon} />
      ) : (
        <span className="dot dot--live" aria-hidden="true" />
      )}
      <span className="livebar__body">
        <b>
          {session ? `${session} · ` : ""}
          {s.said}
          {!s.icon && since ? <span className="clock" aria-live="off"> {since}</span> : null}
        </b>
        {meta && <span className="livebar__meta">{meta}</span>}
      </span>
      {action && (
        <Button variant="primary" size="sm" href={action.href} onClick={action.onClick}>
          <Icon name={action.icon ?? "table"} />
          {action.label}
        </Button>
      )}
    </div>
  );
}
