/**
 * A session's one time, as the page's `## When` states it (D17; the drawing's
 * `whenLine`): the reader's own, with its abbreviation — drawn faint, never
 * dropped, because it is what tells a traveller their device has moved — and,
 * only when the table calls it another day, the line that reconciles the two.
 */

import { Icon } from "../../ui/index.js";
import { whenText } from "../../utils/when.js";
import { tableDayIfOther } from "./sessionText.js";

export default function WhenLine({ at, tableZone }) {
  const text = whenText(at);
  const m = /^(.*?)(\s+\S+)$/.exec(text);
  const theirs = tableDayIfOther(at, tableZone);
  return (
    <>
      <p className="hero__when sess__when">
        {m ? (
          <>
            {m[1]}
            <span className="faint">{m[2]}</span>
          </>
        ) : (
          text
        )}
      </p>
      {theirs && (
        <p className="form__hint">
          <Icon name="warning" /> The table calls this {theirs}’s session.
        </p>
      )}
    </>
  );
}
