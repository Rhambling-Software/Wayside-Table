/**
 * Settings → Recording, retention & AI (CAMP-13): what the bot records, what
 * gets made from it afterwards, and how long any of it is kept.
 *
 * Twenty-six features, the largest section, and really **three unrelated
 * things**. They are three headings, in the order a GM thinks about them: what
 * comes out of a session, how long it lasts, and — only if you care — what
 * made it. The third is operator-grade (endpoints, keys, context windows) in
 * the same document as "email everyone a recap", so it is drawn inside its own
 * panel, with its own foot, so the eye can skip it whole.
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
 * Today shortening one destroys data silently. The two sides are not alike:
 * audio goes to a bin, waits a week and warns three days out, while a
 * transcript is nulled on the next nightly sweep and is gone. So the
 * confirmation leads with transcripts when both are involved, and only that
 * shape gets the danger button and the offer to take a copy first.
 *
 * **The count is honest about what it does not know.** A retention sweep acts
 * on sessions that still hold audio or a transcript, and nothing on the wire
 * says which those are: `SessionListItem` carries `confirmed_time`, `title`
 * and `has_summary`, and no endpoint previews a sweep. So the question counts
 * the sessions that are **old enough to be caught** — which is exact — and
 * hedges what they still hold, rather than printing a number that reads as
 * certain and is not. When nothing is old enough there is nothing to ask, so
 * nothing is asked and the save says why nothing went.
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
  Toggle,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { plainError } from "../utils/plainError.js";
import {
  clearCampaignAiSettings,
  exportCampaign,
  fetchCampaignAiSettings,
  fetchTranscriptionLanguages,
  saveCampaignAiSettings,
  testCampaignAsr,
  testCampaignLlm,
  updateCampaign,
} from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";
import { fetchPublicPolicies } from "../api/policies.js";

const SECTION = settingsSection("recording");
const LEAD =
  "What the bot records, what gets made from it afterwards, and how long any of it is kept.";

const DAY_MS = 86_400_000;

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/* ── Retention, as a (mode, quantity) pair ────────────────────────────────── */

/** How long this pair keeps audio, as a phrase following "keeps recordings". */
export function describeAudio(mode, days) {
  if (mode === "trash_after_processing") return "only until the session is transcribed";
  if (mode === "retain_days") return plural(Number(days), "day");
  return "for good";
}

/** The same for the words, following "keeps transcripts". */
export function describeTranscripts(mode, months) {
  if (mode === "retain_months") return plural(Number(months), "month");
  return "for good";
}

/**
 * The cap, as the amount in "180 days is as long as it allows".
 *
 * A cap whose mode carries no number has no amount to name, so it gets its own
 * sentence rather than being forced through this one — "up to only until the
 * session is transcribed" is the shape that falls out of pretending otherwise.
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
 * restated as a rank table: binning on success catches everything already
 * transcribed (so, now), a window of N days catches everything older than
 * that, and keeping it for good catches nothing. That reproduces
 * `settings_service.compare_audio_retention`'s order by construction, where a
 * second copy of the rank table would reproduce it only until one of the two
 * was edited — and the copy that matters is the one the nightly sweep reads.
 *
 * Nothing here deletes anything. The server refuses an over-cap write and the
 * sweep obeys its own comparator; this decides whether to ask a question.
 */
export function audioCutoff(mode, days, now) {
  if (mode === "retain_indefinitely") return null;
  if (mode === "trash_after_processing") return now;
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

/** Sessions already played and older than a cutoff, newest first. */
export function caughtBy(sessions, cutoff) {
  if (cutoff === null) return [];
  return (sessions ?? [])
    .filter((s) => s.confirmed_time && Date.parse(s.confirmed_time) < cutoff)
    .sort((a, b) => Date.parse(b.confirmed_time) - Date.parse(a.confirmed_time));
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
  if (mode !== capMode) return "own";
  if (mode === "retain_days" || mode === "retain_months") {
    return Number(quantity) === Number(capQuantity) ? "cap" : "own";
  }
  return "cap";
}

/** Does this instance cap this side at all? An absent cap reads as no cap. */
const capped = (capMode) => capMode !== "retain_indefinitely";

/* ── The two retention rows (CA-073, CA-074, IS-311, IS-312) ──────────────── */

function AudioRetention({ form, set, caps, fallback }) {
  const state = capState(form.audioMode, form.audioDays, caps.audio_mode, caps.audio_days);
  const hasCap = capped(caps.audio_mode);
  const keeping = form.audioMode === "retain_days";

  const options = [
    { value: "", label: "The instance’s" },
    { value: "trash_after_processing", label: "Bin it once transcribed" },
    { value: "retain_days", label: "Keep for" },
    // CA-073's fourth choice. Only where the instance sets no cap: offering
    // "keep it for good" under a cap would be offering something the server
    // is about to refuse.
    ...(hasCap ? [] : [{ value: "retain_indefinitely", label: "Keep it" }]),
  ];

  const theirs = fallback ? describeAudio(fallback.audio_mode, fallback.audio_days) : null;
  const room = capAmount(caps.audio_mode, caps.audio_days);

  /** The cap, said once, in whichever of its two shapes it has. */
  const ceiling = !hasCap ? null : room ? (
    <>
      A campaign may keep its own for up to <b>{room}</b>.
    </>
  ) : (
    <>A campaign here must bin recordings as soon as they are transcribed.</>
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
        {theirs ? (
          <>
            This instance keeps recordings <b>{theirs}</b>.{" "}
          </>
        ) : null}
        <Icon name="warning" />{" "}
        {room ? (
          <>
            <b>{room} is as long as it allows</b>
          </>
        ) : (
          <b>It allows a campaign no longer than that</b>
        )}{" "}
        — an administrator can raise that.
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
        {form.audioMode === "retain_indefinitely" ? null : (
          <>Audio that goes spends a week in a bin first, and you are told three days before it goes for good.</>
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
    ...(hasCap ? [] : [{ value: "retain_indefinitely", label: "Keep them" }]),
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
          inputMode="numeric"
          aria-label="Months to keep transcripts"
          value={form.transcriptMonths}
          disabled={!keeping}
          onChange={(e) => set({ transcriptMonths: e.target.value })}
        />
        <span className="faint">months</span>
      </div>
      <p className="form__hint">
        {theirs ? (
          <>
            This instance keeps transcripts <b>{theirs}</b>.{" "}
          </>
        ) : null}
        {state === "cap" ? (
          <>
            <Icon name="warning" /> <b>{room} is as long as it allows</b> — an administrator can
            raise that.{" "}
          </>
        ) : hasCap ? (
          <>
            A campaign may keep its own for up to <b>{room}</b>.{" "}
          </>
        ) : (
          <>It sets no limit on how long a campaign may keep its own.{" "}</>
        )}
        <Icon name="warning" /> There is no bin behind a deleted transcript, the way there is for
        audio.
      </p>
    </div>
  );
}

/* ── The question a shortening asks (IS-313, D12) ─────────────────────────── */

function ShortenAsk({ ask, campaign, busy, onCancel, onConfirm }) {
  const exporting = useAsync(() => exportCampaign(campaign.id, campaign.name));
  if (!ask) return null;
  const { audio, transcripts } = ask;
  const both = audio && transcripts;

  // Binning on success has no window to name, so it is said as what it does
  // rather than as "keep them only until…". Keeping something for good is
  // never a shortening, so this only ever sees the two shorter modes.
  const binning = audio && audio.mode === "trash_after_processing";
  const title = both
    ? "Shorten both?"
    : transcripts
      ? `Keep transcripts for ${plural(Number(transcripts.quantity), "month")}?`
      : binning
        ? "Bin recordings once they are transcribed?"
        : `Keep recordings for ${plural(Number(audio.days), "day")}?`;
  // The action says what it does, not "Confirm": the button is the last thing
  // read before something is destroyed.
  const confirmLabel = both
    ? "Shorten both"
    : transcripts
      ? `Keep for ${plural(Number(transcripts.quantity), "month")}`
      : binning
        ? "Bin them once transcribed"
        : `Keep for ${plural(Number(audio.days), "day")}`;

  return (
    <Modal
      open
      onClose={onCancel}
      title={title}
      tier="confirm"
      confirmLabel={confirmLabel}
      confirmVariant={transcripts ? "danger" : "primary"}
      busy={busy}
      onConfirm={onConfirm}
    >
      {/* Transcripts lead whenever they are involved: they are the part that
          cannot come back, and under the default posture the audio is often
          already gone, so the transcript is the only record of what was
          said. */}
      {transcripts && (
        <>
          <p className="modal__danger">
            <b>
              Transcripts: {plural(transcripts.sessions.length, "session")}’ go for good
            </b>{" "}
            — {transcripts.sessions.length === 1 ? "it is" : "they are"} old enough for the next
            nightly clean-up. There is no bin behind a transcript.
          </p>
          <p className="qb-set__which">{transcripts.sessions.map((s) => s.title || "Untitled session").join(", ")}</p>
        </>
      )}
      {audio && (
        <p>
          <b>Recordings: {plural(audio.sessions.length, "session")}</b>{" "}
          {audio.sessions.length === 1 ? "is" : "are"} old enough
          {/* "too" only when something was named before it. */}
          {transcripts ? " too" : ""}. Any audio they still have goes to the bin for a week, with
          three days’ warning before it goes for good.
          {transcripts ? null : " The transcripts are not touched."}
        </p>
      )}
      {/* D12's "a way to take a copy", which only the irreversible side needs. */}
      {transcripts && (
        <div className="modal__take">
          <div>
            <b>Take a copy first?</b>
            <span className="form__hint">An export carries every transcript this campaign holds.</span>
          </div>
          <Button size="sm" busy={exporting.busy} onClick={() => exporting.run()}>
            <Icon name="lore" /> Export the campaign
          </Button>
        </div>
      )}
      {exporting.failed && (
        <InlineError onRetry={exporting.retry}>
          That export did not start. Nothing has been changed.
        </InlineError>
      )}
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
        <Icon name="warning" /> {status.error || "It would not answer."}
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
        {plural(gaps.length, "thing")} this campaign asks for it cannot do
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

  const land = (updated) => {
    setSettings(updated);
    const next = aiForm(updated);
    setStart(next);
    setForm(next);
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
    land(updated);
  });

  const clearBoth = useAsync(async () => {
    await clearCampaignAiSettings(campaignId);
    land(await fetchCampaignAiSettings(campaignId));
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
        [side]: { ok: false, error: plainError(e, "The test could not run — the server did not answer.") },
      }));
    } finally {
      setTesting(null);
    }
  });

  const busy = save.busy || clearBoth.busy;
  const failed = save.failed || clearBoth.failed;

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
              Got it
            </Button>
          }
        >
          What this campaign had set is back in use, as you left it. Nothing had to be set up again.
        </Banner>
      )}

      <p className="muted qb-set__say">
        Leave these alone and this campaign uses the instance’s models. Fill them in and it uses
        yours — and the bill is yours too. The two halves are separate: your own summariser and the
        instance’s transcriber is an ordinary way to set this up.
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
            label="Where the summariser runs"
            type="url"
            value={form.llm_endpoint_url}
            placeholder="Using the instance’s"
            onChange={(e) => set({ llm_endpoint_url: e.target.value })}
            hint={ownLlm ? "Clear it to go back to the instance’s." : "Fill it in to use your own."}
          />
          <FormTwo>
            <Field
              label="Summariser model"
              value={form.llm_model}
              placeholder="Using the instance’s"
              onChange={(e) => set({ llm_model: e.target.value })}
            />
            <Select
              label="Kind of summariser"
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
            label="Summariser key"
            type="password"
            autoComplete="new-password"
            value={form.llm_api_key}
            placeholder={keys.llm ? "A key is set — leave blank to keep it" : "No key set"}
            onChange={(e) => set({ llm_api_key: e.target.value })}
            hint={
              <>
                <Icon name="lock" />{" "}
                {keys.llm
                  ? "A key is set. It is never shown again, and nobody else can read it — not another member, not an administrator."
                  : "Never shown again once saved."}
              </>
            }
          />
          {keys.llm && (
            <div className="row-wrap qb-set__test">
              <Button
                variant="ghost"
                size="sm"
                busy={busy}
                onClick={() => save.run({ clear_llm_key: true, llm_api_key: "" })}
              >
                Remove the key
              </Button>
            </div>
          )}
          <Field
            label="How much the summariser can read at once"
            type="number"
            min="0"
            inputMode="numeric"
            value={form.llm_context_tokens}
            placeholder="Work it out from the model"
            onChange={(e) => set({ llm_context_tokens: e.target.value })}
            hint={
              <>
                Tokens. On llama.cpp this is <code>--ctx-size</code> divided by{" "}
                <code>--parallel</code>, not <code>--ctx-size</code> itself — the commonest reason a
                long session comes back cut short.
              </>
            }
          />
          {/* CA-083's fourth state is the absence of this row. */}
          {savedLlm && (
            <div className="row-wrap qb-set__test">
              <Button
                size="sm"
                busy={testing === "llm"}
                why={dirty ? "Save first — a test reads what is stored." : undefined}
                onClick={() => test.run("llm")}
              >
                Test it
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
            placeholder={keys.asr ? "A key is set — leave blank to keep it" : "No key set"}
            onChange={(e) => set({ asr_api_key: e.target.value })}
            hint={
              <>
                <Icon name="lock" />{" "}
                {keys.asr ? "A key is set. It is never shown again." : "Never shown again once saved."}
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
                onClick={() => save.run({ clear_asr_key: true, asr_api_key: "" })}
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
                why={dirty ? "Save first — a test reads what is stored." : undefined}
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
          Not saved — {(save.error || clearBoth.error)?.message || "the server did not answer."}{" "}
          Nothing was changed.
        </InlineError>
      )}
      {!failed && !dirty && (save.status === "done" || clearBoth.status === "done") && (
        <Banner kind="quiet" title="Saved">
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
          onClick={() => clearBoth.run()}
        >
          Clear both and use the instance’s
        </Button>
      </FormActions>
      </Form>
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
          This campaign’s AI settings could not be read just now. <b>Anything set here is kept</b>{" "}
          — the address, the model and the key are untouched — and this campaign goes on using
          whatever is configured. Nothing has been lost.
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
            label="Summariser"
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
    journal: Boolean(campaign.journal_entry_enabled),
    recapEmail: Boolean(campaign.recap_email_enabled),
    previously: Boolean(campaign.recap_in_reminder),
    loot: Boolean(campaign.players_can_add_loot),
    attendance: campaign.attendance_autofill ?? "propose",
    language: campaign.transcription_language ?? "",
    quotes: campaign.highlights_max_quotes == null ? "" : String(campaign.highlights_max_quotes),
    quoteInDiscord: Boolean(campaign.highlights_in_discord),
    audioMode: campaign.audio_retention_mode ?? "",
    audioDays: campaign.audio_retention_days == null ? "" : String(campaign.audio_retention_days),
    transcriptMode: campaign.transcript_retention_mode ?? "",
    transcriptMonths:
      campaign.transcript_retention_months == null
        ? ""
        : String(campaign.transcript_retention_months),
  };
}

const ATTENDANCE = [
  { value: "propose", label: "Suggest it to me" },
  { value: "auto_apply", label: "Fill it in" },
  { value: "off", label: "Leave it alone" },
];

function RecordingForm({ campaignId, campaign, onSaved }) {
  const [start, setStart] = useState(() => seed(campaign));
  const [form, setForm] = useState(start);
  const [ask, setAsk] = useState(null);
  const [nothingWent, setNothingWent] = useState(false);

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

  const body = () => ({
    journal_entry_enabled: form.journal,
    recap_email_enabled: form.recapEmail,
    recap_in_reminder: form.previously,
    players_can_add_loot: form.loot,
    attendance_autofill: form.attendance,
    transcription_language: form.language || null,
    highlights_max_quotes: form.quotes === "" ? 0 : Number(form.quotes),
    highlights_in_discord: form.quoteInDiscord,
    audio_retention_mode: form.audioMode || null,
    audio_retention_days: form.audioMode === "retain_days" && form.audioDays ? Number(form.audioDays) : null,
    transcript_retention_mode: form.transcriptMode || null,
    transcript_retention_months:
      form.transcriptMode === "retain_months" && form.transcriptMonths
        ? Number(form.transcriptMonths)
        : null,
  });

  const save = useAsync(async () => {
    const updated = await updateCampaign(campaignId, body());
    const next = seed(updated);
    setStart(next);
    setForm(next);
    setAsk(null);
    await onSaved();
  });

  /**
   * IS-313. Work out whether this save would take anything, and ask first if
   * it would.
   *
   * The session list is fetched here rather than on mount: most visits to this
   * page do not touch retention at all, and a list of every session is not
   * worth a request for a toggle.
   */
  const submit = useAsync(async () => {
    setNothingWent(false);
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

    const audioShorter = isShorter(
      audioCutoff(wasAudioMode, wasAudioDays, now),
      audioCutoff(nowAudioMode, nowAudioDays, now),
    );
    const trShorter = isShorter(
      transcriptCutoff(wasTrMode, wasTrMonths, now),
      transcriptCutoff(nowTrMode, nowTrMonths, now),
    );
    if (!audioShorter && !trShorter) {
      await save.run();
      return;
    }

    const sessions = await fetchSessions(campaignId);
    const audioCaught = audioShorter ? caughtBy(sessions, audioCutoff(nowAudioMode, nowAudioDays, now)) : [];
    const trCaught = trShorter ? caughtBy(sessions, transcriptCutoff(nowTrMode, nowTrMonths, now)) : [];

    if (audioCaught.length === 0 && trCaught.length === 0) {
      // Nothing this campaign holds is old enough, so there is no question to
      // ask — but the save has to say why nothing went, or a GM is left
      // wondering whether it worked (`IS-313`'s fourth state).
      setNothingWent(true);
      await save.run();
      return;
    }

    setAsk({
      audio: audioCaught.length ? { mode: nowAudioMode, days: nowAudioDays, sessions: audioCaught } : null,
      transcripts: trCaught.length
        ? { mode: nowTrMode, quantity: nowTrMonths, sessions: trCaught }
        : null,
    });
  });

  const langs = languages.status === "done" ? (languages.result ?? []) : [];

  return (
    <>
      <Form onSubmit={() => submit.run()}>
        <SectionBoundary name="After a session">
          <Section first title={<><Icon name="recap" /> After a session</>}>
            {/* The form's own column, inside the section: `.form`'s gap falls
                between the *sections*, so without this the rows here sit flush
                against one another. */}
            <div className="qb-set__rows">
              <Toggle
                label="Write a journal entry"
                hint="From the transcript, once you have approved the summary. Needs the bot and a summariser."
                checked={form.journal}
                onChange={(journal) => set({ journal })}
              />
              <Toggle
                label="Email everyone a recap"
                hint="Reaches only the people who have also asked for recap emails in their own settings."
                checked={form.recapEmail}
                onChange={(recapEmail) => set({ recapEmail })}
              />
              <Toggle
                label="Open the next session with “previously on”"
                hint="Skipped until a session has been approved, so the first one never opens with a blank."
                checked={form.previously}
                onChange={(previously) => set({ previously })}
              />
              <Toggle
                label="Players can add loot and XP"
                hint="Each of them can only change their own entries. Yours stay yours."
                checked={form.loot}
                onChange={(loot) => set({ loot })}
              />

              <div className="form__row">
                <span className="form__lab">Who was there</span>
                <Segmented
                  label="Who was there"
                  options={ATTENDANCE}
                  value={form.attendance}
                  onChange={(attendance) => set({ attendance })}
                />
                <p className="form__hint">
                  Worked out from who spoke. “Fill it in” never overwrites attendance you set
                  yourself.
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
                  hint="Up to 20. Zero turns quotes off."
                />
              </FormTwo>

              <Toggle
                label="Put one in the Discord recap"
                hint="The best-scoring quote from the session, posted alongside it."
                checked={form.quoteInDiscord}
                onChange={(quoteInDiscord) => set({ quoteInDiscord })}
              />
            </div>
          </Section>
        </SectionBoundary>

        <SectionBoundary name="How long it is kept">
          <Section title={<><Icon name="clock" /> How long it is kept</>}>
            <div className="qb-set__rows">
              <AudioRetention form={form} set={set} caps={caps} fallback={fallback} />
              <TranscriptRetention form={form} set={set} caps={caps} fallback={fallback} />
              {policies.failed && (
                <p className="form__hint">
                  <Icon name="warning" /> This server’s own retention could not be read just now,
                  so the lines above name the limit but not what it keeps by default.
                </p>
              )}
            </div>
          </Section>
        </SectionBoundary>

        {save.failed && (
          <InlineError>
            Not saved — {plainError(save.error, "the server did not answer.")} Your changes are
            still here; try again.
          </InlineError>
        )}
        {submit.failed && !save.failed && (
          <InlineError onRetry={submit.retry}>
            Nothing has been changed — the list of sessions would not load, so what this would take
            could not be worked out.
          </InlineError>
        )}
        {save.status === "done" && !dirty && (
          <Banner kind="quiet" title="Saved">
            {nothingWent
              ? "Nothing this campaign holds is that old yet, so nothing goes."
              : "The next session this campaign records uses these."}
          </Banner>
        )}

        <FormActions>
          <Button type="submit" variant="primary" busy={submit.busy || save.busy}>
            {submit.busy || save.busy ? "Saving…" : "Save"}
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
  useEffect(() => {
    runAi();
  }, [runAi, campaignId]);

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
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <RecordingForm
        key={access.campaign?.id}
        campaignId={campaignId}
        campaign={access.campaign}
        onSaved={access.refresh}
      />
      <SectionBoundary name="The models that do the work">
        <Section title={<><Icon name="settings" /> The models that do the work</>}>
          <Models campaignId={campaignId} ai={ai} wasOff={wasOff} />
        </Section>
      </SectionBoundary>
    </SettingsSection>
  );
}
