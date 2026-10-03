/**
 * Is it ready? (SE-048 and the eight states beside it; the drawing's
 * `transcriptState`; #730.)
 *
 * The one piece of the machinery a player does want: an icon, a word and a
 * sentence, never a colour on its own and never a bare spinner. Still working
 * is lane 0's `Busy` — how long so far, and how long it usually takes — so
 * waiting has a shape. What it says is `read.js`'s `transcriptState`; this only
 * draws it. The GM's Review tab draws the same line (SE-028, SE-051…).
 */

import { Busy, Icon } from "../../ui/index.js";

export default function TranscriptState({ state }) {
  if (!state) return null;
  return (
    <div className={`tstate tstate--${state.look}`} role="status" aria-live="polite">
      {state.icon && (
        <span className="tstate__i">
          {state.icon === "spin" ? (
            <span className="spin" aria-hidden="true" />
          ) : (
            <Icon name={state.icon} />
          )}
        </span>
      )}
      <div className="tstate__body">
        <b>{state.title}</b>
        {state.busy && (
          <Busy className="tstate__busy" role={undefined} aria-live={undefined} since={state.busy.since ?? undefined} usually={state.busy.usually}>
            {state.busy.text}
          </Busy>
        )}
        {state.body && <span className="form__hint">{state.body}</span>}
      </div>
    </div>
  );
}
