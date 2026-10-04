/**
 * Accessibility — `/accessibility` (PUB-10; `IS-293`, D4).
 *
 * D4 asked for this page: the target, what is done, the known gaps, and how to
 * report a barrier. #367 sets the target — WCAG 2.2 AA — but names no page,
 * and until now there was nowhere in the app that said so.
 *
 * **The gaps are the point.** A statement claiming nothing is wrong is worth
 * nothing, and it is worse than nothing to the reader it is written for, who
 * has already met the thing it does not mention. The three listed are the ones
 * the prototype already knows are hard: dragging on the board at the table,
 * panning the map, and moving through a long transcript. They are named with
 * what is true about each — there *is* a keyboard way onto the board, and it
 * is slower — because "partially accessible" tells nobody whether they can do
 * the thing today.
 *
 * Static, with no endpoint behind it. Everything here is a fact about Quest
 * Board rather than about one server, which is also why the way to report a
 * barrier is the project rather than an address invented for this page: the
 * one address this server *does* know is its operator's, and that is on the
 * privacy page, where it is kept current in one place.
 *
 * The list is kept honest as the rebuild lands — a lane that fixes one of
 * these removes its line, and a lane that breaks something adds one. The page
 * says so in as many words, so a reader knows what the list is and is not.
 */

import { PublicPage } from "../shell/PublicPage.jsx";
import { PROJECT_URL } from "../shell/publicLinks.js";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { ACCESSIBILITY, pageTitle } from "../vocabulary.js";
import "./Accessibility.css";

const DONE = [
  "Every colour that carries meaning is said in words as well.",
  "Light, dark, and following the system, on every page.",
  "Keyboard reachable: menus, dialogs, the board at the table.",
];

const GAPS = [
  [
    "The board at the table",
    "cards are moved by dragging; there is a keyboard way, and it is slower.",
  ],
  [
    "The map",
    "the arrow keys pan and + and − zoom only while the map itself has focus, not one of its markers; the zoom buttons work anywhere.",
  ],
  [
    "Map markers",
    "two drawn very close together overlap where they can be pressed, and a press goes to the nearer one; each is still reached with Tab and opened with Enter, and the “On this map” list opens any of them.",
  ],
  [
    "Status changes",
    "when one appears with its message, not every screen reader announces it; a manual pass with a screen reader is still to do.",
  ],
  [
    "Long transcripts",
    "a screen reader reads them a paragraph at a time; jumping by speaker is planned.",
  ],
];

export default function Accessibility() {
  useDocumentTitle(pageTitle(ACCESSIBILITY));
  return (
    <PublicPage className="puba11y" onThisPage>
      <span className="label">{ACCESSIBILITY}</span>
      <h1>How accessible Quest Board is, and where it is not</h1>
      <p className="pub__lead">
        Quest Board aims at <b>WCAG 2.2 AA</b>. This page says how far it has got,
        what is known to be wrong, and how to tell us about something that is not listed.
      </p>

      <h2>What is done</h2>
      <ul>
        {DONE.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>

      <h2>Known gaps</h2>
      <ul className="gapl">
        {GAPS.map(([what, why]) => (
          <li key={what}>
            <b>{what}</b> — {why}
          </li>
        ))}
      </ul>
      <p className="pub__small">
        This list is kept honest as the rebuild lands: if something here is fixed, it goes;
        if the rebuild breaks something, it is added.
      </p>

      <h2>Telling us</h2>
      <p>
        Open an issue on <a href={PROJECT_URL}>the project</a>, or write to whoever runs this
        server — their address is on the <a href="/privacy">privacy page</a>. Say what you
        were doing and what got in the way; you do not need to know the standard.
      </p>
    </PublicPage>
  );
}
