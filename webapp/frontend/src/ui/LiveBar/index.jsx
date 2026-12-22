/**
 * LiveBar — the live-session bar (SH-6). Three states, each saying its own words.
 *
 *   <LiveBar state="recording" session="Session 14" since="1:42:17"
 *            meta="In progress since 8:04 PM CDT"
 *            action={{ label: "Back to the table", href: "/…/table" }} />
 *
 * The state that matters is IS-306: whether a session is in progress and
 * whether the bot is recording are **independent facts**. A table can sit down,
 * mark the session in progress and never start the bot; the bot can drop out of
 * the voice channel while the session carries on. A bar with one state would
 * tell five people their evening is being captured when it is not — so there
 * are three, and none of them leans on its colour:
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
 * `since` is the figure that moves. Only `recording` draws one — a bar that
 * claims to be recording has to show something running — and it is the pulsing
 * `.dot--live` beside it that says so without words, standing still for anyone
 * who asked for less motion.
 */

import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";
import "./LiveBar.css";

const STATES = {
  recording: { cls: "", said: "recording" },
  playing: { cls: "livebar--quiet", icon: "table", said: "not being recorded" },
  mic: { cls: "", said: "recording from a microphone" },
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
          {!s.icon && since ? <span className="clock"> {since}</span> : null}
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
