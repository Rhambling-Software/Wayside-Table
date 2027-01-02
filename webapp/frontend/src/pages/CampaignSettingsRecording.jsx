/**
 * Settings → Recording, retention & AI (CAMP-13): what the bot records, what
 * gets made from it afterwards, and how long any of it is kept.
 *
 * The largest section, and really **three unrelated
 * things**. They are three headings, in the order a GM thinks about them: what
 * comes out of a session, how long it lasts, and — only if you care — what
 * made it. The third is operator-grade (endpoints, keys, context windows) in
 * the same document as "email everyone a recap", so it is drawn inside its own
 * panel, with its own foot, so the eye can skip it whole.
 *
 * Before all three, since lane 5 (D123, IS-440): **how early recording can
 * start** — the one setting about the evening itself rather than after it.
 *
 * ## The retention cap (D24, `IS-311`, `IS-312`, `CA-073`)
 *
 * Instance retention is **two** numbers: a default every campaign starts from,
 * and an absolute cap no campaign may pass. This is where a GM meets both, and
 * the form names both so they can see the room they have *before* they use it.
 *
 * Three things follow, and each is easy to get wrong:
 *
 * 1. **An absent cap means no cap.** Every instance that has never set one
 *    reads as `retain_indefinitely` on both sides, and nothing here may change
 *    what such an instance does. "Keep it" / "Keep them" is therefore offered
 *    *only* where that side's cap is `retain_indefinitely` — an instance that
 *    has set a cap must not offer keeping something for good as though it
 *    would work.
 * 2. **Retention is a (mode, quantity) pair, not a number.** A campaign keeps
 *    audio longer by changing the *mode* as readily as the figure. So "is this
 *    one at the cap" is an equality of pairs, not of numbers — the same shape
 *    `Privacy.jsx`'s `capIsTheDefault` uses, and for the same reason: the
 *    server owns the ordering, and a second copy of it drifts.
 * 3. **The server refuses; this page does not clamp.** `PATCH /api/campaigns`
 *    rejects an over-cap override with a sentence naming the cap, and that
 *    sentence is what a GM reads here. Silently rewriting what somebody typed
 *    about how long their players' voices are kept is the one thing D24 says
 *    not to do. (The service clamps on *read*, which is a different thing and
 *    is deliberate: the GM's stated preference is kept for the day the cap is
 *    raised.)
 *
 * **What this page has to ask the instance for.** `CampaignResponse` carries
 * `retention_caps` — the cap — and not the instance *default*, which the
 * drawing names in every state ("Using this instance's: 30 days"). The default
 * is on `GET /public/policies`, where the privacy page already reads it
 * (`IS-387`), so it is read from there rather than growing the campaign
 * payload in a UI-only PR. If that read fails the hints name the cap alone
 * rather than guessing.
 *
 * ## Shortening a window asks first (`IS-313`, D12, #680)
 *
 * Shortening one used to destroy data silently. Both sides now go the same
 * way (#680): to a bin on the next nightly sweep, where they wait out the
 * instance's grace — a week unless an administrator made it longer; the
 * preview says how long — with a warning three days out, and a transcript can
 * be restored from its session's Review tab until then. The confirmation
 * still leads with transcripts when both are involved, and keeps the offer to
 * take a copy first: where the audio has already gone, the transcript is the
 * only record of what was said. It is D12's ordinary tier (D268, #1010): with
 * a bin behind both sides the change can be undone, so nothing here is red.
 *
 * **The count is the sweep's own (#778).** `GET …/retention-preview` runs the
 * nightly sweep's selection — `retention.select_retention_catch`, the function
 * `enforce_retention` itself calls — against the pair the GM has typed and not
 * saved, and answers with the sessions that would actually lose audio and the
 * sessions that would actually lose a transcript. So "Three sessions have
 * audio older than that" is exact, and so is "nothing goes": a session whose
 * audio is already in the bin, or whose transcript is already gone, is not
 * counted, and neither is one the window does not reach. (Before this, the
 * page could only count sessions *old enough* and hedge what they held.)
 *
 * It is asked while the GM types, debounced like the app bar's search, which
 * is also how an over-cap pair is refused *before* anyone saves: the preview
 * answers with the PATCH's own 400 and sentence. A side the GM has not changed
 * is not asked about — whatever it catches, tonight's sweep takes anyway.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  Modal,
  Panel,
  Section,
  SectionBoundary,
  Segmented,
  Select,
  Textarea,
  Toggle,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import AiSwitch from "../components/AiSwitch.jsx";
import TestTheBot from "./recording-test/TestTheBot.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { changedFields, landSave } from "../utils/landSave.js";
import { plainError, whyNot } from "../utils/plainError.js";
import { MAX_RETENTION_DAYS, MAX_RETENTION_MONTHS } from "../utils/retentionLimits.js";
import { readNumber } from "../utils/readNumber.js";
import {
  clearCampaignAiSettings,
  exportCampaign,
  fetchAiFeatures,
  fetchCampaignAiSettings,
  fetchTranscriptionLanguages,
  previewRetention,
  saveCampaignAiSettings,
  testCampaignAsr,
  testCampaignLlm,
  updateCampaign,
} from "../api/campaigns.js";
import { fetchPublicPolicies } from "../api/policies.js";

const SECTION = settingsSection("recording");
const LEAD =
  "What the bot records, what gets made from it afterward, and how long any of it is kept.";
/** While AI features are off (#1857), what is left of the page. */
const LEAD_OFF = "Whether this campaign uses AI, and what happens after a session.";

const DAY_MS = 86_400_000;
/** The app bar's `SEARCH_DEBOUNCE` (`shell/AppFrame.jsx`), for the same reason:
 *  one request once the typing stops, not one per keystroke. */
const PREVIEW_DEBOUNCE = 250;

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

const say = String;
/** "Three sessions", "One session". */
const sessionsWord = (n) => `${say(n)} session${n === 1 ? "" : "s"}`;
/** "Three sessions’", "One session’s" — the possessive the drawing uses. */
const sessionsOf = (n) => `${say(n)} ${n === 1 ? "session’s" : "sessions’"}`;

/** How many sessions a confirmation names before it says "and N more". */
const NAMED = 6;

function nameOf(session) {
  if (session.title) return session.title;
  const when = session.date
    ? new Date(session.date).toLocaleDateString(undefined, {
        day: "numeric",
        month: "short",
        year: "numeric",
      })
    : null;
  return when ? `the untitled session of ${when}` : "an untitled session";
}

/** "A, B and C" — or the first few and "and 7 more", so a long list stays a sentence. */
export function namesOf(sessions) {
  const names = sessions.map(nameOf);
  if (names.length <= 1) return names.join("");
  if (names.length > NAMED) {
    return `${names.slice(0, NAMED - 1).join(", ")} and ${names.length - (NAMED - 1)} more`;
  }
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/**
 * The four retention fields exactly as the page would PATCH them — one
 * function, so the preview is always asked about the value that would be
 * saved and never a near relation of it.
 */
export function retentionProposal(form) {
  return {
    audio_mode: form.audioMode || null,
    audio_days:
      form.audioMode === "retain_days" && form.audioDays ? Number(form.audioDays) : null,
    transcript_mode: form.transcriptMode || null,
    transcript_months:
      form.transcriptMode === "retain_months" && form.transcriptMonths
        ? Number(form.transcriptMonths)
        : null,
  };
}

/**
 * What is wrong with a number somebody typed for how long to keep things, or
 * null (#1587). The server refuses the same numbers. A side nobody changed is
 * left out: it isn't sent, so it can't hold up saving the rest of the page.
 */
export function retentionNumberError(proposal, { audioChanged, transcriptChanged }) {
  const wrong = (value, max) =>
    value === null ? null : (readNumber(value, { min: 1, max }).error ?? null);
  const days = audioChanged ? wrong(proposal.audio_days, MAX_RETENTION_DAYS) : null;
  if (days) return `Days to keep recordings: ${days}`;
  const months = transcriptChanged ? wrong(proposal.transcript_months, MAX_RETENTION_MONTHS) : null;
  return months ? `Months to keep transcripts: ${months}` : null;
}

/* ── Retention, as a (mode, quantity) pair ────────────────────────────────── */

/** How long this pair keeps audio, as a phrase following "keeps recordings". */
export function describeAudio(mode, days) {
  if (mode === "trash_after_approval") return "only until a GM approves the summary";
  if (mode === "retain_days") return plural(Number(days), "day");
  return "forever";
}

/** The same for the words, following "keeps transcripts". */
export function describeTranscripts(mode, months) {
  if (mode === "retain_months") return plural(Number(months), "month");
  return "forever";
}

/**
 * The cap, as the amount in "180 days is as long as it allows".
 *
 * A cap whose mode carries no number has no amount to name, so it gets its own
 * sentence rather than being forced through this one — "up to only until the
 * summary is approved" is the shape that falls out of pretending otherwise.
 */
function capAmount(mode, quantity) {
  if (mode === "retain_days") return plural(Number(quantity), "day");
  if (mode === "retain_months") return plural(Number(quantity), "month");
  return null;
}

/**
 * The instant a retention pair stops keeping things, in epoch ms — **earlier
 * is longer**, and `null` means nothing is ever swept.
 *
 * This is the app's whole model of "which of two settings keeps it longer",
 * and it is derived from the thing the ordering is *about* rather than
 * restated as a rank table: binning on approval (#834) is treated as "now" —
 * a campaign with nothing approved yet has nothing this cutoff would catch,
 * which is the case the one caller here actually asks about — a window of N
 * days catches everything older than that, and keeping it for good catches
 * nothing. That reproduces
 * `settings_service.compare_audio_retention`'s order by construction, where a
 * second copy of the rank table would reproduce it only until one of the two
 * was edited — and the copy that matters is the one the nightly sweep reads.
 *
 * Nothing here deletes anything, and nothing here counts: *what* a change
 * would take is the server's answer (#778). This only says whether a change
 * is a shortening, which is what "nothing goes" is said about.
 */
export function audioCutoff(mode, days, now) {
  if (mode === "retain_indefinitely") return null;
  if (mode === "trash_after_approval") return now;
  const n = Number(days);
  return Number.isFinite(n) && n > 0 ? now - n * DAY_MS : null;
}

/** The same for transcripts, which have one mode fewer. */
export function transcriptCutoff(mode, months, now) {
  if (mode !== "retain_months") return null;
  const n = Number(months);
  if (!Number.isFinite(n) || n <= 0) return null;
  const at = new Date(now);
  at.setMonth(at.getMonth() - n);
  return at.getTime();
}

/** Did the window get shorter — is there anything the old one kept that the new one does not? */
export function isShorter(before, after) {
  return after !== null && (before === null || after > before);
}

/**
 * Which of `IS-312`'s three states a side is in.
 *
 * "At the cap" is an **equality of pairs**, never a comparison: the server
 * owns the ordering, and this only has to recognise the one value a GM cannot
 * go past. A side with no override at all is "Using the instance's" whatever
 * the instance happens to keep.
 */
export function capState(mode, quantity, capMode, capQuantity) {
  if (!mode) return "default";
  // "Keep forever" is no cap: an instance that keeps things forever has
  // nothing a campaign can be held at (v5.3.0-rc1: "⚠ is as long as it allows").
  if (mode !== capMode || capMode === "retain_indefinitely") return "own";
  if (mode === "retain_days" || mode === "retain_months") {
    return Number(quantity) === Number(capQuantity) ? "cap" : "own";
  }
  return "cap";
}

/** Does this instance cap this side at all? An absent cap reads as no cap. */
const capped = (capMode) => capMode !== "retain_indefinitely";

/**
 * The retention fields a save sends: only the ones the GM changed (#778).
 *
 * A campaign whose stored override sits above a cap set after it was written
 * keeps that preference on purpose (D24), and re-sending it with every toggle
 * used to get the whole save refused. The server now ignores an unchanged
 * field too; this is the belt to its braces, and matches the preview, which
 * only asks about a side that changed. Keyed by the PATCH's own field names.
 */
export function retentionChanges(saved, proposal) {
  const names = {
    audio_mode: "audio_retention_mode",
    audio_days: "audio_retention_days",
    transcript_mode: "transcript_retention_mode",
    transcript_months: "transcript_retention_months",
  };
  const out = {};
  for (const [key, field] of Object.entries(names)) {
    if (proposal[key] !== saved[key]) out[field] = proposal[key];
  }
  return out;
}

/* ── The two retention rows (CA-073, CA-074, IS-311, IS-312) ──────────────── */

function AudioRetention({ form, set, caps, fallback, binDays }) {
  const state = capState(form.audioMode, form.audioDays, caps.audio_mode, caps.audio_days);
  const hasCap = capped(caps.audio_mode);
  const keeping = form.audioMode === "retain_days";

  const options = [
    { value: "", label: "The instance’s" },
    { value: "trash_after_approval", label: "Move it to the trash once approved" },
    { value: "retain_days", label: "Keep for" },
    // CA-073's fourth choice. Only where the instance sets no cap: offering
    // "keep it for good" under a cap would be offering something the server
    // is about to refuse.
    ...(hasCap ? [] : [{ value: "retain_indefinitely", label: "Keep forever" }]),
  ];

  const theirs = fallback ? describeAudio(fallback.audio_mode, fallback.audio_days) : null;
  const room = capAmount(caps.audio_mode, caps.audio_days);
  // Binning on approval waits for a GM, but not past the instance's limit (D414).
  const waits = (form.audioMode || fallback?.audio_mode) === "trash_after_approval";

  /** The cap, said once, in whichever of its two shapes it has. */
  const ceiling = !hasCap ? null : room ? (
    <>
      A campaign may keep its own for up to <b>{room}</b>.
    </>
  ) : (
    <>A campaign here must move recordings to the trash once their summary is approved.</>
  );

  // IS-312's three states, each naming the room the GM has. "At the cap" is
  // the one a build that only thinks in numbers misses, and it is the one
  // state that has to say who can move the ceiling.
  //
  // Every shape omits the "this instance keeps…" clause until the instance's
  // own default has actually been read. A sentence naming a number nobody has
  // answered with yet is the one thing this line must not do, and the cap —
  // which is on the campaign payload and is therefore always known — carries
  // the row on its own in the meantime.
  let hint;
  if (state === "default") {
    hint = (
      <>
        {theirs ? (
          <>
            Using this instance’s: <b>{theirs}</b>.{" "}
          </>
        ) : (
          <>Using this instance’s setting. </>
        )}
        {hasCap ? ceiling : <>It sets no limit on how long a campaign may keep its own.</>}
      </>
    );
  } else if (state === "cap") {
    hint = (
      <>
        <Icon name="warning" />{" "}
        {theirs ? (
          <>
            This instance keeps recordings <b>{theirs}</b>.{" "}
          </>
        ) : null}
        <b>{room ? `${room} is` : "This is"} as long as it allows a campaign</b>. An administrator can raise that.
      </>
    );
  } else {
    hint = (
      <>
        {theirs ? (
          <>
            This instance keeps recordings <b>{theirs}</b>.{" "}
          </>
        ) : null}
        {hasCap ? ceiling : <>It sets no limit on how long a campaign may keep its own.</>}
      </>
    );
  }

  return (
    <div className="ret">
      <div className="ret__h">
        <b>Recordings</b>
        <span className="faint">the audio itself</span>
      </div>
      <div className="ret__pick">
        <Segmented
          label="How long recordings are kept"
          options={options}
          value={form.audioMode}
          onChange={(audioMode) => set({ audioMode })}
        />
        <input
          className="field ret__n"
          type="number"
          min="1"
          max={MAX_RETENTION_DAYS}
          inputMode="numeric"
          aria-label="Days to keep recordings"
          value={form.audioDays}
          disabled={!keeping}
          onChange={(e) => set({ audioDays: e.target.value })}
        />
        <span className="faint">days</span>
      </div>
      <p className="form__hint">
        {hint}{" "}
        {waits && room ? (
          <>
            A recording nobody approves goes to the trash after <b>{room}</b>.{" "}
          </>
        ) : null}
        {form.audioMode === "retain_indefinitely" ? null : (
          <>Wayside Table moves audio to the trash for {binStay(binDays)} first, and tells you 3 days before it deletes it permanently.</>
        )}
      </p>
    </div>
  );
}

function TranscriptRetention({ form, set, caps, fallback }) {
  const state = capState(
    form.transcriptMode,
    form.transcriptMonths,
    caps.transcript_mode,
    caps.transcript_months,
  );
  const hasCap = capped(caps.transcript_mode);
  const keeping = form.transcriptMode === "retain_months";

  const options = [
    { value: "", label: "The instance’s" },
    // The same rule as audio's "Keep it": keeping the words for good is
    // offered only where the instance allows it.
    ...(hasCap ? [] : [{ value: "retain_indefinitely", label: "Keep forever" }]),
    { value: "retain_months", label: "Keep for" },
  ];

  const theirs = fallback
    ? describeTranscripts(fallback.transcript_mode, fallback.transcript_months)
    : null;
  const room = capAmount(caps.transcript_mode, caps.transcript_months);

  return (
    <div className="ret">
      <div className="ret__h">
        <b>Transcripts</b>
        <span className="faint">the words</span>
      </div>
      <div className="ret__pick">
        <Segmented
          label="How long transcripts are kept"
          options={options}
          value={form.transcriptMode}
          onChange={(transcriptMode) => set({ transcriptMode })}
        />
        <input
          className="field ret__n"
          type="number"
          min="1"
          max={MAX_RETENTION_MONTHS}
          inputMode="numeric"
          aria-label="Months to keep transcripts"
          value={form.transcriptMonths}
          disabled={!keeping}
          onChange={(e) => set({ transcriptMonths: e.target.value })}
        />
        <span className="faint">months</span>
      </div>
      <p className="form__hint">
        {state === "cap" && <Icon name="warning" />}
        {state === "cap" && " "}
        {theirs ? (
          <>
            This instance keeps transcripts <b>{theirs}</b>.{" "}
          </>
        ) : null}
        {state === "cap" ? (
          <>
            <b>{room ? `${room} is` : "This is"} as long as it allows a campaign</b>. An administrator can raise
            that.{" "}
          </>
        ) : hasCap ? (
          <>
            A campaign may keep its own for up to <b>{room}</b>.{" "}
          </>
        ) : (
          <>It sets no limit on how long a campaign may keep its own.{" "}</>
        )}
        Wayside Table moves a transcript to the trash first, as it does audio, and tells you 3 days before it deletes it permanently.
      </p>
    </div>
  );
}

/* ── The question a shortening asks (IS-313, D12) ─────────────────────────── */

/** How long the bin keeps something, in words: "a week", or "14 days". */
export function binStay(days) {
  const n = Number(days);
  return Number.isFinite(n) && n > 0 && n !== 7 ? plural(n, "day") : "a week";
}

function ShortenAsk({ ask, campaign, busy, error, onCancel, onConfirm }) {
  const exporting = useAsync(() => exportCampaign(campaign.id, campaign.name));
  if (!ask) return null;
  const { audio, transcripts } = ask;
  const both = audio && transcripts;
  // How long the bin keeps what goes into it: the server's number (#680), the
  // instance's one grace for audio and transcripts alike. "a week" when that
  // is seven days, or when an older server does not say.
  const stay = binStay(ask.binDays);

  // Binning on approval has no window to name, so it is said as what it does
  // rather than as "keep them only until…". Keeping something for good takes
  // nothing, so it never reaches here. A window the page cannot name — the
  // instance's, while its default is still unread — is asked about plainly.
  const binning = audio && audio.mode === "trash_after_approval";
  const days = audio && audio.mode === "retain_days" && Number(audio.days) > 0;
  const months = transcripts && Number(transcripts.quantity) > 0;
  const title = both
    ? "Shorten both?"
    : transcripts
      ? months
        ? `Keep transcripts for ${plural(Number(transcripts.quantity), "month")}?`
        : "Change how long transcripts are kept?"
      : binning
        ? "Move recordings to the trash once they’re approved?"
        : days
          ? `Keep recordings for ${plural(Number(audio.days), "day")}?`
          : "Change how long recordings are kept?";
  // The action says what it does, not "Confirm": the button is the last thing
  // read before the change is saved.
  const confirmLabel = both
    ? "Shorten both"
    : transcripts
      ? months
        ? `Keep for ${plural(Number(transcripts.quantity), "month")}`
        : "Save the change"
      : binning
        ? "Move them to the trash once approved"
        : days
          ? `Keep for ${plural(Number(audio.days), "day")}`
          : "Save the change";
  // "Older than that" only where there is a "that": a window. Binning on
  // success is said as what happens to the audio instead.
  const audioN = audio?.sessions.length ?? 0;
  const trN = transcripts?.sessions.length ?? 0;
  const audioHead = days
    ? `${sessionsWord(audioN)} ${audioN === 1 ? "has" : "have"} audio older than that`
    : `${sessionsOf(audioN)} audio goes to the trash`;

  return (
    <Modal
      open
      onClose={onCancel}
      title={title}
      tier="confirm"
      confirmLabel={confirmLabel}
      confirmVariant="primary"
      busy={busy}
      onConfirm={onConfirm}
    >
      {/* Every count and name here is the server's (#778): the sweep's own
          selection, run on the pair being saved. A session whose audio or
          transcript is already in its bin, or already gone, is not in it. */}
      {both ? (
        <>
          {/* Transcripts lead whenever they are involved: under the default
              posture the audio is often already gone, so the transcript is
              the only record of what was said. */}
          <p>
            <b>
              Transcripts: {sessionsOf(trN).toLowerCase()} {trN === 1 ? "goes" : "go"} to the trash
            </b>
            : {namesOf(transcripts.sessions)}.
          </p>
          <p>
            <b>Recordings: {sessionsOf(audioN).toLowerCase()} audio goes to the trash</b> as well.
          </p>
          <p>
            Both stay in the trash {stay}, and Wayside Table tells you 3 days before it deletes them permanently. Until then nobody can read or search a transcript in the trash, and a GM can restore it from its session’s Review tab.
          </p>
        </>
      ) : transcripts ? (
        <>
          <p>
            <b>
              {sessionsWord(trN)} {trN === 1 ? "has a transcript" : "have transcripts"} older than
              that
            </b>
            : {namesOf(transcripts.sessions)}. {trN === 1 ? "It goes" : "They go"} to the trash the
            next time the nightly clean-up runs.
          </p>
          <p>
            {trN === 1 ? "It stays" : "They stay"} in the trash {stay}, and Wayside Table tells you 3 days
            before it deletes {trN === 1 ? "it" : "them"} permanently. Until then nobody can read or
            search {trN === 1 ? "it" : "them"}, and a GM can restore{" "}
            {trN === 1 ? "it" : "one"} from its session’s Review tab. Wayside Table doesn’t touch
            the summaries.
          </p>
        </>
      ) : (
        <>
          <p>
            <b>{audioHead}</b>: {namesOf(audio.sessions)}.{" "}
            {days ? "It goes to the trash" : "It goes"} the next time the nightly clean-up runs.
          </p>
          <p>
            It stays in the trash {stay}, and Wayside Table tells you 3 days before it deletes it permanently. Wayside Table doesn’t touch the transcripts.
          </p>
        </>
      )}
      {/* D12's "a way to take a copy", offered on the transcripts' side: once
          a transcript is in the bin an export no longer carries it (#680). */}
      {transcripts && (
        <div className="modal__take">
          <div>
            <b>Export the campaign first?</b>
            <span className="form__hint">An export carries every transcript this campaign holds.</span>
          </div>
          <Button size="sm" busy={exporting.busy} onClick={() => exporting.run()}>
            <Icon name="lore" /> Export the campaign
          </Button>
        </div>
      )}
      {exporting.failed && (
        <InlineError onRetry={exporting.retry}>
          Wayside Table couldn’t start the export. Nothing changed.
        </InlineError>
      )}
      {error && <InlineError>{whyNot(error, "save the recording settings")} Nothing changed.</InlineError>}
    </Modal>
  );
}

/* ── The models that do the work (CA-076…CA-091, AD-075, IS-314) ──────────── */

/** Remembers that this browser saw the instance switch off, so the day it
 *  comes back on the panel can say so once (`IS-314`'s third state). Nothing
 *  about the campaign's own values is kept — only that the switch was off. */
const offKey = (campaignId) => `qb:campaignAiOff:${campaignId}`;
const readMark = (campaignId) => {
  try {
    return localStorage.getItem(offKey(campaignId)) === "1";
  } catch {
    return false;
  }
};
const writeMark = (campaignId, on) => {
  try {
    if (on) localStorage.setItem(offKey(campaignId), "1");
    else localStorage.removeItem(offKey(campaignId));
  } catch {
    // Private browsing, or the quota. The note is a courtesy, not a record.
  }
};

const EMPTY_AI = {
  llm_endpoint_url: "",
  llm_api_key: "",
  llm_model: "",
  llm_provider: "",
  llm_context_tokens: "",
  asr_endpoint_url: "",
  asr_api_key: "",
  asr_provider: "",
  asr_model: "",
};

function aiForm(s) {
  return {
    ...EMPTY_AI,
    llm_endpoint_url: s.llm_endpoint_url || "",
    llm_model: s.llm_model || "",
    llm_provider: s.llm_provider || "",
    llm_context_tokens: s.llm_context_tokens == null ? "" : String(s.llm_context_tokens),
    asr_endpoint_url: s.asr_endpoint_url || "",
    asr_provider: s.asr_provider || "",
    asr_model: s.asr_model || "",
  };
}

/**
 * What a probe came back with (`CA-083`, `CA-089`).
 *
 * The gaps are **named**, not counted: "two capability gaps" leaves a GM to
 * guess which half of their evening is broken, and each gap already carries a
 * sentence saying what it costs.
 */
function ProbeVerdict({ status }) {
  if (!status) return null;
  const gaps = status.gaps ?? [];
  if (!status.ok) {
    return (
      <span className="bad qb-set__verdict" role="alert">
        <Icon name="warning" /> {status.error || "The provider didn’t answer."}
      </span>
    );
  }
  const head = (
    <>
      Answered{status.elapsed_ms != null ? ` in ${status.elapsed_ms} ms` : ""}
      {status.provider ? ` · ${status.provider}` : ""}
    </>
  );
  if (gaps.length === 0) {
    return (
      <span className="faint qb-set__verdict">
        <Icon name="good" /> {head} · does everything this campaign asks of it
      </span>
    );
  }
  return (
    <span className="qb-set__verdict qb-set__gaps" role="status">
      <Icon name="warning" /> {head} ·{" "}
      <b>
        {plural(gaps.length, "thing")} this campaign asks for it can’t do
      </b>
      <ul>
        {gaps.map((g) => (
          <li key={g.code ?? g.title}>
            <b>{g.title}</b>
            {g.consequence ? ` ${g.consequence}` : null}
          </li>
        ))}
      </ul>
    </span>
  );
}

function AiPanel({ campaignId, loaded, wasOff }) {
  // What the server last said, which is what a Test probes and what the two
  // pills report. Held here rather than mirrored down from the page, so a save
  // lands in one place and no effect has to copy it.
  const [settings, setSettings] = useState(loaded);
  const [start, setStart] = useState(() => aiForm(loaded));
  const [form, setForm] = useState(start);
  const [keys, setKeys] = useState({ llm: loaded.llm_api_key_set, asr: loaded.asr_api_key_set });
  const [probe, setProbe] = useState({ llm: null, asr: null });
  const [testing, setTesting] = useState(null);
  const [noted, setNoted] = useState(wasOff);

  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(start), [form, start]);
  useLeaveGuard(dirty, SECTION.label);
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));

  const ownLlm = form.llm_endpoint_url.trim() !== "";
  const ownAsr = form.asr_endpoint_url.trim() !== "";
  // A test probes what is **stored**, not what is typed: the route resolves
  // the campaign's saved config. So it is offered on the side that is already
  // the campaign's own, which is also CA-083's fourth state — you cannot test
  // somebody else's key, so while a side is the instance's there is no Test.
  const savedLlm = !settings.llm_using_instance_default;
  const savedAsr = !settings.asr_using_instance_default;

  const land = (updated, sent) => {
    setSettings(updated);
    const next = aiForm(updated);
    setStart(next);
    setForm((now) => landSave(now, sent, next));
    setKeys({ llm: updated.llm_api_key_set, asr: updated.asr_api_key_set });
    // Both probes describe a configuration that is no longer the current one.
    setProbe({ llm: null, asr: null });
  };

  const save = useAsync(async (extra = {}) => {
    const updated = await saveCampaignAiSettings(campaignId, {
      ...form,
      llm_context_tokens: form.llm_context_tokens ? Number(form.llm_context_tokens) : null,
      ...extra,
    });
    land(updated, form);
  });

  // One key and nothing else: the route takes the whole form, so it is sent as
  // it is stored, and what is typed and not saved stays on screen (#1687).
  const removeKey = useAsync(async (side) => {
    const updated = await saveCampaignAiSettings(campaignId, {
      ...start,
      llm_context_tokens: start.llm_context_tokens ? Number(start.llm_context_tokens) : null,
      llm_api_key: "",
      asr_api_key: "",
      [side === "llm" ? "clear_llm_key" : "clear_asr_key"]: true,
    });
    land(updated, start);
    setAsking(null);
  });
  const [asking, setAsking] = useState(null); // "llm", "asr" or "both"

  const clearBoth = useAsync(async () => {
    await clearCampaignAiSettings(campaignId);
    land(await fetchCampaignAiSettings(campaignId), form);
    setAsking(null);
  });

  const test = useAsync(async (side) => {
    setTesting(side);
    setProbe((p) => ({ ...p, [side]: null }));
    try {
      const result = side === "llm" ? await testCampaignLlm(campaignId) : await testCampaignAsr(campaignId);
      setProbe((p) => ({ ...p, [side]: result }));
    } catch (e) {
      setProbe((p) => ({
        ...p,
        [side]: { ok: false, error: whyNot(e, "run the test") },
      }));
    } finally {
      setTesting(null);
    }
  });

  const ask = (what) => {
    removeKey.reset();
    clearBoth.reset();
    setAsking(what);
  };
  const asked = asking === "both" ? clearBoth : removeKey;
  const busy = save.busy || clearBoth.busy || removeKey.busy;
  const failed = save.failed;

  return (
    <Panel className="aipanel">
      <h3>
        <Icon name="record" /> Your own AI providers
      </h3>

      {/* IS-314's third state: what was kept is in use again, said once. */}
      {noted && (
        <Banner
          kind="quiet"
          title="Per-campaign providers are on again"
          actions={
            <Button
              size="sm"
              onClick={() => {
                writeMark(campaignId, false);
                setNoted(false);
              }}
            >
              Hide this note
            </Button>
          }
        >
          What this campaign had set is back in use, as you left it.
        </Banner>
      )}

      <p className="muted qb-set__say">
        Leave these alone and this campaign uses the instance’s models. Fill them in and it uses yours, and the bill is yours too. The 2 halves are separate: you can use your own summarizer with the instance’s transcriber.
      </p>

      {/* One form, two halves. They are saved together because the endpoint
          takes both in one PUT, and a half-saved pair of providers is not a
          state the model has. */}
      <Form onSubmit={() => save.run()}>
      <div className="aisec">
        <div className="spread">
          <h4>Summaries, recaps and wiki drafts</h4>
          {/* CA-077, and it is per side: one combined "using defaults" line
              would be false about half of an ordinary configuration. */}
          <Chip kind={ownLlm ? "on" : "default"}>
            {ownLlm ? "This campaign’s own" : "The instance’s"}
          </Chip>
        </div>
        <div className="qb-set__aiform">
          <Field
            label="Where the summarizer runs"
            type="url"
            value={form.llm_endpoint_url}
            placeholder="Using the instance’s"
            onChange={(e) => set({ llm_endpoint_url: e.target.value })}
            hint={ownLlm ? "Clear it to go back to the instance’s." : "Fill it in to use your own."}
          />
          <FormTwo>
            <Field
              label="Summarizer model"
              value={form.llm_model}
              placeholder="Using the instance’s"
              onChange={(e) => set({ llm_model: e.target.value })}
            />
            <Select
              label="Kind of summarizer"
              value={form.llm_provider}
              onChange={(e) => set({ llm_provider: e.target.value })}
            >
              <option value="">Work it out from the address</option>
              {(settings.llm_provider_choices ?? []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </Select>
          </FormTwo>
          <Field
            label="Summarizer key"
            type="password"
            autoComplete="new-password"
            value={form.llm_api_key}
            placeholder={keys.llm ? "A key is set: leave blank to keep it" : "No key set"}
            onChange={(e) => set({ llm_api_key: e.target.value })}
            hint={
              <>
                <Icon name="lock" />{" "}
                {keys.llm
                  ? "A key is set. Wayside Table never shows it again, and nobody else can read it: not another member, not an administrator."
                  : "Wayside Table never shows it again once saved."}
              </>
            }
          />
          {keys.llm && (
            <div className="row-wrap qb-set__test">
              <Button
                variant="ghost"
                size="sm"
                busy={busy}
                onClick={() => ask("llm")}
              >
                Remove the summarizer key
              </Button>
            </div>
          )}
          <Field
            label="How much the summarizer can read at once"
            type="number"
            min="0"
            inputMode="numeric"
            value={form.llm_context_tokens}
            placeholder="Work it out from the model"
            onChange={(e) => set({ llm_context_tokens: e.target.value })}
            hint={
              <>
                Tokens. On llama.cpp this is <code>--ctx-size</code> divided by{" "}
                <code>--parallel</code>, not <code>--ctx-size</code> itself. That mistake is the most common reason a
                long session comes back incomplete.
              </>
            }
          />
          {/* CA-083's fourth state is the absence of this row. */}
          {savedLlm && (
            <div className="row-wrap qb-set__test">
              <Button
                size="sm"
                busy={testing === "llm"}
                why={dirty ? "Save first: a test reads what’s stored." : undefined}
                onClick={() => test.run("llm")}
              >
                Test the summarizer
              </Button>
              <ProbeVerdict status={probe.llm} />
            </div>
          )}
        </div>
      </div>

      <div className="aisec">
        <div className="spread">
          <h4>Turning speech into text</h4>
          <Chip kind={ownAsr ? "on" : "default"}>
            {ownAsr ? "This campaign’s own" : "The instance’s"}
          </Chip>
        </div>
        <div className="qb-set__aiform">
          <Field
            label="Where the transcriber runs"
            type="url"
            value={form.asr_endpoint_url}
            placeholder="Using the instance’s"
            onChange={(e) => set({ asr_endpoint_url: e.target.value })}
            hint={
              <>
                <Icon name="warning" />{" "}
                <b>Every recording this campaign makes is uploaded to this address.</b> Your
                players’ voices go wherever you point it. Left blank, they go to the instance’s
                transcriber instead.
              </>
            }
          />
          <FormTwo>
            <Field
              label="Transcriber model"
              value={form.asr_model}
              placeholder="Using the instance’s"
              onChange={(e) => set({ asr_model: e.target.value })}
            />
            <Select
              label="Kind of transcriber"
              value={form.asr_provider}
              onChange={(e) => set({ asr_provider: e.target.value })}
            >
              <option value="">Work it out from the address</option>
              {(settings.asr_provider_choices ?? []).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </Select>
          </FormTwo>
          <Field
            label="Transcriber key"
            type="password"
            autoComplete="new-password"
            value={form.asr_api_key}
            placeholder={keys.asr ? "A key is set: leave blank to keep it" : "No key set"}
            onChange={(e) => set({ asr_api_key: e.target.value })}
            hint={
              <>
                <Icon name="lock" />{" "}
                {keys.asr ? "A key is set. Wayside Table never shows it again." : "Wayside Table never shows it again once saved."}
              </>
            }
          />
          {/* CA-086. */}
          {keys.asr && (
            <div className="row-wrap qb-set__test">
              <Button
                variant="ghost"
                size="sm"
                busy={busy}
                onClick={() => ask("asr")}
              >
                Remove the transcriber key
              </Button>
            </div>
          )}
          {/* CA-089. */}
          {savedAsr && (
            <div className="row-wrap qb-set__test">
              <Button
                size="sm"
                busy={testing === "asr"}
                why={dirty ? "Save first: a test reads what’s stored." : undefined}
                onClick={() => test.run("asr")}
              >
                Test the transcriber
              </Button>
              <ProbeVerdict status={probe.asr} />
            </div>
          )}
        </div>
      </div>

      {/* CA-091. */}
      {failed && (
        <InlineError>
          {whyNot(save.error, "save the models")}{" "}
          Nothing changed.
        </InlineError>
      )}
      {!failed && !dirty && (save.status === "done" || clearBoth.status === "done") && (
        <Banner kind="quiet" title="Wayside Table saved the models">
          The next session this campaign records uses these.
        </Banner>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {save.busy ? "Saving…" : "Save the models"}
        </Button>
        <Button disabled={busy} onClick={() => setForm(start)}>
          Cancel
        </Button>
        {/* CA-090: both sides, keys included. */}
        <Button
          variant="ghost"
          size="sm"
          className="qb-set__clear"
          busy={clearBoth.busy}
          onClick={() => ask("both")}
        >
          Clear both and use the instance’s
        </Button>
      </FormActions>
      </Form>
      <Modal
        open={asking !== null}
        onClose={() => !asked.busy && setAsking(null)}
        tier="confirm"
        title={
          asking === "both"
            ? "Use the instance’s models?"
            : asking === "asr"
              ? "Remove the transcriber key?"
              : "Remove the summarizer key?"
        }
        confirmLabel={asking === "both" ? "Clear both" : "Remove the key"}
        confirmVariant="danger"
        busy={asked.busy}
        onConfirm={() => (asking === "both" ? clearBoth.run() : removeKey.run(asking))}
      >
        <p style={{ margin: 0 }}>
          {asking === "both"
            ? "Both addresses, models and keys go. Wayside Table can’t bring a key back; you would type it in again."
            : "Wayside Table can’t bring it back; you would type it in again. Nothing else on this page is saved."}
        </p>
        {asked.failed && (
          <InlineError>{whyNot(asked.error, asking === "both" ? "clear the models" : "remove the key")}</InlineError>
        )}
      </Modal>
    </Panel>
  );
}

/** Does either side have anything a GM actually set — an address, a model, or
 *  a key — rather than the row simply existing? (#777) */
function hasStoredOverrides(s) {
  const side = (prefix) =>
    Boolean(s[`${prefix}_endpoint_url`] || s[`${prefix}_model`] || s[`${prefix}_api_key_set`]);
  return side("llm") || side("asr");
}

/** One line of the "what is kept" list — the address and model, and only the
 *  fact that a key is stored, never its value. Omits itself when this side has
 *  nothing set. */
function StoredSide({ label, endpoint, model, keySet }) {
  if (!endpoint && !model && !keySet) return null;
  return (
    <li>
      <b>{label}:</b> {endpoint || "no address stored"}
      {model ? ` · ${model}` : ""}
      {keySet ? " · a key is stored" : ""}
    </li>
  );
}

/**
 * The models section, in each of the states an instance can put it in.
 *
 * **D25.** When an administrator turns per-campaign AI providers off, today
 * the panel simply vanishes while the model keeps every override — so a GM who
 * configured their own Whisper sees an empty space and reasonably concludes
 * their configuration went with it. It did not, and this says so.
 *
 * **#777, IS-314.** `GET /api/campaigns/{id}/ai-settings` now answers even
 * while the switch is off — a GM may read their own campaign's settings
 * regardless, only writes stay refused — and the response carries
 * `overrides_allowed` alongside the fields themselves. That is what tells
 * "never set up here" apart from "set up, then switched off", so the
 * two cases that used to share one worded-for-both panel now draw apart: the
 * first gets no panel at all, and the second names what is kept — the address
 * and the model of each side, and only whether a key is stored, never its
 * value.
 */
function Models({ campaignId, ai, wasOff }) {
  if (ai.status !== "done" && !ai.failed) return <Busy>Loading AI settings…</Busy>;

  if (ai.failed) {
    // A network error leaves no way to tell "never set up" from "set up, then
    // switched off" — there is no answer to read either state from — so this
    // keeps the old merged wording rather than guessing which applies.
    return (
      <Panel className="aipanel aipanel--off">
        <div className="spread">
          <h3>
            <Icon name="lock" /> Your own AI providers
          </h3>
          <Button size="sm" onClick={ai.retry}>
            Try again
          </Button>
        </div>
        <p className="muted qb-set__say">
          Wayside Table couldn’t read this campaign’s AI settings. <b>Anything set here is kept</b>:{" "}
          the address, the model and the key are untouched, and this campaign goes on using
          whatever is configured.
        </p>
      </Panel>
    );
  }

  const settings = ai.result;

  if (!settings.overrides_allowed) {
    if (!hasStoredOverrides(settings)) return null;
    return (
      <Panel className="aipanel aipanel--off">
        <div className="spread">
          <h3>
            <Icon name="lock" /> Your own AI providers
          </h3>
          {/* AD-075, from the other end: one instance switch gates every
              campaign's overrides at once. */}
          <Chip>Turned off for this instance</Chip>
        </div>
        <p className="muted qb-set__say">
          An administrator has turned per-campaign AI providers off, so this campaign is using the
          instance’s models. <b>What you set is kept</b>, untouched, and applies again the moment
          that switch goes back on:
        </p>
        <ul className="qb-set__kept">
          <StoredSide
            label="Summarizer"
            endpoint={settings.llm_endpoint_url}
            model={settings.llm_model}
            keySet={settings.llm_api_key_set}
          />
          <StoredSide
            label="Transcriber"
            endpoint={settings.asr_endpoint_url}
            model={settings.asr_model}
            keySet={settings.asr_api_key_set}
          />
        </ul>
      </Panel>
    );
  }

  return <AiPanel key={campaignId} campaignId={campaignId} loaded={settings} wasOff={wasOff} />;
}

/* ── The page's own form: after a session, and how long it is kept ────────── */

function seed(campaign) {
  return {
    // No journal entry (D98): the automatic entry stopped, so its switch went.
    // The campaign keeps the column; this form neither shows nor sends it.
    recapEmail: Boolean(campaign.recap_email_enabled),
    previously: Boolean(campaign.recap_in_reminder),
    loot: Boolean(campaign.players_can_add_loot),
    attendance: campaign.attendance_autofill ?? "propose",
    language: campaign.transcription_language ?? "",
    summaryLength: campaign.summary_length ?? "standard",
    summaryInstructions: campaign.summary_instructions ?? "",
    quotes: campaign.highlights_max_quotes == null ? "" : String(campaign.highlights_max_quotes),
    quoteInDiscord: Boolean(campaign.highlights_in_discord),
    startWindow: String(campaign.recording_start_window_minutes ?? START_WINDOW_DEFAULT),
    // On unless the campaign says otherwise; an older backend sends nothing (#1502).
    chime: campaign.recording_chime !== false,
    audioMode: campaign.audio_retention_mode ?? "",
    audioDays: campaign.audio_retention_days == null ? "" : String(campaign.audio_retention_days),
    transcriptMode: campaign.transcript_retention_mode ?? "",
    transcriptMonths:
      campaign.transcript_retention_months == null
        ? ""
        : String(campaign.transcript_retention_months),
  };
}

/**
 * Ask the server what a typed retention pair would take, once the typing stops.
 *
 * Shaped like the app bar's search (`AppFrame.jsx`): the answer is held with
 * the question it answers, so an answer to a pair the GM has since changed is
 * never shown as the answer to this one, and a newer keystroke aborts the
 * older request. `settle()` is for Save: it returns the answer for the pair on
 * screen, asking at once if the debounce has not landed yet.
 */
function useRetentionPreview(campaignId, proposal, asking) {
  const key = asking ? JSON.stringify(proposal) : null;
  const [answer, setAnswer] = useState({ key: null });

  useEffect(() => {
    if (key === null) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      previewRetention(campaignId, JSON.parse(key), { signal: ctrl.signal })
        .then((result) => {
          if (!ctrl.signal.aborted) setAnswer({ key, result });
        })
        .catch((error) => {
          if (!ctrl.signal.aborted && error?.name !== "AbortError") setAnswer({ key, error });
        });
    }, PREVIEW_DEBOUNCE);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [campaignId, key]);

  const current = key !== null && answer.key === key ? answer : null;

  const settle = useCallback(async () => {
    if (current) return current;
    let landed;
    try {
      landed = { key, result: await previewRetention(campaignId, JSON.parse(key)) };
    } catch (error) {
      landed = { key, error };
    }
    setAnswer(landed);
    return landed;
  }, [campaignId, current, key]);

  return { current, settle };
}

/** A 400 from the preview is the PATCH's own refusal — the cap, in its words. */
const refusalOf = (answer) =>
  answer?.error?.status === 400 ? plainError(answer.error, null) : null;

/** D123: how early recording may start, in minutes before the confirmed start. */
const START_WINDOW_DEFAULT = 30;
const START_WINDOW_MAX = 1440;

/** What is wrong with a typed start window, or null. The server holds the same range. */
export function startWindowError(value) {
  const v = String(value).trim();
  if (!/^\d+$/.test(v) || Number(v) > START_WINDOW_MAX) {
    return `A whole number of minutes, from 0 to ${START_WINDOW_MAX}.`;
  }
  return null;
}

/**
 * "Starting a recording" (IS-440, D123): the one setting about the evening
 * itself rather than what comes after it, so it comes first. A session being
 * played can always record; this is only how early a confirmed one may.
 */
function StartWindow({ form, set, error, campaignId, campaign }) {
  return (
    <Section first id="testbot" title={<><Icon name="record" /> Starting a recording</>}>
      <div className="qb-set__rows">
        <Field
          className="qb-set__short"
          label="How early recording can start"
          type="number"
          min="0"
          max={String(START_WINDOW_MAX)}
          step="1"
          inputMode="numeric"
          value={form.startWindow}
          onChange={(e) => set({ startWindow: e.target.value })}
          error={error}
          hint="Minutes before a session’s start time, here and from Discord. Up to 1440, a whole day; 0 means not before the start. A session being played can always record."
        />
        <Toggle
          label="Play a chime in the voice channel"
          hint="A soft chime when the bot is ready to record and when it stops, and a low tone if the audio stops coming through."
          checked={form.chime}
          onChange={(chime) => set({ chime })}
        />
      </div>
      {/* CAMP-13, D124, D149, D150: beside the window that made an early
          practice recording impossible. */}
      <TestTheBot campaignId={campaignId} campaign={campaign} />
    </Section>
  );
}

const ATTENDANCE = [
  { value: "propose", label: "Suggest it to me" },
  { value: "auto_apply", label: "Fill it in" },
  { value: "off", label: "Leave it alone" },
];

/**
 * The languages a campaign may pin transcription to, from the server's answer
 * (R1-5).
 *
 * `GET /api/campaigns/transcription-languages` answers `{ detect, languages }`
 * — an object with the list inside it — and the page used to map over the
 * whole answer, which threw "map is not a function" on every campaign the
 * moment the answer landed. Only an array is a list; anything else is no list,
 * and the select still offers "Work it out", which is always a valid answer.
 */
export function languageList(answer) {
  const list = answer?.languages;
  return Array.isArray(list) ? list : [];
}

/**
 * "After a session": the switches, who was there, the language and the quotes.
 *
 * Its own component rather than JSX written inline in the form, and that is
 * the point of it (R1-5). A `SectionBoundary` catches what its *children*
 * throw while they render, and JSX written in the form is evaluated in the
 * form's render — so a throw in it (as `langs.map` was) went straight past the
 * section's boundary and took the whole route down. Drawn here, a throw fails
 * this section alone, and the retention and the models below it carry on.
 */
/** With AI features off, only what a session without a recording has too. */
function AfterSession({ form, set, languages, ai }) {
  const langs = languages.status === "done" ? languageList(languages.result) : [];
  return (
    <Section title={<><Icon name="recap" /> After a session</>}>
      {/* The form's own column, inside the section: `.form`'s gap falls
          between the *sections*, so without this the rows here sit flush
          against one another. */}
      <div className="qb-set__rows">
        <Toggle
          label="Email everyone a recap"
          hint="Reaches only the people who have also asked for recap emails in their own settings."
          checked={form.recapEmail}
          onChange={(recapEmail) => set({ recapEmail })}
        />
        <Toggle
          label="Open the next session with “previously on”"
          hint="Wayside Table skips this until a GM approves a session."
          checked={form.previously}
          onChange={(previously) => set({ previously })}
        />
        <Toggle
          label="Players can add loot and XP"
          hint="Each of them can only change their own entries. Yours stay yours."
          checked={form.loot}
          onChange={(loot) => set({ loot })}
        />

        {ai && (
          <>
            <div className="form__row">
              <span className="form__lab">Who was there</span>
              <Segmented
                label="Who was there"
                options={ATTENDANCE}
                value={form.attendance}
                onChange={(attendance) => set({ attendance })}
              />
              <p className="form__hint">
                Wayside Table works it out from who spoke. “Fill it in” never overwrites attendance you set yourself.
              </p>
            </div>

            <FormTwo>
              <Select
                label="Spoken at the table"
                value={form.language}
                onChange={(e) => set({ language: e.target.value })}
                hint="Working it out goes wrong on short sessions. Say so if you know."
              >
                <option value="">Work it out</option>
                {langs.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.name}
                  </option>
                ))}
              </Select>
              <Field
                label="Quotes kept per session"
                type="number"
                min="0"
                max="20"
                inputMode="numeric"
                value={form.quotes}
                onChange={(e) => set({ quotes: e.target.value })}
                hint="Up to 20. 0 turns quotes off."
              />
            </FormTwo>

            <Toggle
              label="Put one in the Discord recap"
              hint="The best-scoring quote from the session, posted alongside it."
              checked={form.quoteInDiscord}
              onChange={(quoteInDiscord) => set({ quoteInDiscord })}
            />
          </>
        )}
      </div>
    </Section>
  );
}

const LENGTHS = [
  { value: "short", label: "Short" },
  { value: "standard", label: "Standard" },
  { value: "long", label: "Long" },
];
const MAX_INSTRUCTIONS = 500;

/** "How summaries are written" (#1869): new summaries, and a rewrite. */
function HowWritten({ form, set }) {
  return (
    <Section title={<><Icon name="events" /> How summaries are written</>}>
      <div className="qb-set__rows">
        <div className="form__row">
          <span className="form__lab">Length</span>
          <Segmented
            label="Length"
            options={LENGTHS}
            value={form.summaryLength}
            onChange={(summaryLength) => set({ summaryLength })}
          />
        </div>
        <Textarea
          label="Instructions"
          rows={3}
          maxLength={MAX_INSTRUCTIONS}
          placeholder="For example: Present tense. Mention funny moments."
          value={form.summaryInstructions}
          onChange={(e) => set({ summaryInstructions: e.target.value })}
          hint={
            <>
              <b>
                {form.summaryInstructions.length} of {MAX_INSTRUCTIONS}
              </b>
              {". "}
              They can change the style and what gets the most space, but not what happened, who did
              it, or anyone’s pronouns.
            </>
          }
        />
      </div>
    </Section>
  );
}

function RecordingForm({ campaignId, campaign, onSaved }) {
  const ai = campaign.ai_enabled;
  // How long recordings are kept still matters with AI off, if there are any.
  const [kept, setKept] = useState(ai);
  useEffect(() => {
    if (ai) return undefined;
    const stop = new AbortController();
    fetchAiFeatures(campaignId, { signal: stop.signal })
      .then((answer) => setKept(answer.recordings))
      // Shown when it can't be told: these settings delete things.
      .catch(() => !stop.signal.aborted && setKept(true));
    return () => stop.abort();
  }, [ai, campaignId]);

  const [start, setStart] = useState(() => seed(campaign));
  const [form, setForm] = useState(start);
  const [ask, setAsk] = useState(null);
  // What a save that took nothing says about it, or null to say what any
  // save says (`IS-313`'s fourth state).
  const [nothingWent, setNothingWent] = useState(null);

  const dirty = useMemo(() => JSON.stringify(form) !== JSON.stringify(start), [form, start]);
  useLeaveGuard(dirty, SECTION.label);
  const set = useCallback((patch) => setForm((f) => ({ ...f, ...patch })), []);

  const languages = useAsync(fetchTranscriptionLanguages, { immediate: true });
  const policies = useAsync(fetchPublicPolicies, { immediate: true });
  const fallback = policies.status === "done" ? policies.result?.retention : null;
  const caps = campaign.retention_caps ?? {
    audio_mode: "retain_indefinitely",
    transcript_mode: "retain_indefinitely",
  };

  // What retention the form holds, and which side of it differs from what is
  // saved. Only a changed side is asked about: an unchanged one takes nothing
  // tonight's sweep was not going to take anyway.
  const proposal = retentionProposal(form);
  const saved = retentionProposal(start);
  const audioChanged =
    proposal.audio_mode !== saved.audio_mode || proposal.audio_days !== saved.audio_days;
  const transcriptChanged =
    proposal.transcript_mode !== saved.transcript_mode ||
    proposal.transcript_months !== saved.transcript_months;
  const numberError = retentionNumberError(proposal, { audioChanged, transcriptChanged });
  const preview = useRetentionPreview(
    campaignId,
    proposal,
    (audioChanged || transcriptChanged) && !numberError,
  );
  const refusal = refusalOf(preview.current);

  const bodyOf = (from) => ({
    recap_email_enabled: from.recapEmail,
    recap_in_reminder: from.previously,
    players_can_add_loot: from.loot,
    attendance_autofill: from.attendance,
    transcription_language: from.language || null,
    summary_length: from.summaryLength,
    summary_instructions: from.summaryInstructions.trim() || null,
    highlights_max_quotes: from.quotes === "" ? 0 : Number(from.quotes),
    highlights_in_discord: from.quoteInDiscord,
    recording_start_window_minutes: Number(from.startWindow),
    recording_chime: from.chime,
    ...retentionChanges(retentionProposal(start), retentionProposal(from)),
  });
  const windowError = ai ? startWindowError(form.startWindow) : null;
  // Said once Save has been pressed, not while the field is half-typed.
  const [showWindowError, setShowWindowError] = useState(false);

  const save = useAsync(async () => {
    const updated = await updateCampaign(campaignId, changedFields(
      bodyOf(start),
      // A start window typed before AI was turned off is no longer on the page.
      bodyOf(ai ? form : { ...form, startWindow: start.startWindow }),
    ));
    const next = seed(updated);
    setStart(next);
    setForm((now) => landSave(now, form, next));
    setAsk(null);
    await onSaved();
  });

  /**
   * IS-313. Work out what this save would take, and ask first if it would take
   * anything.
   *
   * The answer is the preview's (#778) — usually already here, fetched while
   * the GM typed; if Save beats the debounce it is asked for now. Nothing is
   * saved on a refusal: the preview has already put the server's sentence on
   * the page, and the PATCH would only say it again.
   */
  const submit = useAsync(async () => {
    setNothingWent(null);
    if (windowError) {
      setShowWindowError(true);
      return;
    }
    setShowWindowError(false);
    // It is already on the page, next to the boxes.
    if (numberError) return;
    if (!audioChanged && !transcriptChanged) {
      await save.run();
      return;
    }

    const answer = await preview.settle();
    if (refusalOf(answer)) return;
    if (answer.error) throw answer.error;

    const audioCaught = audioChanged ? (answer.result?.audio ?? []) : [];
    const trCaught = transcriptChanged ? (answer.result?.transcripts ?? []) : [];

    const now = Date.now();
    // "" is "the instance's", so both sides are resolved through the instance
    // default before they are compared — exactly what
    // `settings_service.resolve_retention_overrides` does on the server, and
    // the reason switching *to* the instance's can itself be a shortening.
    const resolve = (mode, qty, dMode, dQty) => (mode ? [mode, qty] : [dMode, dQty]);

    const [wasAudioMode, wasAudioDays] = resolve(
      start.audioMode, start.audioDays, fallback?.audio_mode, fallback?.audio_days,
    );
    const [nowAudioMode, nowAudioDays] = resolve(
      form.audioMode, form.audioDays, fallback?.audio_mode, fallback?.audio_days,
    );
    const [wasTrMode, wasTrMonths] = resolve(
      start.transcriptMode, start.transcriptMonths, fallback?.transcript_mode, fallback?.transcript_months,
    );
    const [nowTrMode, nowTrMonths] = resolve(
      form.transcriptMode, form.transcriptMonths, fallback?.transcript_mode, fallback?.transcript_months,
    );

    if (audioCaught.length === 0 && trCaught.length === 0) {
      // Nothing this campaign holds is old enough, so there is no question to
      // ask — but a *shortening* has to say why nothing went, or a GM is left
      // wondering whether it worked (`IS-313`'s fourth state). A lengthening
      // was never going to take anything, and says what any save says.
      const shorter =
        isShorter(
          audioCutoff(wasAudioMode, wasAudioDays, now),
          audioCutoff(nowAudioMode, nowAudioDays, now),
        ) ||
        isShorter(
          transcriptCutoff(wasTrMode, wasTrMonths, now),
          transcriptCutoff(nowTrMode, nowTrMonths, now),
        );
      // Binning on approval has no "that old": it takes every approved
      // recording at once (#834), so nothing going means none is still kept.
      const binning = audioChanged && nowAudioMode === "trash_after_approval";
      setNothingWent(
        !shorter
          ? null
          : binning
            ? "No approved recording is still being kept, so nothing goes to the trash."
            : "Nothing this campaign holds is that old yet, so nothing goes to the trash.",
      );
      await save.run();
      return;
    }

    save.reset();
    setAsk({
      audio: audioCaught.length ? { mode: nowAudioMode, days: nowAudioDays, sessions: audioCaught } : null,
      transcripts: trCaught.length
        ? { mode: nowTrMode, quantity: nowTrMonths, sessions: trCaught }
        : null,
      binDays: answer.result?.bin_days,
    });
  });

  return (
    <>
      <Form onSubmit={() => submit.run()}>
        {ai && (
          <SectionBoundary name="Starting a recording">
            <StartWindow
              form={form}
              set={set}
              error={showWindowError ? windowError : null}
              campaignId={campaignId}
              campaign={campaign}
            />
          </SectionBoundary>
        )}

        <SectionBoundary name="After a session">
          <AfterSession form={form} set={set} languages={languages} ai={ai} />
        </SectionBoundary>

        {ai && (
          <SectionBoundary name="How summaries are written">
            <HowWritten form={form} set={set} />
          </SectionBoundary>
        )}

        {(ai || kept) && (
          <SectionBoundary name="How long it’s kept">
            <Section title={<><Icon name="clock" /> How long it’s kept</>}>
              <div className="qb-set__rows">
                <AudioRetention form={form} set={set} caps={caps} fallback={fallback} binDays={campaign.audio_bin_days} />
                <TranscriptRetention form={form} set={set} caps={caps} fallback={fallback} />
                {/* D24, before anyone saves: the preview answers an over-cap
                    pair with the PATCH's own refusal, so it is said here while
                    the value is still being typed. */}
                {(numberError ?? refusal) && <InlineError>{numberError ?? refusal}</InlineError>}
                {policies.failed && (
                  <p className="form__hint">
                    <Icon name="warning" /> Wayside Table couldn’t read this server’s own retention, so the lines above name the limit but not what it keeps by default.
                  </p>
                )}
              </div>
            </Section>
          </SectionBoundary>
        )}

        {save.failed && !ask && (
          <InlineError>
            {whyNot(save.error, "save the recording settings")} Your changes are still here.
          </InlineError>
        )}
        {submit.failed && !save.failed && (
          <InlineError onRetry={submit.retry}>
            Nothing changed: the server didn’t say what this would take, so Wayside Table didn’t save it.
          </InlineError>
        )}
        {save.status === "done" && !dirty && (
          <Banner kind="quiet" title={ai ? "Wayside Table saved the recording settings" : "Wayside Table saved the settings"}>
            {nothingWent ?? (ai ? "The next session this campaign records uses these." : null)}
          </Banner>
        )}

        <FormActions>
          <Button type="submit" variant="primary" busy={submit.busy || save.busy}>
            {submit.busy || save.busy ? "Saving…" : ai ? "Save recording settings" : "Save settings"}
          </Button>
          <Button disabled={submit.busy || save.busy} onClick={() => setForm(start)}>
            Cancel
          </Button>
        </FormActions>
      </Form>

      <ShortenAsk
        ask={ask}
        campaign={campaign}
        busy={save.busy}
        error={save.error}
        onCancel={() => setAsk(null)}
        onConfirm={() => save.run()}
      />
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function CampaignSettingsRecording() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);

  // The GET answers regardless of the instance switch (#777): a GM may read
  // their own campaign's AI settings while per-campaign AI is off, and
  // `overrides_allowed` on the response carries the switch's state — read
  // together with the settings themselves rather than fetched a second time
  // or inferred from a 403.
  const ai = useAsync(() => fetchCampaignAiSettings(campaignId));
  const { run: runAi } = ai;
  const { gm, campaign } = access;
  const on = Boolean(campaign?.ai_enabled);
  useEffect(() => {
    if (gm && on) runAi();
  }, [runAi, campaignId, gm, on]);

  // IS-314: remember only that this browser saw the switch off, so the panel
  // can say "on again" once when it comes back. Nothing about the campaign's
  // own values is kept.
  const [wasOff] = useState(() => readMark(campaignId));
  useEffect(() => {
    if (ai.status === "done" && ai.result && !ai.result.overrides_allowed) {
      writeMark(campaignId, true);
    }
  }, [ai.status, ai.result, campaignId]);

  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={campaign && !on ? LEAD_OFF : LEAD} access={access}>
      {campaign && <AiSwitch key={campaign.id} campaign={campaign} onChanged={access.refresh} />}
      {/* The switch is the owner's too; the rest is the GMs' alone. */}
      {gm && (
        <RecordingForm
          key={campaign?.id}
          campaignId={campaignId}
          campaign={campaign}
          onSaved={access.refresh}
        />
      )}
      {gm && on && (
        <SectionBoundary name="The models that do the work">
          <Section title={<><Icon name="settings" /> The models that do the work</>}>
            <Models campaignId={campaignId} ai={ai} wasOff={wasOff} />
          </Section>
        </SectionBoundary>
      )}
    </SettingsSection>
  );
}
