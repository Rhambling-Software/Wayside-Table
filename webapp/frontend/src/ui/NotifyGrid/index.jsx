/**
 * NotifyGrid — D48's grid: a row per kind of news, a column per way of
 * hearing about it (HOME-6, the kit's `notifyGrid`).
 *
 *   <NotifyGrid
 *     email                       // draw the Email column
 *     dm                          // draw the Discord DM column
 *     dmWarning                   // Discord refused the last DM: a warning
 *                                  // icon before the column's name
 *     rows={[{
 *       id: "sessions",
 *       title: "Sessions",
 *       sub: "times, votes, reminders, changes",
 *       inApp: true,              // "Always"; false draws an em dash; a
 *                                  // string draws that word instead, faint
 *                                  // and with no check (D225's "On Home")
 *       email: "each",            // "each" | "off", or null for an em dash
 *       dm: false,                // the switch, or null for an em dash
 *       indent: false,            // D232: a sub-row of the one above it
 *       day: 0,                   // the weekly digest's weekday (0 Monday to
 *                                  // 6 Sunday): a second select under the
 *                                  // email one, only while that is "each"
 *     }]}
 *     onEmail={(id, value) => …}
 *     onDay={(id, weekday) => …}
 *     onDm={(id, on) => …}
 *   />
 *
 * **A column appears only where it can work** (D36). No mail set up on the
 * instance, no Email column; nothing able to send a Discord DM, no Discord DM
 * column and a line underneath saying why. A column of switches that do
 * nothing is worse than no column, because it looks like a setting somebody
 * has made.
 *
 * `dmHint` is that line. It defaults to the drawing's sentence, which is the
 * one reason the kit wrote words for — Discord not linked yet — and a caller
 * with a different reason passes it instead.
 *
 * **In-app is on for every row except one told apart by a string `inApp`**
 * (D225/D232): the star-and-wish ask does not go to the bell at all, so its
 * cell reads "On Home" instead of "Always" and carries no check. The column
 * says so rather than offering a switch that is stuck.
 *
 * Phone and desktop are one markup, as everything here is: `.nbox` is a
 * container, and under 32rem the kit's own stylesheet turns each row into a
 * block with its controls beneath and labels beside them, and hides the `In
 * Wayside Table` column — which is why the note above the table (`note`) has to
 * say, in words, whatever that column would otherwise have shown per row.
 * Its default covers the ordinary case and is amended automatically for any
 * row whose `inApp` is a string, so a narrow phone is never told everything
 * reaches the bell when a row on the same page says otherwise. Nothing
 * branches in JavaScript beyond building that sentence.
 *
 * ## Why the controls are not `Select` and `Toggle`
 *
 * Both of those draw a *row* — a label above or beside the control — which is
 * right in a form and wrong in a table cell, where the column heading is
 * already the label. So the cells carry the bare `.field` and `.tog__sw` the
 * kit draws, and each one takes its accessible name from the two headings it
 * sits under (`aria-labelledby="<the kind> <the column>"`), which is the table
 * pattern and reads as "Sessions, Email" rather than five controls all called
 * "Email". The switch is `role="switch"`, as `Toggle`'s is.
 *
 * ## What is not in here
 *
 * The per-campaign mutes and the Save below them. Both are the page's: they
 * are a different list from a different endpoint, and the grid is the thing
 * with a drawing.
 */

import { useId } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
// The switch draws with the toggle's own classes without being a `Toggle`
// (above) — its stylesheet, not its component.
import "../Toggle/Toggle.css";
import "./NotifyGrid.css";

/** Email's two settings. The weekly digest (#11) is a row of its own, email's alone, not a third choice. */
export const EMAIL_CHOICES = [
  { value: "each", label: "Each one" },
  { value: "off", label: "Off" },
];

/** The weekly digest's day choice, Monday first as the server counts them. */
export const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

const DASH = (
  <span className="faint" aria-label="not available">
    —
  </span>
);

/** The narrow-screen note's default: what the hidden "In Wayside Table" column
 *  would have said, once, for the whole grid — amended for any row whose
 *  `inApp` is a string rather than left to say "always" when one row is not
 *  (D225/D232's "On Home"). */
function defaultNote(rows) {
  const exceptions = rows.filter((row) => typeof row.inApp === "string");
  if (exceptions.length === 0) {
    return "Everything also comes to the bell in Wayside Table, always.";
  }
  const named = exceptions.map((row) => `${row.title} (${row.inApp})`).join(", ");
  return `Everything also comes to the bell in Wayside Table, except ${named}.`;
}

export function NotifyGrid({
  rows = [],
  email = false,
  dm = false,
  dmWarning = false,
  note,
  dmHint = "Discord DMs become a choice here once your Discord is linked, under Connected accounts.",
  onEmail,
  onDm,
  onDay,
  className,
  ...rest
}) {
  const auto = useId();
  const appId = `${auto}app`;
  const emailId = `${auto}email`;
  const dmId = `${auto}dm`;
  const rowId = (id) => `${auto}r-${id}`;
  const noteText = note ?? defaultNote(rows);

  return (
    <div className={cx("nbox", className)} {...rest}>
      {/* Drawn only on a narrow screen, where the In Wayside Table column is
          hidden: the same fact, said once instead of once a row. */}
      <p className="ngrid__note">
        <Icon name="bell" />
        {noteText}
      </p>
      <table className="ngrid">
        <thead>
          <tr>
            {/* Named, not empty: it is the column the rows are named in, and a
                blank heading is a column a screen reader cannot announce. */}
            <th scope="col">
              <span className="sr-only">What happened</span>
            </th>
            <th scope="col" id={appId}>
              In Wayside Table
            </th>
            {email && (
              <th scope="col" id={emailId}>
                Email
              </th>
            )}
            {dm && (
              <th scope="col" id={dmId}>
                {dmWarning && <Icon name="warning" />} Discord DM
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className={cx(row.indent && "ngrid__sub")}>
              {/* The id is on the *name*, not on the whole cell: the sub-line
                  says what the kind covers and is worth reading, but a control
                  called "Sessions times, votes, reminders, changes Email" is a
                  control nobody can pick out of a list of five. */}
              <th scope="row">
                {/* D232: the star-and-wish ask is its own line under
                    Sessions, indented, so wanting one says nothing about
                    wanting the other. */}
                {row.indent && (
                  <span className="ngrid__arrow" aria-hidden="true">
                    ↳
                  </span>
                )}
                <span id={rowId(row.id)}>{row.title}</span>
                {row.sub && <span className="sub">{row.sub}</span>}
              </th>
              <td className="ngrid__app">
                {row.inApp === false ? (
                  DASH
                ) : typeof row.inApp === "string" ? (
                  // D225: Home asks the star-and-wish itself, so its cell
                  // says where rather than claiming the bell has it too.
                  <span className="faint">{row.inApp}</span>
                ) : (
                  <span className="always">
                    <Icon name="good" /> Always
                  </span>
                )}
              </td>
              {email && (
                <td>
                  <span className="ngrid__l" aria-hidden="true">
                    Email
                  </span>
                  {row.email == null ? (
                    DASH
                  ) : (
                    <select
                      className="field"
                      value={row.email}
                      aria-labelledby={`${rowId(row.id)} ${emailId}`}
                      onChange={(e) => onEmail?.(row.id, e.target.value)}
                    >
                      {EMAIL_CHOICES.map((choice) => (
                        <option key={choice.value} value={choice.value}>
                          {choice.label}
                        </option>
                      ))}
                    </select>
                  )}
                  {row.day != null && row.email === "each" && (
                    <select
                      className="field ngrid__day"
                      value={row.day}
                      aria-label={`${row.title} day`}
                      onChange={(e) => onDay?.(row.id, Number(e.target.value))}
                    >
                      {WEEKDAYS.map((name, index) => (
                        <option key={name} value={index}>
                          {name}
                        </option>
                      ))}
                    </select>
                  )}
                </td>
              )}
              {dm && (
                <td>
                  <span className="ngrid__l" aria-hidden="true">
                    Discord DM
                  </span>
                  {row.dm == null ? (
                    DASH
                  ) : (
                    <button
                      type="button"
                      role="switch"
                      className="tog__sw"
                      aria-checked={Boolean(row.dm)}
                      aria-labelledby={`${rowId(row.id)} ${dmId}`}
                      onClick={() => onDm?.(row.id, !row.dm)}
                    />
                  )}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {!dm && dmHint && <p className="form__hint ngrid__after">{dmHint}</p>}
    </div>
  );
}
