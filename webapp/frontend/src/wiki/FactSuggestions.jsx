/**
 * Facts the session may have changed (#1280, D323 to D326): the small pieces
 * the queue (`pages/wiki/Suggestions.jsx`) and the editor's facts panel
 * (`pages/wiki/Editor.jsx`) share, drawn in lane 6j.
 */

import { Link } from "react-router";
import "./FactSuggestions.css";

/** Status is the one fact with fixed values (D323). */
export const STATUS_VALUES = ["Alive", "Dead", "Missing", "Unknown"];

/** Seconds into the recording as `h:mm:ss`. */
export function heardAt(seconds) {
  if (seconds == null || Number.isNaN(Number(seconds))) return null;
  const s = Math.max(0, Math.floor(Number(seconds)));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const pad = (n) => String(n).padStart(2, "0");
  return `${h}:${pad(m)}:${pad(s % 60)}`;
}

/** "1 fact may have changed", "3 facts may have changed". */
export const factsMayHaveChanged = (n) => `${n} fact${n === 1 ? "" : "s"} may have changed`;

/** The words from the recording, as a real blockquote with who said them and when. */
export function FactQuote({ suggestion, sessionHref }) {
  const { quote, speaker, session, at_seconds: at } = suggestion;
  const time = heardAt(at);
  const sessionLabel = session ? `Session ${session.number}` : null;
  return (
    <blockquote className="fsug-quote">
      {/* A quote blanked with its transcript (#1280) leaves only who and when. */}
      {quote && <p>“{quote}”</p>}
      {(speaker || sessionLabel || time) && (
        <footer className="fsug-quote__who">
          — {speaker}
          {speaker && sessionLabel ? ", " : ""}
          {sessionLabel &&
            (sessionHref ? (
              <Link className="linkish" to={sessionHref}>
                {sessionLabel}
              </Link>
            ) : (
              sessionLabel
            ))}
          {time ? ` at ${time}` : ""}
        </footer>
      )}
    </blockquote>
  );
}
