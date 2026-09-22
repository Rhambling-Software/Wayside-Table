/**
 * The doors in the footer of every public page (D15, amended by D63).
 *
 * One list, in one file, because the footer is on all twelve of them and the
 * pages behind half of these links are built later in this lane. A later PR
 * adds a row here and every public page gains the door.
 *
 * Today it carries only the doors that exist: the version (the frame fetches
 * it from `GET /api/meta`), **The project**, and **Help**. Accessibility,
 * Privacy and Licences & notices are in the drawing — the footer is six things
 * there — but their pages are PUB-10, PUB-12 and PUB-6, later in lane 2.
 * Adding the links now would ship three dead ones, and main is deployable
 * after every PR (build plan §2). `AppFrame.jsx` says the same about the
 * signed-in footer, for the same reason.
 */

import { HELP } from "../vocabulary.js";

/** Where Quest Board itself lives. The front door's "free software" too. */
export const PROJECT_URL = "https://git.rhoving.com/rbrooks/Quest-Board";

/**
 * Where the operator documentation lives, including the administrator's guide
 * that is deliberately not in the app (IS-390, D63). Help's index points here;
 * so will Admin's index and About this server, when lane 7 draws them.
 */
export const PROJECT_WIKI_URL = `${PROJECT_URL}/wiki`;

export const PUBLIC_LINKS = [
  { label: "The project", href: PROJECT_URL },
  { label: HELP, href: "/help" },
];
