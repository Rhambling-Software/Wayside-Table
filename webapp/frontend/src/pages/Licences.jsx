/**
 * Licences and notices — `/licences` (PUB-6; `IS-186`, `IS-391`, `API-016`,
 * `IS-388`).
 *
 * Proposed by #553 and never built: the page every content pack's licence line
 * points at. Lane 1c first drew it as a list of every pack this server had
 * loaded, and **D64 reversed that**, which is the whole shape of this page and
 * the reason it is three short sections rather than a table. What a table
 * plays with is its own business and can give a campaign away — a server
 * listing one publisher's bestiary and nothing else has told a stranger what
 * the group is running. So this page lists **nothing** that is loaded here.
 *
 * The attribution a licence actually requires is not skipped; it appears where
 * the content is read, to the members who read it (`IS-392`) — lane 6d's rules
 * chapter and lane 2b's Content packs. This page is the other half of that: the
 * public one, which says what Wayside Table is and is not, and where to write.
 *
 * The owner's second look asked for it to sound simple rather than defensive,
 * and the wording is the drawing's, unchanged: Wayside Table does not package
 * game rules; the people running each game add content they are licensed to
 * use; a rightsholder who finds something of theirs here can ask for it to be
 * removed.
 *
 * **The address, and what happens when there is not one** (`IS-388`). An
 * operator publishes a notice contact in Admin (`API-016`); when they have
 * not, the page falls back to whoever runs the server, which every server
 * already knows. It never leaves a sentence with a hole in it and it never
 * prints an empty link: the clauses it cannot fill are the clauses it does not
 * write, exactly as the front door does with the same fields.
 *
 * A server that cannot answer at all still leaves this page whole — *write to
 * whoever runs this server* is the true and complete instruction without a
 * single field — so a failed read is not an error to show. The privacy page
 * makes the opposite choice about its retention lines, for the opposite
 * reason: there, the server's answer **is** the content.
 */

import { Busy, useAsync } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { PROJECT_URL } from "../shell/publicLinks.js";
import { fetchPublicPolicies } from "../api/policies.js";
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { LICENCES_AND_NOTICES, pageTitle } from "../vocabulary.js";

/* ── Where to write ───────────────────────────────────────────────────────── */

/**
 * The address a notice goes to, and whether it is the published one.
 *
 * An operator's notice contact can be an email, a URL, a postal address, or
 * some combination — `API-016` validates none of it, because Wayside Table does
 * not send mail there and does not decide what arriving mail means. So this
 * takes them in the order a reader can act on them and stops at the first.
 *
 * `published: false` is `IS-388`: nobody has set one, and the page says "write
 * to whoever runs this server" instead — which is a real answer, not a
 * fallback that hides a missing feature.
 */
export function noticeWay(policies) {
  const contact = policies?.notice_contact;
  if (contact?.email) {
    return { published: true, link: { href: `mailto:${contact.email}`, label: contact.email } };
  }
  if (contact?.url) {
    return { published: true, link: { href: contact.url, label: contact.url } };
  }
  if (contact?.postal_address) {
    return { published: true, postal: contact.postal_address };
  }
  const email = policies?.contact_email;
  const url = policies?.contact_url;
  return {
    published: false,
    operator: policies?.operator_name || null,
    link: email
      ? { href: `mailto:${email}`, label: email }
      : url
        ? { href: url, label: url }
        : null,
  };
}

/** "notices@…", or "whoever runs this server, Dana, at dana@…". */
function Where({ way }) {
  if (way.published) {
    return way.link ? <a href={way.link.href}>{way.link.label}</a> : <>{way.postal}</>;
  }
  return (
    <>
      whoever runs this server
      {way.operator ? <>, {way.operator}</> : null}
      {way.link ? (
        <>
          , at <a href={way.link.href}>{way.link.label}</a>
        </>
      ) : null}
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Licences() {
  const policies = useAsync(fetchPublicPolicies, { immediate: true });
  const settled = policies.status === "done" || policies.status === "failed";
  const way = noticeWay(policies.status === "done" ? policies.result : null);
  useDocumentTitle(pageTitle(LICENCES_AND_NOTICES));

  return (
    <PublicPage onThisPage>
      <span className="label">{LICENCES_AND_NOTICES}</span>
      <h1>Licenses and notices</h1>
      <p className="pub__lead">
        Wayside Table does not come with game rules. The people running each game add the
        content they are licensed to use, and the notice each license asks for is shown to
        the players who use it.
      </p>

      <h2>If something here is yours</h2>
      {settled ? (
        <p>
          If you hold the rights to something and believe it is being used here without a
          proper license, ask for it to be removed: write to <Where way={way} />, saying what
          it is and where you saw it. An administrator will take it down and let you know.
        </p>
      ) : (
        <Busy>Looking up where notices go…</Busy>
      )}
      {/* The operator's own words about what a notice should contain, when
          they have written any. Not in the drawing, because the drawing has
          no server behind it; dropping a field whose entire purpose is to be
          read here would be the page failing at its one job. */}
      {way.published && policies.result?.notice_contact?.instructions && (
        <p className="pub__small">{policies.result.notice_contact.instructions}</p>
      )}

      <h2>Wayside Table itself</h2>
      <p>
        Free software, from <a href={PROJECT_URL}>the project</a>, under its own license.
      </p>
    </PublicPage>
  );
}
