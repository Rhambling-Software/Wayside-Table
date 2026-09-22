/**
 * Stop — a full-page stop (D65, D66): one line in the game's voice, then the
 * plain fact and the way out. Not found, not yours, it would not load, signed
 * out, the server is down. The only place the app is allowed a themed line;
 * everything inline stays plain (D65).
 *
 *   label   the eyebrow: "Not found", "Not for you"
 *   voice   the one themed line, as the heading
 *   plain   the fact, in plain words, and what to do
 *   actions the way out
 *   said    what the server actually said, folded away for whoever reports it
 */

import { cx } from "../cx.js";
import "./Stop.css";

export function Stop({ label, voice, plain, actions, said, className }) {
  return (
    <div className={cx("stop", className)} role="alert">
      {label && <span className="label">{label}</span>}
      <h1 className="stop__voice">{voice}</h1>
      {plain && <p className="stop__plain">{plain}</p>}
      {actions && <div className="row-wrap stop__acts">{actions}</div>}
      {said && (
        <details className="stop__said">
          <summary>What it said</summary>
          <pre>{said}</pre>
        </details>
      )}
    </div>
  );
}
