/**
 * Help — the end-user guides, in the app (PUB-5, D63; #390; Foundry #1426).
 *
 * `docs/` is entirely developer- and operator-facing. These two are for the
 * people who use Wayside Table: a GM setting up their first campaign, and a
 * player who has just been handed an invite link. They live in `src/help/*.md`
 * and are pulled in with Vite's `?raw`, so they are plain markdown a
 * non-programmer can edit and review, they are version-controlled next to the
 * features they describe, and they ship in the bundle rather than being
 * fetched — a help page that fails to load is a poor kind of help.
 *
 * **Public routes**, deliberately (D63). A player reads "Joining a campaign"
 * before they have an account: this is what the front door, the sign-in page
 * and the invitation point at, and putting it behind AuthGuard would bounce
 * exactly the reader it is written for.
 *
 * Three things here are decisions rather than layout:
 *
 * - **The index's section lists are read out of the markdown**, never typed
 *   here. A hand-written copy is a copy that goes stale the first time a guide
 *   is edited — and one already had: the player guide's fourth section was
 *   renamed "Home" when lane 1 renamed the page, and every list of it written
 *   anywhere else still said "The dashboard". So is each guide's title, which
 *   is its own `#` heading.
 * - **A guide that does not exist is the index, saying so** (SH-093), not an
 *   error page. Somebody mistyping `/help/players` wants the list of guides,
 *   and an error screen makes a typo look like a fault.
 * - **There is no administrator's guide in here** (IS-390). It lives in the
 *   project's wiki with the rest of the operator documentation, and the index
 *   says so in one line rather than leaving a self-hoster hunting.
 *
 * The body is react-markdown with the frame's own type (`PublicPage.css`
 * styles `h1`, `h2`, `p`, `ul` and `blockquote` inside the card), so only two
 * elements have a component of their own: the anchor — internal links stay in
 * the app, everything else opens in a new tab (SH-095) — and the `##` section
 * heading, which carries a stable id for "On this page" (D110). It does not reuse the
 * wiki article's `BodyWithLinks`: that one is built around `[[wiki link]]`
 * resolution inside a campaign, needs a campaign id and an entry lookup, and
 * importing it here would pull the whole wiki page into this chunk.
 */

import { useParams } from "react-router";
import ReactMarkdown from "react-markdown";
import { PublicPage } from "../shell/PublicPage.jsx";
import { slug } from "../ui/index.js";
import { PROJECT_WIKI_URL } from "../shell/publicLinks.js";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { HELP, pageTitle } from "../vocabulary.js";
import gmGuide from "../help/running-your-first-campaign.md?raw";
import playerGuide from "../help/joining-a-campaign.md?raw";
import foundryGuide from "../help/connecting-foundry.md?raw";
import "./HelpPage.css";

/* ── The guides, read out of themselves ───────────────────────────────────── */

/** A guide's own `#` heading. The title is the guide's, not a copy of it. */
export function titleOf(markdown) {
  return /^#[^#].*$/m.exec(markdown)?.[0].slice(1).trim() ?? "";
}

/**
 * A guide's `##` headings, in order — the twenty sections of the two of them
 * (SH-098 to SH-119). Fenced blocks are skipped, so a `## ` inside an example
 * is not mistaken for a section, and `###` sub-headings are not sections.
 */
export function sectionsOf(markdown) {
  const out = [];
  let fenced = false;
  for (const line of String(markdown).split("\n")) {
    if (/^\s*(```|~~~)/.test(line)) fenced = !fenced;
    else if (!fenced && /^##[^#]/.test(line)) out.push(line.slice(2).trim());
  }
  return out;
}

function guide(body, blurb) {
  return { title: titleOf(body), sections: sectionsOf(body), blurb, body };
}

export const GUIDES = {
  // The drawing's order: the guide most readers of this page want is first.
  player: guide(
    playerGuide,
    "For players: invitations, voting, being recorded, and what happens after a session.",
  ),
  gm: guide(
    gmGuide,
    "For GMs: making a campaign, inviting people, Discord, recording, playing at the table, and what a session produces.",
  ),
  foundry: guide(
    foundryGuide,
    "For GMs who play in Foundry VTT: pairing a world, sending things to it, character sheets, and what it records.",
  ),
};

const ORDER = ["player", "gm", "foundry"];
const OTHER = { player: "gm", gm: "player", foundry: "gm" };

/** "Running your first campaign" → "running your first campaign". */
function midSentence(title) {
  return title.charAt(0).toLowerCase() + title.slice(1);
}

/* ── The markdown's links (SH-095) ────────────────────────────────────────── */

/** The words of a heading react-markdown hands over, however it is split up. */
function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return textOf(node.props?.children);
}

/**
 * A section's anchor (D110): its words without its number, so
 * `/help/gm#invite-your-players` still lands when a section is added above it
 * and the numbers move. "On this page" links to these.
 */
export function sectionId(title) {
  return slug(String(title).replace(/^\s*\d+[.)]\s*/, ""));
}

export const MARKDOWN_COMPONENTS = {
  h2({ children }) {
    return <h2 id={sectionId(textOf(children))}>{children}</h2>;
  },
  a({ href, children }) {
    // An in-app address is a real anchor: the frame hands it to the router
    // (`useChromeLinks`), so it can still be opened in a new tab or copied.
    if (href?.startsWith("/")) return <a href={href}>{children}</a>;
    return (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    );
  },
};

/* ── The guides, along the top ────────────────────────────────────────────── */

/**
 * Every guide, as a strip over the card (D110): the owner asked for "a
 * navigation section along the top that somebody could click on to jump to
 * what they need". On every Help page, the index included, with the one being
 * read marked as the current page. Real links, which the frame routes.
 */
export function GuideStrip({ current }) {
  return (
    <nav className="pubhelp__strip" aria-label="Guides">
      <ul>
        <li>
          <a href="/help" aria-current={current ? undefined : "page"}>
            All guides
          </a>
        </li>
        {ORDER.map((key) => (
          <li key={key}>
            <a href={`/help/${key}`} aria-current={current === key ? "page" : undefined}>
              {GUIDES[key].title}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function Index({ unknown }) {
  return (
    <>
      <span className="label">{HELP}</span>
      <h1>{HELP}</h1>
      <p className="pub__lead">
        {unknown
          ? "There is no guide by that name. These are the 3 guides."
          : "3 guides. You can read them before you have an account."}
      </p>
      <ul className="glist">
        {ORDER.map((key) => (
          <li key={key}>
            <a href={`/help/${key}`}>
              <b>{GUIDES[key].title}</b>
              <span>
                {unknown
                  ? GUIDES[key].blurb
                  : `${GUIDES[key].sections.slice(0, 4).join(" · ")} …`}
              </span>
            </a>
          </li>
        ))}
      </ul>
      <p className="pub__small">
        Running a server? The administrator&rsquo;s guide is not in here: it lives in{" "}
        <a href={PROJECT_WIKI_URL} target="_blank" rel="noopener noreferrer">
          the project&rsquo;s wiki
        </a>
        , with the rest of the documentation.
      </p>
    </>
  );
}

export default function HelpPage() {
  const { guide: name } = useParams();
  const entry = GUIDES[name];
  // The guide's own title, next to the index it sits under — mirrors how a
  // Settings section reads ("Settings · Invites & joining"): the grouping
  // word first, the specific one second, both before the campaign or, here,
  // there is none, so straight to the brand.
  useDocumentTitle(entry ? pageTitle(HELP, entry.title) : pageTitle(HELP));

  if (!entry) {
    return (
      <PublicPage head={HELP} className="pubhelp" strip={<GuideStrip current={null} />}>
        <Index unknown={Boolean(name)} />
      </PublicPage>
    );
  }

  const other = GUIDES[OTHER[name]];
  return (
    <PublicPage head={HELP} className="pubhelp" strip={<GuideStrip current={name} />} onThisPage>
      <span className="label">{HELP}</span>
      <div className="pubhelp__guide">
        <ReactMarkdown components={MARKDOWN_COMPONENTS}>{entry.body}</ReactMarkdown>
      </div>
      <p className="pub__small">
        Next: <a href={`/help/${OTHER[name]}`}>{midSentence(other.title)}</a>.
      </p>
    </PublicPage>
  );
}
