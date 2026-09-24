/**
 * ContentPacks — importing and looking after reference content (#553).
 *
 * One component for two audiences, because they are the same screen: an
 * administrator on **Admin → Content packs** loading a bestiary every campaign
 * on the instance can search, and a GM on their campaign page loading their own
 * homebrew for that campaign only. `scope` is the difference, and it is a prop
 * rather than two near-identical files that would drift apart the first time
 * the affirmation changed.
 *
 * ## The affirmation is the reason this screen is careful
 *
 * Quest Board ships no game content. Everything here arrives because a person
 * said they were allowed to load it, and that statement is the whole legal
 * basis for the pack existing. So:
 *
 *  - the text is **fetched, never hard-coded**. What a person reads has to be
 *    provably the text the server takes the SHA-256 of, and a copy in this file
 *    would be one deploy away from being a different sentence;
 *  - the version travels with the import, and the box is **unchecked again**
 *    after every successful one. Affirming is per-import, not per-session;
 *  - when the server answers 422 because the wording changed since the page
 *    loaded, it sends the new text back. We show *that* and re-arm the box,
 *    rather than asking someone to reload and guess what changed.
 *
 * ## Two things that look like they could be simpler and cannot
 *
 * **Disable is admin-only, on both scopes.** There is no GM-scoped disable
 * endpoint by design — disabling is the answer to a rightsholder's notice, and
 * the host is who answers it. A GM sees a disabled pack and why, and can remove
 * it, but cannot put it back; `isAdmin` is what gates those two buttons.
 *
 * **Export is a link, not a fetch.** The response is a zip with a
 * `Content-Disposition` filename; pulling it through the API client would throw
 * that name away and buffer up to 50 MiB to hand back a blob URL.
 *
 * A pack over 2 MiB imports in a worker and comes back `status: "importing"`,
 * so the list polls it (see `POLL_INTERVAL_MS`) until it is active or failed,
 * with a clock on it — a spinner with no elapsed time is indistinguishable
 * from a hang (#381).
 */

import { useEffect, useRef, useState } from "react";

import {
  affirmationFromError,
  deletePack,
  disablePack,
  enablePack,
  exportPackUrl,
  fetchAffirmation,
  fetchFormats,
  getPack,
  importCampaignPack,
  importInstancePack,
  importStarter,
  listPacks,
  listStarters,
} from "../api/contentPacks.js";
import { fetchGameSystems } from "../api/gameSystems.js";
import { formatZoned } from "../utils/datetime.js";
import { CONTENT_PACKS } from "../vocabulary.js";
import ElapsedTimer from "./ElapsedTimer.jsx";
import InlineError from "./InlineError.jsx";

/** How often an importing pack is re-read. Matches the spec's 3 s (#553 §10). */
export const POLL_INTERVAL_MS = 3000;

const INPUT_CLASS =
  "w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500";
const LABEL_CLASS = "block text-xs text-gray-600 dark:text-gray-400 mb-1";
const SMALL_BUTTON_CLASS =
  "rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs transition hover:border-gray-400 dark:hover:border-gray-500 disabled:opacity-50";

const STATUS_LOOK = {
  active: "bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300",
  importing: "bg-indigo-100 text-indigo-800 dark:bg-indigo-900/40 dark:text-indigo-300",
  failed: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300",
  disabled: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
};

const STATUS_LABEL = {
  active: "Active",
  importing: "Importing",
  failed: "Failed",
  disabled: "Disabled",
};

const EMPTY_FORM = {
  source: "file",
  url: "",
  systemKey: "",
  format: "",
  visibility: "",
};

function whenLabel(iso) {
  return iso ? formatZoned(iso, null, { dateStyle: "medium", timeStyle: "short" }) : "";
}

/** "142 records · 120 creature, 22 spell · 3 warnings" — whatever is known. */
function countsLabel(counts) {
  const parts = [];
  const records = counts?.records;
  if (typeof records === "number") {
    parts.push(`${records} record${records === 1 ? "" : "s"}`);
  }
  const byKind = counts?.by_kind ?? {};
  const kinds = Object.entries(byKind)
    .filter(([, n]) => n > 0)
    .map(([kind, n]) => `${n} ${kind}`);
  if (kinds.length) parts.push(kinds.join(", "));
  const warnings = counts?.warnings;
  if (warnings) parts.push(`${warnings} warning${warnings === 1 ? "" : "s"}`);
  return parts.join(" · ");
}

function StatusBadge({ status }) {
  const look = STATUS_LOOK[status] ?? "bg-gray-200 dark:bg-gray-800 text-gray-500";
  return (
    <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${look}`}>
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

/**
 * The licence, with its notice behind a disclosure.
 *
 * The notice is attribution text a licence *requires* be carried with the
 * content, so it has to be here; it is also several lines long, so it is not
 * in the row.
 */
function LicenceLine({ licence }) {
  const name = licence?.name || licence?.id;
  if (!name) {
    return (
      <p className="text-xs text-gray-500">
        No licence declared — nothing in this pack can be exported.
      </p>
    );
  }
  return (
    <div className="text-xs text-gray-600 dark:text-gray-400">
      <span>Licence: {name}</span>
      {licence.url && (
        <>
          {" "}
          <a
            href={licence.url}
            target="_blank"
            rel="noreferrer noopener"
            className="text-indigo-400 underline underline-offset-2 hover:no-underline"
          >
            terms
          </a>
        </>
      )}
      {licence.notice && (
        <details className="mt-1">
          <summary className="cursor-pointer text-gray-500">Notice</summary>
          <p className="mt-1 whitespace-pre-wrap text-gray-500">{licence.notice}</p>
        </details>
      )}
    </div>
  );
}

/** The affirmation itself: the server's words, verbatim, and the box. */
function AffirmationBox({
  affirmation,
  affirmed,
  onChange,
  disabled,
  inputId,
  changedNote,
}) {
  if (!affirmation) {
    return <p className="text-xs text-gray-500">Loading the affirmation…</p>;
  }
  return (
    <div className="rounded-lg border border-gray-300 dark:border-gray-700 bg-gray-100/60 dark:bg-gray-800/40 p-3 space-y-2">
      {changedNote && (
        <p className="text-xs font-medium text-amber-400">{changedNote}</p>
      )}
      <p
        data-testid="affirmation-text"
        className="text-xs leading-relaxed text-gray-700 dark:text-gray-300"
      >
        {affirmation.text}
      </p>
      <label className="flex items-start gap-2 text-xs text-gray-700 dark:text-gray-300">
        <input
          id={inputId}
          type="checkbox"
          checked={affirmed}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          className="mt-0.5 h-3.5 w-3.5 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
        />
        <span>I affirm the statement above (version {affirmation.version}).</span>
      </label>
    </div>
  );
}

export default function ContentPacks({
  scope = "instance",
  campaignId = null,
  isAdmin = false,
  /** `{user_id: display name}`, so a row can say who imported a pack. Both
   *  callers already hold this list; resolving names here would be a request
   *  for something the page above has in hand. */
  importerNames = {},
}) {
  const isCampaign = scope === "campaign";

  const [packs, setPacks] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [affirmation, setAffirmation] = useState(null);
  const [affirmationChanged, setAffirmationChanged] = useState(null);
  const [affirmed, setAffirmed] = useState(false);
  const [formats, setFormats] = useState([]);
  const [systems, setSystems] = useState([]);

  const [form, setForm] = useState(EMPTY_FORM);
  const [file, setFile] = useState(null);
  const fileRef = useRef(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState(null);
  const [outcome, setOutcome] = useState(null); // {name, mode, warnings}

  const [busyPackId, setBusyPackId] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [disableFor, setDisableFor] = useState(null);
  const [disableReason, setDisableReason] = useState("");

  const [starters, setStarters] = useState(null);
  const [startersError, setStartersError] = useState(null);
  const [starterAffirmed, setStarterAffirmed] = useState(false);
  const [starterBusy, setStarterBusy] = useState(null);
  const [starterError, setStarterError] = useState(null);

  const idPrefix = `content-packs-${scope}`;
  // Derived, not stored: "we have neither rows nor a reason" is exactly what
  // loading means, and an effect that pushed it would be a second source of
  // truth for the same fact.
  const loading = packs === null && loadError === null;

  useEffect(() => {
    const controller = new AbortController();
    listPacks({ scope, campaignId }, { signal: controller.signal })
      .then((rows) => {
        setPacks(rows);
        setLoadError(null);
      })
      .catch((err) => {
        if (err.name === "AbortError") return;
        setLoadError(err.message);
      });
    return () => controller.abort();
  }, [scope, campaignId, reloadToken]);

  useEffect(() => {
    const controller = new AbortController();
    fetchAffirmation({ signal: controller.signal })
      .then(setAffirmation)
      .catch((err) => {
        if (err.name === "AbortError") return;
        // Not fatal to the list, but it is fatal to importing: with no text
        // there is nothing to affirm, and the form says so where the box is.
        setImportError(err.message);
      });
    fetchFormats({ signal: controller.signal })
      .then(setFormats)
      .catch(() => setFormats([]));
    fetchGameSystems({ signal: controller.signal })
      .then(setSystems)
      .catch(() => setSystems([]));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (isCampaign) return undefined;
    const controller = new AbortController();
    listStarters({ signal: controller.signal })
      .then((rows) => {
        setStarters(rows);
        setStartersError(null);
      })
      .catch((err) => {
        if (err.name === "AbortError") return;
        setStarters([]);
        setStartersError(err.message);
      });
    return () => controller.abort();
  }, [isCampaign]);

  // ── Polling an import that went to a worker ─────────────────────────────────
  //
  // The ids are derived during render and joined into a string so the effect
  // re-subscribes when *which* packs are importing changes, not on every list
  // update. `getPack` opts out of the client's GET cache (see contentPacks.js),
  // or a 3 s poll would read a 15 s-old answer.
  const importingKey = (packs ?? [])
    .filter((pack) => pack.status === "importing")
    .map((pack) => pack.id)
    .join(",");

  useEffect(() => {
    if (!importingKey) return undefined;
    const ids = importingKey.split(",");
    const timer = setInterval(() => {
      ids.forEach((packId) => {
        getPack(packId, { campaignId })
          .then((fresh) => {
            setPacks((prev) =>
              (prev ?? []).map((pack) => (pack.id === fresh.id ? fresh : pack)),
            );
          })
          // A poll that fails is not worth a banner: the next one is 3 s away,
          // and the row still says what it last knew.
          .catch(() => {});
      });
    }, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [importingKey, campaignId]);

  const setField = (name, value) => setForm((prev) => ({ ...prev, [name]: value }));

  const chooseFile = (chosen) => {
    setFile(chosen);
    setImportError(null);
    setOutcome(null);
  };

  const resetForm = () => {
    setForm(EMPTY_FORM);
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
    // Affirming is per import, not per visit: the next pack is a different
    // claim about a different file.
    setAffirmed(false);
  };

  const hasSource = form.source === "file" ? Boolean(file) : form.url.trim().length > 0;
  const canImport = Boolean(affirmation) && affirmed && hasSource && !importing;

  /** Re-arm the form with the wording the server just sent back, or show the
   *  message. Returns nothing — both paths leave the form filled in. */
  const handleImportFailure = (err) => {
    const fresh = affirmationFromError(err);
    if (fresh) {
      setAffirmation({ version: fresh.version, text: fresh.text });
      setAffirmationChanged(fresh.message);
      setAffirmed(false);
      setImportError(fresh.message);
      return;
    }
    setImportError(err.message);
  };

  const handleImport = async (e) => {
    e.preventDefault();
    if (!canImport) return;
    setImporting(true);
    setImportError(null);
    setOutcome(null);
    const params = {
      file: form.source === "file" ? file : null,
      url: form.source === "url" ? form.url.trim() : null,
      systemKey: form.systemKey,
      format: form.format,
      defaultVisibility: form.visibility,
      affirmed: true,
      affirmationVersion: affirmation.version,
    };
    try {
      const result = isCampaign
        ? await importCampaignPack(campaignId, params)
        : await importInstancePack(params);
      setOutcome({
        name: result.pack?.name ?? "The pack",
        mode: result.mode,
        warnings: result.warnings ?? [],
      });
      setAffirmationChanged(null);
      resetForm();
      setReloadToken((n) => n + 1);
    } catch (err) {
      handleImportFailure(err);
    } finally {
      setImporting(false);
    }
  };

  const handleAddStarter = async (starter) => {
    setStarterBusy(starter.key);
    setStarterError(null);
    try {
      const result = await importStarter(starter.key, {
        affirmed: true,
        affirmationVersion: affirmation?.version,
      });
      setOutcome({
        name: result.pack?.name ?? starter.name,
        mode: result.mode,
        warnings: result.warnings ?? [],
      });
      setStarterAffirmed(false);
      setReloadToken((n) => n + 1);
    } catch (err) {
      const fresh = affirmationFromError(err);
      if (fresh) {
        setAffirmation({ version: fresh.version, text: fresh.text });
        setAffirmationChanged(fresh.message);
        setStarterAffirmed(false);
        setStarterError(fresh.message);
      } else {
        setStarterError(err.message);
      }
    } finally {
      setStarterBusy(null);
    }
  };

  const runPackAction = async (packId, action) => {
    setBusyPackId(packId);
    setActionError(null);
    try {
      await action();
      setReloadToken((n) => n + 1);
    } catch (err) {
      setActionError(err.message);
    } finally {
      setBusyPackId(null);
    }
  };

  const handleRemove = (pack) => {
    const records = pack.counts?.records ?? 0;
    if (
      !confirm(
        `Remove "${pack.name}" and its ${records} record${records === 1 ? "" : "s"}? This cannot be undone.`,
      )
    ) {
      return;
    }
    runPackAction(pack.id, () => deletePack(pack.id, { campaignId }));
  };

  const handleDisable = (pack) => {
    const reason = disableReason.trim();
    if (!reason) return;
    setDisableFor(null);
    setDisableReason("");
    runPackAction(pack.id, () => disablePack(pack.id, reason));
  };

  const heading = isCampaign ? (
    <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">
      {CONTENT_PACKS}
    </h3>
  ) : (
    <h2 className="text-base font-semibold">{CONTENT_PACKS}</h2>
  );

  return (
    <div className="space-y-4">
      <div>
        {heading}
        <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
          {isCampaign
            ? "Rules and bestiary content for this campaign only, loaded by you. Records are GM-only by default."
            : "Rules and bestiary content every campaign on this instance can search, for the game system it belongs to."}
        </p>
      </div>

      {/* ── The packs ────────────────────────────────────────────────────── */}
      <div className="space-y-2">
        {loading && <p className="text-xs text-gray-500">Loading content packs…</p>}
        <InlineError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setReloadToken((n) => n + 1);
          }}
        />
        <InlineError message={actionError} />
        {packs !== null && packs.length === 0 && (
          <p className="text-xs text-gray-500">
            No content packs yet. Import one below.
          </p>
        )}
        {(packs ?? []).map((pack) => {
          const busy = busyPackId === pack.id;
          const importer = pack.imported_by ? importerNames[pack.imported_by] : null;
          return (
            <div
              key={pack.id}
              data-testid="content-pack-row"
              className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 px-3 py-2 space-y-1.5"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">
                    {pack.name}
                    {pack.version && (
                      <span className="ml-1.5 text-xs font-normal text-gray-500">
                        v{pack.version}
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-gray-500">
                    {pack.system_key ?? "unknown system"} · {pack.format}
                    {countsLabel(pack.counts) ? ` · ${countsLabel(pack.counts)}` : ""}
                  </p>
                </div>
                <StatusBadge status={pack.status} />
              </div>

              {pack.status_detail && (
                <p
                  className={`text-xs ${pack.status === "failed" ? "text-red-400" : "text-amber-400"}`}
                >
                  {pack.status_detail}
                </p>
              )}

              {pack.status === "importing" && (
                <ElapsedTimer
                  since={pack.imported_at}
                  label="Importing for"
                  hint="a large pack is read in the background"
                />
              )}

              <LicenceLine licence={pack.licence} />

              <p className="text-xs text-gray-500">
                {importer ? `Imported by ${importer}, ` : "Imported "}
                {whenLabel(pack.imported_at)}
              </p>

              <div className="flex flex-wrap items-center gap-2">
                {isAdmin && pack.status === "disabled" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => runPackAction(pack.id, () => enablePack(pack.id))}
                    className={SMALL_BUTTON_CLASS}
                  >
                    {busy ? "Working…" : "Enable"}
                  </button>
                )}
                {isAdmin && pack.status !== "disabled" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      setDisableFor(pack.id);
                      setDisableReason("");
                    }}
                    className={SMALL_BUTTON_CLASS}
                  >
                    Disable
                  </button>
                )}
                <a
                  href={exportPackUrl(pack.id, { campaignId })}
                  download
                  className={`${SMALL_BUTTON_CLASS} inline-block`}
                >
                  Export
                </a>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleRemove(pack)}
                  className={`${SMALL_BUTTON_CLASS} text-red-400`}
                >
                  {busy ? "Working…" : "Remove"}
                </button>
              </div>

              {disableFor === pack.id && (
                <div className="space-y-1.5 rounded-lg border border-gray-200 dark:border-gray-800 p-2">
                  <label className={LABEL_CLASS} htmlFor={`${idPrefix}-disable-reason`}>
                    Why is this being disabled? Recorded in the audit log.
                  </label>
                  <input
                    id={`${idPrefix}-disable-reason`}
                    value={disableReason}
                    onChange={(e) => setDisableReason(e.target.value)}
                    placeholder="Notice received from the rightsholder"
                    className={INPUT_CLASS}
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={!disableReason.trim() || busy}
                      onClick={() => handleDisable(pack)}
                      className={SMALL_BUTTON_CLASS}
                    >
                      Disable pack
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setDisableFor(null);
                        setDisableReason("");
                      }}
                      className={SMALL_BUTTON_CLASS}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* ── Import ───────────────────────────────────────────────────────── */}
      <form onSubmit={handleImport} className="space-y-3">
        <h4 className="text-sm font-medium">Import a pack</h4>

        {outcome && (
          <div className="rounded-lg border border-green-200 dark:border-green-800 bg-green-50 dark:bg-green-900/20 px-3 py-2 space-y-1">
            <p className="text-xs font-medium text-green-700 dark:text-green-300">
              {outcome.mode === "queued"
                ? `${outcome.name} is importing in the background — this list updates when it finishes.`
                : `Imported ${outcome.name}.`}
            </p>
            {outcome.warnings.length > 0 && (
              <div>
                <p className="text-xs font-medium text-amber-400">
                  Imported with {outcome.warnings.length} warning
                  {outcome.warnings.length === 1 ? "" : "s"}:
                </p>
                <ul className="list-disc space-y-0.5 pl-4 text-xs text-gray-600 dark:text-gray-400">
                  {outcome.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="flex gap-4">
          {[
            ["file", "From a file"],
            ["url", "From a URL"],
          ].map(([value, label]) => (
            <label
              key={value}
              className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-400"
            >
              <input
                type="radio"
                name={`${idPrefix}-source`}
                value={value}
                checked={form.source === value}
                onChange={() => {
                  setField("source", value);
                  setImportError(null);
                }}
                className="h-3.5 w-3.5 border-gray-400 dark:border-gray-600 text-indigo-500 focus:ring-indigo-500"
              />
              {label}
            </label>
          ))}
        </div>

        {/* Keyed so switching source remounts the input rather than letting
            React re-use one node as both a controlled URL field and an
            uncontrolled file picker. */}
        {form.source === "file" ? (
          <div key="source-file">
            <label className={LABEL_CLASS} htmlFor={`${idPrefix}-file`}>
              Pack file
            </label>
            <input
              id={`${idPrefix}-file`}
              ref={fileRef}
              type="file"
              onChange={(e) => chooseFile(e.target.files?.[0] ?? null)}
              className="block w-full text-sm text-gray-600 dark:text-gray-400
                file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0
                file:text-sm file:font-medium
                file:bg-gray-200 dark:file:bg-gray-700
                file:text-gray-700 dark:file:text-gray-200
                hover:file:bg-gray-300 dark:hover:file:bg-gray-600 file:cursor-pointer"
            />
          </div>
        ) : (
          <div key="source-url">
            <label className={LABEL_CLASS} htmlFor={`${idPrefix}-url`}>
              Pack URL
            </label>
            <input
              id={`${idPrefix}-url`}
              type="url"
              value={form.url}
              placeholder="https://example.com/bestiary.qbpack"
              onChange={(e) => setField("url", e.target.value)}
              className={INPUT_CLASS}
            />
            <p className="mt-1 text-xs text-gray-500">
              Fetched by the server: http(s) only, 50 MiB, and it must be served as
              JSON or a zip.
            </p>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            {/* Not just "Game system": on a campaign page that would sit a
                few hundred pixels from the control that sets the *campaign's*
                system, which this is not. */}
            <label className={LABEL_CLASS} htmlFor={`${idPrefix}-system`}>
              Game system for this pack
            </label>
            <select
              id={`${idPrefix}-system`}
              value={form.systemKey}
              onChange={(e) => setField("systemKey", e.target.value)}
              className={INPUT_CLASS}
            >
              <option value="">From the pack</option>
              {systems.map((system) => (
                <option key={system.id} value={system.key}>
                  {system.short_name || system.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor={`${idPrefix}-format`}>
              Format
            </label>
            <select
              id={`${idPrefix}-format`}
              value={form.format}
              onChange={(e) => setField("format", e.target.value)}
              className={INPUT_CLASS}
            >
              <option value="">Detect</option>
              {formats.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className={LABEL_CLASS} htmlFor={`${idPrefix}-visibility`}>
              Records visible to
            </label>
            <select
              id={`${idPrefix}-visibility`}
              value={form.visibility}
              onChange={(e) => setField("visibility", e.target.value)}
              className={INPUT_CLASS}
            >
              <option value="">{isCampaign ? "Default (GM only)" : "Default (members)"}</option>
              <option value="members">Everyone in the campaign</option>
              <option value="gm">The GM only</option>
            </select>
          </div>
        </div>

        <AffirmationBox
          affirmation={affirmation}
          affirmed={affirmed}
          onChange={setAffirmed}
          disabled={importing}
          inputId={`${idPrefix}-affirmed`}
          changedNote={affirmationChanged}
        />

        <InlineError message={importError} />

        <button
          type="submit"
          disabled={!canImport}
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50 transition"
        >
          {importing ? "Importing…" : "Import pack"}
        </button>
      </form>

      {/* ── Starters (instance scope only) ───────────────────────────────── */}
      {!isCampaign && (
        <div className="space-y-2 border-t border-gray-200 dark:border-gray-800 pt-4">
          <div>
            <h4 className="text-sm font-medium">Starter packs</h4>
            <p className="mt-1 text-xs text-gray-500">
              Packs built from sources whose licence permits redistribution, published
              with a Quest Board release. Nothing is bundled in the image.
            </p>
          </div>
          <InlineError message={startersError} />
          {starters !== null && starters.length === 0 && !startersError && (
            <p className="text-xs text-gray-500">
              No starter packs are available yet.
            </p>
          )}
          {(starters ?? []).length > 0 && (
            <>
              <AffirmationBox
                affirmation={affirmation}
                affirmed={starterAffirmed}
                onChange={setStarterAffirmed}
                disabled={Boolean(starterBusy)}
                inputId={`${idPrefix}-starter-affirmed`}
                changedNote={affirmationChanged}
              />
              <InlineError message={starterError} />
              <ul className="space-y-2">
                {(starters ?? []).map((starter) => (
                  <li
                    key={starter.key}
                    className="flex items-start justify-between gap-2 rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{starter.name}</p>
                      <p className="text-xs text-gray-500">
                        {starter.system_key}
                        {starter.licence?.name ? ` · ${starter.licence.name}` : ""}
                      </p>
                      {starter.description && (
                        <p className="mt-0.5 text-xs text-gray-500">
                          {starter.description}
                        </p>
                      )}
                    </div>
                    <button
                      type="button"
                      disabled={!starterAffirmed || !affirmation || starterBusy !== null}
                      onClick={() => handleAddStarter(starter)}
                      className={SMALL_BUTTON_CLASS}
                    >
                      {starterBusy === starter.key ? "Adding…" : "Add"}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  );
}
