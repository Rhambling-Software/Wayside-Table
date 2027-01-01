/**
 * Privacy, and who runs this server — `/privacy` (PUB-12; D63, `IS-387`,
 * `IS-388`).
 *
 * Wayside Table records people. That is the point of it, which is why this page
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
 * The same rule decides whether the drawing's *"A GM can keep less than this.
 * Nobody can keep more."* appears: it is a guarantee about the instance cap
 * (D24, `IS-311`), so it is printed on a server whose cap is its default and
 * not on one that has left room above it — `capIsTheDefault`.
 *
 * **The administrator's own words go above the standard text**, in their voice
 * and marked as theirs, when About this server has any (lane 7, ADMIN-15).
 * They add; they never replace, because nothing an operator writes can change
 * what the software does and the standard text is what the software does.
 *
 * **Recording is standing consent by joining a campaign** (repo `CLAUDE.md`).
 * The page says so, in the sentence about recordings, and adds no gate — there
 * is no per-session opt-in in Wayside Table and inventing a control here would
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
import { useDocumentTitle } from "../hooks/useDocumentTitle.js";
import { PRIVACY, pageTitle } from "../vocabulary.js";

/* ── For how long (`IS-387`) ──────────────────────────────────────────────── */

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * What this server does with the audio, in one clause.
 *
 * `trash_after_approval` is the drawing's line, and is finally true of the
 * server as well as the page (#834): the audio is binned when the GM approves
 * the summary, not the moment it is transcribed. The other two needed
 * writing, and both had to say something a reader can act on rather than name
 * the setting: how long, and what happens at the end of it. "Binned" is the
 * right word for all three, and is accurate — audio reaches deletion through
 * the trash and its grace in every mode (#427), so a window elapsing is never
 * itself the destructive step.
 *
 * A mode this build has not heard of returns null rather than a guess. A
 * newer backend is the likely reason, and no line at all is better than a
 * wrong one on this page.
 */
export function audioLine(retention) {
  switch (retention?.audio_mode) {
    case "trash_after_approval": {
      const most = Number(retention.max_audio_days);
      // The instance's limit reaches a recording nobody approves too (D414).
      return retention.max_audio_mode === "retain_days" && Number.isFinite(most) && most > 0
        ? `moved to the trash once the session’s summary is approved, or ${plural(most, "day")} after the session is transcribed if nobody approves it.`
        : "moved to the trash once the session’s summary is approved.";
    }
    case "retain_days": {
      const days = Number(retention.audio_days);
      return Number.isFinite(days) && days > 0
        ? `kept for ${plural(days, "day")} after the session is transcribed, then moved to the trash.`
        : null;
    }
    case "retain_indefinitely":
      return "kept until somebody removes them. Wayside Table doesn’t remove them on a timer.";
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

/**
 * Is this server's cap the same span as its default? (D24, `IS-311`.)
 *
 * The drawing's line under the two retention sentences is *"A GM can keep less
 * than this. Nobody can keep more."* — and "this" is the two lines above it,
 * which are the server's **default**. The cap landed with `IS-311`, so nobody
 * can keep more than *the cap*; they can still keep more than the default
 * whenever an administrator has left room between the two, and on an instance
 * that has never set a cap they can keep audio for good however short the
 * default is. So the sentence is printed where it is true and not where it is
 * not, which is the same rule the two sentences above it follow (`IS-387`):
 * this page states what this server does, and a guarantee it does not enforce
 * would be the worst sentence on it.
 *
 * Equality, not ordering — the server owns the ordering (one comparator per
 * side in `settings_service`), and a second copy of it here is exactly the
 * drift that would make the page and the sweep disagree.
 */
export function capIsTheDefault(retention) {
  if (!retention) return false;
  const audio =
    retention.max_audio_mode === retention.audio_mode &&
    (retention.audio_mode !== "retain_days" ||
      Number(retention.max_audio_days) === Number(retention.audio_days));
  const transcripts =
    retention.max_transcript_mode === retention.transcript_mode &&
    (retention.transcript_mode !== "retain_months" ||
      Number(retention.max_transcript_months) === Number(retention.transcript_months));
  return audio && transcripts;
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
        Loading of server retention settings failed. Ask the server administrator.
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
        This server is set to something this page cannot describe. Ask whoever runs it.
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
      {/* The drawing's sentence, printed where it is true. `IS-311` gave the
          instance an absolute cap and `get_effective_retention` now narrows
          every campaign to it, so on a server whose cap is its default nobody
          can keep more — see `capIsTheDefault`. Where an administrator has
          left room above the default, the honest line is the second one: a GM
          can set a different span, and the ceiling is named on their own
          settings form (CAMP-13, `IS-312`) rather than promised here. */}
      {capIsTheDefault(policies.result?.retention) ? (
        <p className="pub__small">A GM can keep less than this. Nobody can keep more.</p>
      ) : (
        <p className="pub__small">
          A campaign’s GM can set a different span for their own campaign. This is what this
          server does otherwise.
        </p>
      )}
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
  useDocumentTitle(pageTitle(PRIVACY));

  return (
    <PublicPage onThisPage>
      <span className="label">{PRIVACY}</span>
      <h1>What this server keeps, and who can see it</h1>
      <p className="pub__lead">
        Wayside Table records people, so this page says exactly what this server keeps, for how
        long, and who can see it.
      </p>

      {site?.privacy_words && (
        <blockquote>
          {site.privacy_words}
          {site.operator_name ? ` — ${site.operator_name}` : ""}
        </blockquote>
      )}

      {site?.privacy_url && (
        <p>
          This server also has <a href={site.privacy_url} rel="external">its own privacy policy</a>.
        </p>
      )}

      <h2>What is kept</h2>
      <ul>
        <li>
          <b>Your account</b>: the name and email that you or your sign-in provider gave, your
          pronouns if you choose to add them, the names of your passkeys, and which campaigns
          you are in. Your
          email is shown to the GMs and the owner of the campaigns you are in and to this
          server&apos;s administrators; other players do not see it.
        </li>
        <li>
          <b>Recordings</b>: the audio of everyone at the table, one track per person, while
          the GM is recording. When you join a campaign, you agree that its GMs can
          record you during its sessions. When the bot starts recording, it says so in Discord.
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
        {/* #1181, Q181: an administrator sees the list of a campaign's stored
            files and not the files; looking inside one is a recorded act. */}
        <li>
          They can also see the list of the files a campaign has stored: how big each is,
          who added it and where it came from. Opening or previewing one of those files is
          a separate step, and it is written to the audit log.
        </li>
        {/* What goes to a model (#999). Stated because it is true of every
            server and because the service may not be this server: an
            administrator, or a GM for their own campaign, can point Wayside
            Table at a company's. Pronouns are named on their own — they are
            the one thing here a member typed about themselves, and they are
            sent only for people who set some. */}
        <li>
          The transcription and writing services this server is set up to use are sent the
          recordings and transcripts to work from. The writing service is also told the names
          in a campaign, and the pronouns that its members have added for themselves and
          their characters, so that what it writes refers to people correctly. Those services
          may be run by another company; whoever runs this server can tell you which.
        </li>
      </ul>

      <h2>Having it removed</h2>
      <p>
        You can delete your account from your profile. What you said in recorded sessions stays
        in those campaigns, so first ask each GM to erase your recordings, or write to whoever
        runs this server.
      </p>

      <h2>Who runs this server</h2>
      {/* Nothing under the heading until the server has answered: a page that
          says nobody has set a contact, and then names one, has told a reader
          something untrue about the thing they came to check. */}
      <WhoRuns policies={policies} />
    </PublicPage>
  );
}
