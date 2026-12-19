/**
 * SaveState — the line in a header that says which of four states a
 * self-saving document is in (D40).
 *
 *   saved     "Saved at 21:14" — the usual state, and the quietest
 *   saving    "Saving…", with the spinner
 *   failed    the text is still here; the one link is Try again
 *   conflict  somebody else changed it; the one link is See what changed
 *
 * There is no Save button on a document that carries this (D40); the header
 * always says where the document stands, so there is never a reason to
 * wonder. Saved and saving are a polite live region — heard once, when the
 * reader is between things. Failed and conflict are alerts: both mean the
 * document on screen and the document on the server have parted company, and
 * a reader who does not hear that may close the tab.
 *
 * It is one <p> in every state, deliberately: React keeps the same node, so
 * the live region exists before the words change, which is the only way the
 * change is announced at all.
 *
 * `blank` keeps the line but leaves it empty while nothing has been saved yet.
 * `note` replaces the failed text with the page's own words.
 *
 * `at` is a Date (or epoch ms) the caller owns. This component never reads
 * the clock — it formats what it is given, so a render is pure and a still on
 * /design says the same time every time it is drawn.
 */

import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import "./SaveState.css";

/* "21:14". Built once, at module scope: a formatter is expensive and this one
   depends on nothing that changes. h23 because the kit's headers are drawn in
   24-hour time (lane 5, lane 9), and because "21:14" is unambiguous at a
   glance in a line nobody is meant to stop and read. */
const TIME = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" });

export function SaveState({ state = "saved", at, who, when, onRetry, onSee, note, blank = false, className, ...rest }) {
  const warn = state === "failed" || state === "conflict";

  let body;
  if (state === "saving") {
    body = (
      <>
        <span className="spin" aria-hidden="true" />
        <span>Saving…</span>
      </>
    );
  } else if (state === "failed" && note) {
    // A refusal that left nothing typed: the words are the page's, and there is nothing to try again.
    body = (
      <>
        <Icon name="warning" />
        <span>{note}</span>
      </>
    );
  } else if (state === "failed") {
    body = (
      <>
        <Icon name="warning" />
        <span>
          Not saved. Your changes are still here, and on this device.{" "}
          <button type="button" className="linkish" onClick={onRetry}>
            Try again
          </button>
        </span>
      </>
    );
  } else if (state === "conflict") {
    body = (
      <>
        <Icon name="warning" />
        <span>
          {who ?? "Someone else"} changed this sheet{when ? ` ${when}` : ""}.{" "}
          <button type="button" className="linkish" onClick={onSee}>
            See what changed
          </button>
        </span>
      </>
    );
  } else if (blank && at == null) {
    // Nothing has been saved in this sitting: the line is there (so a change is heard) and says nothing.
    body = null;
  } else {
    body = (
      <>
        <Icon name="good" />
        <span>{at == null ? "Saved" : `Saved at ${TIME.format(at)}`}</span>
      </>
    );
  }

  return (
    <p
      className={cx("save", warn && "save--warn", className)}
      role={warn ? "alert" : "status"}
      aria-live={warn ? undefined : "polite"}
      {...rest}
    >
      {body}
    </p>
  );
}
