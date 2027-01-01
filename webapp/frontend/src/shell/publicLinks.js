/**
 * The doors in the footer of every page, public or not (D15, amended by D63).
 *
 * One list, in one file, because the footer is on all twelve public pages and
 * on every signed-in one as well: `AppFrame` draws this same array, so the two
 * footers cannot drift apart.
 *
 * Six things, in the order the drawing gives them — the version (the frame
 * fetches it from `GET /api/meta`), **The project**, **Help**,
 * **Accessibility**, **Privacy**, **Licences & notices**. The last three are
 * the only doors their pages have: none of them belongs in the Contents, which
 * is for the campaign you are reading, and none belongs in the account menu,
 * which is for you. That is the whole case for having a footer (`ui/Footer`).
 */

import { ACCESSIBILITY, HELP, LICENCES_AND_NOTICES, PRIVACY, TERMS } from "../vocabulary.js";

/** Where Wayside Table itself lives. The front door's "free software" too. */
export const PROJECT_URL = "https://git.rhoving.com/rbrooks/Wayside-Table";

/**
 * Where the operator documentation lives, including the administrator's guide
 * that is deliberately not in the app (IS-390, D63). Help's index points here;
 * so will Admin's index and About this server, when lane 7 draws them.
 */
export const PROJECT_WIKI_URL = `${PROJECT_URL}/wiki`;

export const PUBLIC_LINKS = [
  { label: "The project", href: PROJECT_URL },
  { label: HELP, href: "/help" },
  { label: ACCESSIBILITY, href: "/accessibility" },
  { label: PRIVACY, href: "/privacy" },
  { label: LICENCES_AND_NOTICES, href: "/licences" },
];

/**
 * The same, and this server's own terms before Privacy when it has any
 * (#1871). Their address comes with the version, from `GET /api/meta`. They
 * are never a page of the app, so the router leaves the link alone.
 */
export function publicLinks(termsUrl) {
  if (!termsUrl) return PUBLIC_LINKS;
  const at = PUBLIC_LINKS.findIndex((l) => l.label === PRIVACY);
  return [
    ...PUBLIC_LINKS.slice(0, at),
    { label: TERMS, href: termsUrl, rel: "external" },
    ...PUBLIC_LINKS.slice(at),
  ];
}
