/**
 * Privacy, and who runs this server — `/privacy` (PUB-12; D63, `IS-387`,
 * `IS-388`).
 *
 * Quest Board records people. That is the point of it, which is why this page
 * is not boilerplate and is not optional: every server starts from the same
 * text, because every server does the same things with the same data, and the
 * two places they differ are both read from the server rather than written
 * here.
 *
 * **The retention lines are the server's settings, not prose** (`IS-387`).
 * That is the entire reason this page has an endpoint behind it. A privacy
 * policy typed by hand describes the settings on the day it was typed; the
 * first time an administrator changes Recording & retention it becomes a
 * statement about a server that no longer exists, and it is a statement about
 * audio of real people. So each mode gets its own sentence and the sentence
 * says what that mode actually does — a server keeping recordings for thirty
 * days must not read as one that bins them after processing (`audioLine`,
 * `transcriptLine`).
 *
 * **The administrator's own words go above the standard text**, in their voice
 * and marked as theirs, when About this server has any (lane 7, ADMIN-15).
 * They add; they never replace, because nothing an operator writes can change
 * what the software does and the standard text is what the software does.
 *
 * **Recording is standing consent by joining a campaign** (repo `CLAUDE.md`).
 * The page says so, in the sentence about recordings, and adds no gate — there
 * is no per-session opt-in in Quest Board and inventing a control here would
 * promise one.
 *
 * Unlike the licences page, a server that cannot answer leaves a hole here:
 * "for how long" without the server's settings is not a shorter answer, it is
 * no answer, and guessing a default would be the exact lie `IS-387` exists to
 * prevent. So that one section says it could not be read and offers the run
 * again; the rest of the page, which is true of every server, still reads.
 */

import { Banner, Busy, Button, useAsync } from "../ui/index.js";
import { PublicPage } from "../shell/PublicPage.jsx";
import { fetchPublicPolicies } from "../api/policies.js";
import { PRIVACY } from "../vocabulary.js";

/* ── For how long (`IS-387`) ──────────────────────────────────────────────── */

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * What this server does with the audio, in one clause.
 *
 * `trash_after_processing` is the drawing's line. The other two needed writing,
 * and both had to say something a reader can act on rather than name the
 * setting: how long, and what happens at the end of it. "Binned" is the right
 * word for all three, and is accurate — audio reaches deletion through the
 * trash and its grace in every mode (#427), so a window elapsing is never
 * itself the destructive step.
 *
 * A mode this build has not heard of returns null rather than a guess. A
 * newer backend is the likely reason, and no line at all is better than a
 * wrong one on this page.
 */
export function audioLine(retention) {
  switch (retention?.audio_mode) {
    case "trash_after_processing":
      return "binned once the session’s summary is approved.";
    case "retain_days": {
      const days = Number(retention.audio_days);
      return Number.isFinite(days) && days > 0
        ? `kept for ${plural(days, "day")} after the session is transcribed, then binned.`
        : null;
    }
    case "retain_indefinitely":
      return "kept until somebody removes them. Nothing bins them on a timer.";
    default:
      return null;
  }
}

/**
 * And with the words.
 *
 * `retain_months` clears the transcript and the segments it was stored as, and
 * leaves the summary and anything the wiki took from it — which is the part a
 * reader would otherwise assume goes too, so the clause says it.
 */
export function transcriptLine(retention) {
  switch (retention?.transcript_mode) {
    case "retain_indefinitely":
      return "kept while the campaign exists.";
    case "retain_months": {
      const months = Number(retention.transcript_months);
      return Number.isFinite(months) && months > 0
        ? `kept for ${plural(months, "month")}, then removed; the summary made from them stays.`
        : null;
    }
    default:
      return null;
  }
}

function HowLong({ policies }) {
  if (policies.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="This server’s settings would not load"
        actions={
          <Button size="sm" onClick={policies.retry}>
            Try again
          </Button>
        }
      >
        These two lines are read from the settings rather than typed, so rather than guess
        at them the page says nothing. Ask whoever runs this server.
      </Banner>
    );
  }
  if (policies.status !== "done") {
    return <Busy>Reading this server’s settings…</Busy>;
  }

  const lines = [];
  const audio = audioLine(policies.result?.retention);
  const transcripts = transcriptLine(policies.result?.retention);
  if (audio) lines.push(["Recordings", audio]);
  if (transcripts) lines.push(["Transcripts", transcripts]);

  // A mode neither sentence knows — a backend newer than this build. Saying so
  // is the only honest answer; a default printed as though it were the setting
  // is the failure `IS-387` is about.
  if (lines.length === 0) {
    return (
      <p className="pub__small">
        This server is set to something this page does not know how to describe. Ask whoever
        runs it.
      </p>
    );
  }

  return (
    <>
      <p>These follow this server’s settings, so they are always current:</p>
      <ul>
        {lines.map(([what, how]) => (
          <li key={what}>
            <b>{what}</b> — {how}
          </li>
        ))}
      </ul>
      {/* **This paragraph is temporary, and the drawing's is the one that
          belongs here.** It says "A GM can keep less than this. Nobody can
          keep more." — which is the intended guarantee and is not true of the
          code today: a campaign's retention override is bounded below by
          `max(1, …)` and not at all above, so `get_effective_retention` lets a
          GM set a *longer* window than the instance as easily as a shorter
          one. The instance setting is a default in name and nothing in
          practice.

          That gap is already decided rather than merely known. **D24**
          (`docs/design/redesign-surfaces/CATALOGUE.md`, the D24 row) makes
          instance retention **two** numbers — a default every campaign starts
          from, and an absolute cap no campaign may pass — with a campaign free
          anywhere between them: `IS-311` on ADMIN-5/ADMIN-6, build lane 9
          (#735), and `IS-312` on CAMP-13, build lane 3 (#729).

          Until both land, printing the guarantee would put a promise this
          server does not enforce on the one page whose whole purpose is not to
          drift from what the server does — and on the page about audio of real
          people, which is the worst place in the product to be reassuring and
          wrong. So this says what is true instead. **When the cap exists, put
          the drawing's sentence back**; nothing else on this page changes with
          it. */}
      <p className="pub__small">
        A campaign’s GM can set a different span for their own campaign. This is what this
        server does otherwise.
      </p>
    </>
  );
}

/* ── Who runs this server (`IS-388`) ──────────────────────────────────────── */

function WhoRuns({ policies }) {
  // "Nobody has said" and "we could not ask" are different facts, and only one
  // of them is about the administrator. Found by looking at the built page
  // with the endpoint down: the section under a banner saying the settings
  // would not load went on to state, as a fact, that no contact was set.
  if (policies.status === "failed") {
    return <p className="faint">Not known just now: this server’s settings would not load.</p>;
  }
  if (policies.status !== "done") return null;

  const site = policies.result;
  const reach = site?.contact_email
    ? { href: `mailto:${site.contact_email}`, label: site.contact_email }
    : site?.contact_url
      ? { href: site.contact_url, label: site.contact_url }
      : null;

  if (!site?.operator_name && !reach) {
    return (
      <p className="faint">Not said yet: this server’s administrator has not set a contact.</p>
    );
  }
  return (
    <p>
      {site.operator_name}
      {site.operator_name && reach ? " · " : null}
      {reach && <a href={reach.href}>{reach.label}</a>}
    </p>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Privacy() {
  const policies = useAsync(fetchPublicPolicies, { immediate: true });
  const site = policies.status === "done" ? policies.result : null;

  return (
    <PublicPage>
      <span className="label">{PRIVACY}</span>
      <h1>What this server keeps, and who can see it</h1>
      <p className="pub__lead">
        Quest Board records people. That is the point of it, so this page says exactly what
        is kept on this server, for how long, and who can see it.
      </p>

      {site?.privacy_words && (
        <blockquote>
          {site.privacy_words}
          {site.operator_name ? ` — ${site.operator_name}` : ""}
        </blockquote>
      )}

      <h2>What is kept</h2>
      <ul>
        <li>
          <b>Your account</b>: the name and email your sign-in provider gives us, and which
          campaigns you are in.
        </li>
        <li>
          <b>Recordings</b>: the audio of everyone at the table, one track per person, while
          the GM is recording. Joining a campaign is agreeing to that, and the bot says in
          the channel when it starts.
        </li>
        <li>
          <b>Transcripts and summaries</b>: the words, and what was made from them.
        </li>
        <li>
          <b>What you write</b>: the wiki, your notes, your messages.
        </li>
      </ul>

      <h2>For how long</h2>
      <HowLong policies={policies} />

      <h2>Who can see it</h2>
      <ul>
        <li>The members of a campaign see its summaries, its wiki, and what is shared with them.</li>
        <li>The GM sees the full transcript.</li>
        <li>
          The people who run this server see accounts and settings, and nothing inside a
          campaign they are not in.
        </li>
      </ul>

      <h2>Having it removed</h2>
      <p>
        Delete your account from your profile and everything of yours goes with it. To have a
        recording removed, ask your GM, or write to whoever runs this server.
      </p>

      <h2>Who runs this server</h2>
      {/* Nothing under the heading until the server has answered: a page that
          says nobody has set a contact, and then names one, has told a reader
          something untrue about the thing they came to check. */}
      <WhoRuns policies={policies} />
    </PublicPage>
  );
}
