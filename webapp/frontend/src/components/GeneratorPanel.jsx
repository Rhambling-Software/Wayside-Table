/**
 * GeneratorPanel — one config-driven panel for every Prep tool (#234).
 *
 * Replaces the eight near-identical bespoke `*Generator.jsx` panels. It owns the
 * shared shell — busy/error/result state, the generate flow across all three
 * execution modes, the input fields, and the section/loading/error chrome — and
 * defers only the genuinely per-tool parts to a `config`:
 *
 *   { toolId, title, description, generateLabel, busyLabel,
 *     mode: "sync" | "async" | "draw",
 *     inputs: [ FieldDef ],                 // rendered by <Field>; [] for draw
 *     buildParams: (values, ctx) => object, // → generateWorkbenchTool params
 *     validate?: (values, ctx) => string|null,   // pre-flight error message
 *     canGenerate?: (values) => boolean,    // gates the button's disabled state
 *     emptyState?: (ctx) => string|null,    // swaps the whole body for a message
 *     renderResult: (output, helpers) => JSX,
 *     renderFooter?: (helpers) => JSX,      // always rendered (e.g. a manual form)
 *     emptyDrawMessage?: string,            // draw mode: cold-pool message
 *     ownsSaveActions?: boolean,            // renderer supplies its own
 *                                           // save destinations (#374)
 *     busyHint?: string,                    // "usually …", beside the
 *                                           // elapsed timer (#381)
 *     restore?: { toValues, matches } }     // see below (#304)
 *
 * A FieldDef is { name, label, control, default?, options?, min?, max?,
 *   placeholder?, rows?, multiple?, entryType?, filter?, optionLabel?,
 *   autoSelectFirst?, show?, sessionField?, hint? }. `values` are keyed by
 * field name; lorePicker fields hold entry object(s), sessionSelect holds an
 * id string. The `beatNotes` control is the exception: it is an editor for a
 * session's stored prep notes rather than an input, holds no value, and never
 * reaches `buildParams` (#305).
 *
 * The shell must mount one GeneratorPanel per tool with `key={config.toolId}` so
 * switching tools resets state; the toolId effect below is a belt-and-braces.
 *
 * ── Restoring a run (#304) ───────────────────────────────────────────────────
 *
 * The panel unmounts on every tool switch, so a generated sheet used to be
 * gone the moment a GM looked at anything else — even though it was persisted
 * server-side the whole time. Two ways back, both driven by `config.restore`,
 * because only the tool knows how to turn its own persisted `params` back into
 * input `values`:
 *
 *   toValues(params, ctx) -> values | null
 *       Rebuild the inputs a stored run was made with. `null` means "cannot
 *       faithfully restore this run" — e.g. its session is no longer upcoming —
 *       and the run is then not restored at all rather than shown against the
 *       wrong target.
 *   matches(params, values) -> boolean
 *       Is that stored run about what this panel is *currently* pointed at?
 *       Used for the on-mount restore only, which must never resurrect a sheet
 *       for last month's session just because it was the most recent run.
 *
 * An explicit "Re-open" (`initialRun`) uses `toValues` and skips `matches` —
 * the GM named the run, so the panel follows it.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import LorePicker from "./LorePicker.jsx";
import BeatNotesEditor from "./BeatNotesEditor.jsx";
import ElapsedTimer, { WORKBENCH_HINT } from "./ElapsedTimer.jsx";
import AddToShelf, { defaultSessionId } from "./AddToShelf.jsx";
import { soonestFirst } from "../utils/sessionOrder.js";
import {
  drawWorkbenchItem,
  fetchWorkbenchHistory,
  fetchWorkbenchResult,
  generateWorkbenchTool,
  triggerWorkbenchPrefetch,
} from "../api/workbench.js";
import { fetchLoreEntries } from "../api/campaigns.js";

const POLL_INTERVAL_MS = 1500;
const MAX_POLLS = 40; // ~60s before giving up on an async run

const INPUT_CLS =
  "rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500";
const LABEL_CLS = "flex flex-col gap-1 text-xs text-gray-500 dark:text-gray-500";

function sessionOptions(field, ctx) {
  const all = ctx.sessions || [];
  // Soonest-first (#302). The campaign session list arrives newest-*created*
  // first, and a recurring series materialises in date order, so the raw
  // opts[0] is the occurrence furthest in the future — the one a GM is least
  // likely to be prepping.
  return soonestFirst(field.filter ? field.filter(all) : all);
}

function initialValues(config, ctx) {
  const values = {};
  for (const field of config.inputs || []) {
    if (field.control === "beatNotes") {
      // Owns its own state and never reaches buildParams — see <Field>.
      continue;
    } else if (field.control === "lorePicker") {
      values[field.name] = field.multiple === false ? null : [];
    } else if (field.control === "sessionSelect") {
      const opts = sessionOptions(field, ctx);
      // A `?session=` in the URL names the session the GM came here to prep
      // (#374) and wins over the default — but only if this field would have
      // offered it anyway, so a link cannot point a picker at something it is
      // not allowed to select.
      const asked =
        ctx.preselectSessionId &&
        opts.some((o) => o.id === ctx.preselectSessionId)
          ? ctx.preselectSessionId
          : null;
      // `autoSelectFirst` now means "the session AddToShelf would pick" —
      // in-progress, else soonest upcoming (#302). Falling back to opts[0]
      // keeps a field whose filter admits sessions defaultSessionId ignores
      // (it re-filters to upcoming statuses) from starting on nothing.
      values[field.name] =
        asked ??
        (field.autoSelectFirst && opts.length
          ? defaultSessionId(opts) || opts[0].id
          : field.default ?? "");
    } else if (field.control === "number") {
      values[field.name] = field.default ?? 0;
    } else {
      values[field.name] = field.default ?? "";
    }
  }
  return values;
}

function Field({ field, value, values, onChange, ctx, writeVersion, onNotesDirty }) {
  if (field.control === "beatNotes") {
    // Not an input: an editor for the *stored* notes of whichever session
    // another field has selected (#305). It contributes nothing to
    // `buildParams` — it saves itself, through the beat-notes endpoint — but it
    // belongs in the input stack because writing down what you want out of the
    // evening is the first step of prepping it, and because those notes are the
    // one forward-looking thing the prompt has to work with.
    const sessionId = values?.[field.sessionField];
    if (!sessionId) return null;
    return (
      <BeatNotesEditor
        key={sessionId}
        campaignId={ctx.campaignId}
        sessionId={sessionId}
        rows={field.rows || 4}
        label={field.label}
        hint={field.hint}
        placeholder={field.placeholder}
        refreshToken={writeVersion}
        onDirtyChange={onNotesDirty}
      />
    );
  }
  if (field.control === "lorePicker") {
    return (
      <LorePicker
        campaignId={ctx.campaignId}
        value={value}
        onChange={onChange}
        multiple={field.multiple !== false}
        entryType={field.entryType || null}
        label={field.label}
      />
    );
  }
  if (field.control === "sessionSelect") {
    const opts = sessionOptions(field, ctx);
    return (
      <label className={LABEL_CLS}>
        {field.label}
        <select
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-label={field.label}
          className={`w-full ${INPUT_CLS}`}
        >
          {opts.map((s) => (
            <option key={s.id} value={s.id}>
              {field.optionLabel ? field.optionLabel(s, ctx) : s.title || s.id}
            </option>
          ))}
        </select>
      </label>
    );
  }
  if (field.control === "select") {
    return (
      <label className={LABEL_CLS}>
        {field.label}
        <select
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-label={field.label}
          className={`w-full ${INPUT_CLS}`}
        >
          {field.options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </label>
    );
  }
  if (field.control === "number") {
    return (
      <label className={LABEL_CLS}>
        {field.label}
        <input
          type="number"
          min={field.min}
          max={field.max}
          value={value}
          aria-label={field.label}
          onChange={(e) => {
            // An emptied number input reads as "" (Number("") === 0, not NaN),
            // so guard the empty case explicitly — clear-to-empty snaps back to
            // the field's default rather than a possibly-invalid 0.
            const raw = e.target.value;
            const n = Number(raw);
            onChange(raw === "" || Number.isNaN(n) ? field.default ?? 0 : n);
          }}
          className={`w-24 ${INPUT_CLS}`}
        />
      </label>
    );
  }
  if (field.control === "textarea") {
    return (
      <label className={LABEL_CLS}>
        {field.label}
        <textarea
          rows={field.rows || 2}
          value={value}
          placeholder={field.placeholder}
          aria-label={field.label}
          onChange={(e) => onChange(e.target.value)}
          className={`w-full resize-none ${INPUT_CLS}`}
        />
      </label>
    );
  }
  return (
    <label className={LABEL_CLS}>
      {field.label}
      <input
        type="text"
        value={value}
        placeholder={field.placeholder}
        aria-label={field.label}
        onChange={(e) => onChange(e.target.value)}
        className={`w-full ${INPUT_CLS}`}
      />
    </label>
  );
}

/** Turn a persisted run into panel state, or null if this tool can't restore it. */
function seedFromRun(config, run, ctx) {
  if (!run || !config.restore?.toValues) return null;
  const values = config.restore.toValues(run.params || {}, ctx);
  if (!values) return null;
  return { values, output: run.output ?? null, id: run.id ?? null };
}

export default function GeneratorPanel({
  config,
  campaignId,
  sessions = [],
  timeZone,
  preselectSessionId = null,
  onWrote,
  onRunComplete,
  initialRun = null,
}) {
  const ctx = useMemo(
    () => ({ campaignId, sessions, timeZone, preselectSessionId }),
    [campaignId, sessions, timeZone, preselectSessionId],
  );
  // Computed once, at mount: a "Re-open" remounts the panel (the shell keys it
  // by the run), so there is no later moment at which this should re-apply and
  // overwrite whatever the GM has generated since.
  const [seed] = useState(() => seedFromRun(config, initialRun, ctx));
  const [values, setValues] = useState(() => seed?.values ?? initialValues(config, ctx));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(() => seed?.output ?? null);
  const [resultId, setResultId] = useState(() => seed?.id ?? null);
  const [loreEntries, setLoreEntries] = useState([]);
  // Bumped whenever something in this panel writes campaign state, so the
  // panel's own beat-notes editor re-reads after the sheet writes to it (#305).
  const [writeVersion, setWriteVersion] = useState(0);
  // When the current run started, for the elapsed timer (#381). Client-side,
  // which is exactly right here: the GM pressed the button, so "how long have
  // I been waiting" and "how long has the run existed" are the same question.
  const [runStartedAt, setRunStartedAt] = useState(null);
  const pollRef = useRef(null);
  const mountedRef = useRef(false);
  // Read by the on-mount restore without making it depend on `values`. Kept in
  // step from an effect rather than during render — the restore reads it from
  // inside a `.then`, long after the effect has run, and a render that writes
  // to a ref is a render with a side effect (#182).
  const valuesRef = useRef(values);
  useEffect(() => {
    valuesRef.current = values;
  }, [values]);
  // Whether a `beatNotes` field in this panel is holding unsaved text. A ref,
  // and a stable setter: the editor reports this from an effect, so an unstable
  // callback would re-fire it on every render of this panel.
  const notesDirtyRef = useRef(false);
  const setNotesDirty = useCallback((dirty) => {
    notesDirtyRef.current = dirty;
  }, []);

  // Reset when the tool changes (the shell also keys us by toolId). Skipped on
  // the first run: the initial state above already reflects a restored run, and
  // re-deriving it here would throw that away before it was ever painted.
  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      return undefined;
    }
    setValues(initialValues(config, ctx));
    setResult(null);
    setResultId(null);
    setError(null);
    setBusy(false);
    return () => {
      if (pollRef.current) clearTimeout(pollRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.toolId]);

  // Clear any poll still in flight when the panel goes away.
  useEffect(
    () => () => {
      if (pollRef.current) clearTimeout(pollRef.current);
    },
    [],
  );

  // Bring back this tool's last run on mount — but only if it is still about
  // what the panel is pointed at (#304). "The most recent run" is not the same
  // question as "the run for this session", and showing one for the other is
  // how a GM ends up reading a sheet for a session that already happened.
  useEffect(() => {
    if (initialRun || !config.restore?.toValues || !config.restore?.matches) {
      return undefined;
    }
    let aborted = false;
    fetchWorkbenchHistory(campaignId, { tool_id: config.toolId })
      .then((rows) => {
        if (aborted) return;
        const last = (rows || []).find((r) => r.status === "ready" && r.output);
        if (!last) return;
        if (!config.restore.matches(last.params || {}, valuesRef.current)) return;
        setResult(last.output);
        setResultId(last.id);
      })
      .catch(() => {});
    return () => {
      aborted = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.toolId, campaignId]);

  // Warm the prefetch pool on mount for draw-mode tools.
  useEffect(() => {
    if (config.mode === "draw") {
      triggerWorkbenchPrefetch(campaignId, config.toolId).catch(() => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.toolId, campaignId]);

  // Load lore entries for tools that cross-reference them in their rendered
  // output (e.g. session_prep links NPC names to matching wiki entries).
  useEffect(() => {
    if (!config.needsLoreEntries) return undefined;
    let aborted = false;
    fetchLoreEntries(campaignId)
      .then((data) => {
        if (!aborted) setLoreEntries(Array.isArray(data) ? data : []);
      })
      .catch(() => {});
    return () => {
      aborted = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.toolId, campaignId]);

  const notifyWrote = () => {
    setWriteVersion((v) => v + 1);
    onWrote?.();
  };

  // A persisted run appeared or changed state, so Generation History is now a
  // request behind (#374). It used to fetch once on mount and never again,
  // which meant the rail beside the panel did not list the run you had just
  // watched finish — the one place a GM would look for it.
  const notifyRunComplete = () => onRunComplete?.();

  const setField = (name, val) => {
    const changing = (config.inputs || []).find((f) => f.name === name);
    // Changing the session remounts the notes editor for the new one, which
    // would throw away typing the GM has not saved (#410's shape, in the panel
    // #305 moved that editor into). Their own control, so ask first.
    if (
      changing?.control === "sessionSelect" &&
      val !== values[name] &&
      notesDirtyRef.current &&
      !confirm(
        "You have unsaved prep notes for the current session. " +
          "Switching sessions will discard them. Continue?",
      )
    ) {
      return;
    }
    setValues((v) => ({ ...v, [name]: val }));
    // Some fields invalidate the shown result (e.g. changing the target session
    // for session_prep / series_titles — the old panels reset on that change).
    const field = (config.inputs || []).find((f) => f.name === name);
    if (field?.clearsResultOnChange) {
      setResult(null);
      setError(null);
    }
  };

  const runAsync = async () => {
    const params = config.buildParams(values, ctx);
    const run = await generateWorkbenchTool(campaignId, config.toolId, params);
    setResultId(run.id);
    // The row exists from here on, pending or not — history should show it.
    notifyRunComplete();
    if (run.status === "ready") {
      setResult(run.output);
      return false;
    }
    if (run.status === "failed") {
      setError(run.error || "Generation failed. Try again.");
      return false;
    }
    let attempts = 0;
    const poll = async () => {
      attempts += 1;
      try {
        const r = await fetchWorkbenchResult(campaignId, run.id);
        if (r.status === "ready") {
          setResult(r.output);
          setBusy(false);
          notifyRunComplete();
          return;
        }
        if (r.status === "failed") {
          setError(r.error || "Generation failed. Try again.");
          setBusy(false);
          notifyRunComplete();
          return;
        }
        if (attempts >= MAX_POLLS) {
          setError(
            "This is taking longer than expected — check Generation History shortly.",
          );
          setBusy(false);
          return;
        }
        pollRef.current = setTimeout(poll, POLL_INTERVAL_MS);
      } catch (err) {
        setError(err.message);
        setBusy(false);
      }
    };
    pollRef.current = setTimeout(poll, POLL_INTERVAL_MS);
    return true; // still polling — leave busy set
  };

  const runDraw = async () => {
    const drawn = await drawWorkbenchItem(campaignId, config.toolId);
    const item = drawn?.item ?? null;
    if (!item) {
      setError(config.emptyDrawMessage || "Nothing available yet — try again in a moment.");
      return;
    }
    setResult(item);
    triggerWorkbenchPrefetch(campaignId, config.toolId).catch(() => {});
  };

  const runSync = async () => {
    const params = config.buildParams(values, ctx);
    const run = await generateWorkbenchTool(campaignId, config.toolId, params);
    if (run.status === "failed") {
      setError(run.error || "Generation failed. Try again.");
      return;
    }
    setResult(run.output);
    setResultId(run.id);
    notifyRunComplete();
  };

  const handleGenerate = async () => {
    setError(null);
    if (config.validate) {
      const msg = config.validate(values, ctx);
      if (msg) {
        setError(msg);
        return;
      }
    }
    if (pollRef.current) clearTimeout(pollRef.current);
    setBusy(true);
    setRunStartedAt(Date.now());
    setResult(null);
    setResultId(null);
    try {
      let stillPolling = false;
      if (config.mode === "async") stillPolling = await runAsync();
      else if (config.mode === "draw") await runDraw();
      else await runSync();
      if (!stillPolling) setBusy(false);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  const helpers = {
    campaignId,
    values,
    ctx,
    loreEntries,
    // The persisted run behind the shown result, when there is one (draw-pool
    // items have none). A renderer that offers its own "add to shelf" needs it.
    resultId,
    reset: () => setResult(null),
    // A result renderer calls this after it writes campaign state that another
    // Prep surface may be showing — e.g. the prep sheet writing beat notes the
    // Beat Planner has open (#303), or the notes editor in this very panel
    // (#305). Bumps the panel's own write counter and tells the shell's owner;
    // neither side has to know what changed.
    onWrote: notifyWrote,
  };

  if (config.emptyState) {
    const msg = config.emptyState(ctx);
    if (msg) {
      return (
        <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-2">
          <h2 className="text-sm font-semibold text-gray-900 dark:text-white">{config.title}</h2>
          <p className="text-xs text-gray-500 dark:text-gray-600">{msg}</p>
        </section>
      );
    }
  }

  const generateDisabled =
    busy || (config.canGenerate ? !config.canGenerate(values) : false);

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-5 space-y-4">
      <div>
        <h2 className="text-sm font-semibold text-gray-900 dark:text-white">{config.title}</h2>
        {config.description && (
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-500">{config.description}</p>
        )}
      </div>

      <div className="space-y-3">
        {(config.inputs || []).map((field) =>
          field.show && !field.show(values) ? null : (
            <Field
              key={field.name}
              field={field}
              values={values}
              value={values[field.name]}
              onChange={(v) => setField(field.name, v)}
              ctx={ctx}
              writeVersion={writeVersion}
              onNotesDirty={setNotesDirty}
            />
          ),
        )}
        <div className="flex items-center justify-end gap-3">
          {busy && (
            <ElapsedTimer
              since={runStartedAt}
              hint={config.busyHint || WORKBENCH_HINT}
              className="text-xs text-gray-500 dark:text-gray-500 text-right"
            />
          )}
          <button
            type="button"
            onClick={handleGenerate}
            disabled={generateDisabled}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
          >
            {busy
              ? (typeof config.busyLabel === "function"
                  ? config.busyLabel(result)
                  : config.busyLabel) || "Generating…"
              : (typeof config.generateLabel === "function"
                  ? config.generateLabel(result)
                  : config.generateLabel) || "Generate"}
          </button>
        </div>
      </div>

      {error && (
        <p className="rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
          {error}
        </p>
      )}

      {result != null && config.renderResult(result, helpers)}

      {/* `ownsSaveActions` tools render their own, session-specific save
          destinations instead of this generic picker (#374). */}
      {result != null && !config.ownsSaveActions && (
        <AddToShelf
          sessions={sessions}
          timeZone={timeZone}
          campaignId={campaignId}
          card={
            resultId
              ? { card_kind: "generation", generation_result_id: resultId }
              : {
                  // Draw-pool items (#155) have no persisted result — add by
                  // their raw output snapshot instead.
                  card_kind: "generation",
                  generation_tool_id: config.toolId,
                  generation_output: result,
                }
          }
        />
      )}

      {config.renderFooter && config.renderFooter(helpers)}
    </section>
  );
}
